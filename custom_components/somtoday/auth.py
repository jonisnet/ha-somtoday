"""OAuth2 authorization-code + PKCE authentication for Somtoday.

Somtoday's own mobile app is a public OAuth2 client that redirects to a custom
URI scheme. Home Assistant cannot receive that redirect, so the config flow
asks the user to complete the login in their own browser and paste the failed
redirect URL back. That keeps every school working — including the ones behind
Microsoft/Google SSO or MFA — and means no password ever reaches Home
Assistant.
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import json
import logging
import re
import secrets
import string
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode, urlparse

import aiohttp

from .const import (
    AUTHORIZE_URL,
    CLIENT_ID,
    CONF_ACCESS_TOKEN,
    CONF_API_URL,
    CONF_EXPIRES_AT,
    CONF_REFRESH_TOKEN,
    CONF_TENANT,
    DEFAULT_API_URL,
    OAUTH_SCOPE,
    REDIRECT_URI,
    TOKEN_EXPIRY_MARGIN,
    TOKEN_URL,
)

_LOGGER = logging.getLogger(__name__)

# The community documentation specifies a 128-character verifier drawn from
# lowercase letters and digits. RFC 7636 allows more, but there is no reason to
# deviate from what Somtoday's own client sends.
_VERIFIER_ALPHABET = string.ascii_lowercase + string.digits
_VERIFIER_LENGTH = 128

# Patterns for pulling the pieces of the redirect out of whatever the user
# pasted — a bare URL, a DevTools `location:` header line, or a block of
# copied response headers. Stop at anything that cannot be part of a query
# value, so a trailing header or a stray quote never ends up inside the code.
_VALUE = r"([^&\s\"'<>]+)"
_CODE_RE = re.compile(rf"[?&]code={_VALUE}")
_STATE_RE = re.compile(rf"[?&]state={_VALUE}")
_ERROR_RE = re.compile(rf"[?&]error={_VALUE}")
_AUTH_RE = re.compile(rf"[?&]auth={_VALUE}")
_LOGIN_HOST = "inloggen.somtoday.nl"

# Somtoday's error descriptions are logged with anything token-like removed.
_SECRET_RE = re.compile(r"[\w\-.~+/=]{20,}")
_MAX_DESCRIPTION = 160


class SomtodayAuthError(Exception):
    """A transient authentication failure — worth retrying.

    Network blips, 5xx responses and unexpected bodies land here. These must
    never push the user into a reauth flow: the stored refresh token is
    probably still fine.
    """


class SomtodayInvalidAuth(SomtodayAuthError):
    """A definitive credential rejection — retrying will never help.

    Raised when Somtoday answers HTTP 400 with ``error=invalid_grant``, or when
    it has kept refusing the session for :data:`SESSION_REJECTION_GRACE`.
    This is the only failure that escalates to Home Assistant's reauth flow.
    """


class SomtodaySessionRejected(SomtodayAuthError):
    """Somtoday refused the stored session, but possibly only for a moment.

    Somtoday's token endpoint and edge proxy have answered bare 403s (and a
    500 followed by 403s) around midnight while the session was otherwise
    fine. Treated as retryable; :class:`SomtodayAuth` only escalates it to
    :class:`SomtodayInvalidAuth` once the refusals have lasted
    :data:`SESSION_REJECTION_GRACE`.
    """


# How long Somtoday may keep refusing the session before Home Assistant asks
# the user to sign in again. Short Somtoday hiccups must not cost a login.
SESSION_REJECTION_GRACE = timedelta(hours=6)


@dataclass
class RejectionClock:
    """When Somtoday started refusing the session, if it currently does.

    Lives outside :class:`SomtodayAuth` so it survives the config entry's
    setup retries, which each build a fresh auth object.
    """

    since: datetime | None = None


class SomtodayTokenRequestError(SomtodayAuthError):
    """A retryable HTTP rejection from Somtoday's token endpoint."""

    def __init__(
        self, status: int, error_code: str | None, description: str | None = None
    ) -> None:
        """Keep safe response metadata available for retry decisions."""
        self.status = status
        self.error_code = error_code
        self.description = description
        super().__init__(
            f"Somtoday token request failed with status {status} "
            f"({error_code or 'no error code'})"
            + (f": {description}" if description else "")
        )


@dataclass
class SomtodayTokens:
    """A token set as returned by Somtoday's token endpoint."""

    access_token: str
    refresh_token: str
    expires_at: datetime
    api_url: str
    tenant: str | None = None

    @property
    def is_expired(self) -> bool:
        """Return whether the access token is expired, or about to be.

        A margin is applied so a request never races the actual expiry.
        """
        margin = timedelta(seconds=TOKEN_EXPIRY_MARGIN)
        return datetime.now(timezone.utc) + margin >= self.expires_at


def tokens_from_entry(data: Mapping[str, Any]) -> SomtodayTokens:
    """Rebuild the token set from what the config entry holds.

    The access token is reused while it is still valid, so a restart does not
    spend the single-use refresh token. Without a usable one (an entry from
    before 0.2.2, or an unreadable expiry) the set starts out expired and the
    first request refreshes it.
    """
    now = datetime.now(timezone.utc)
    access_token = data.get(CONF_ACCESS_TOKEN) or ""
    try:
        expires_at = datetime.fromisoformat(data.get(CONF_EXPIRES_AT) or "")
    except (TypeError, ValueError):
        expires_at = now
    if not access_token or expires_at.tzinfo is None:
        expires_at = now
    return SomtodayTokens(
        access_token=access_token,
        refresh_token=data[CONF_REFRESH_TOKEN],
        expires_at=expires_at,
        api_url=data.get(CONF_API_URL) or DEFAULT_API_URL,
        tenant=data.get(CONF_TENANT),
    )


def tokens_to_entry(tokens: SomtodayTokens) -> dict[str, Any]:
    """Return what gets persisted on the config entry for a token set."""
    return {
        CONF_REFRESH_TOKEN: tokens.refresh_token,
        CONF_ACCESS_TOKEN: tokens.access_token,
        CONF_EXPIRES_AT: tokens.expires_at.isoformat(),
        CONF_API_URL: tokens.api_url,
        CONF_TENANT: tokens.tenant,
    }


def generate_code_verifier() -> str:
    """Return a fresh PKCE code verifier."""
    return "".join(secrets.choice(_VERIFIER_ALPHABET) for _ in range(_VERIFIER_LENGTH))


def code_challenge_from_verifier(verifier: str) -> str:
    """Return the S256 code challenge for ``verifier`` (base64url, unpadded)."""
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def generate_state() -> str:
    """Return a random ``state`` value to bind the redirect to this flow."""
    return secrets.token_urlsafe(8)


def build_authorize_url(code_challenge: str, state: str) -> str:
    """Build the Somtoday login URL the user opens in their own browser.

    Deliberately built **without** ``tenant_uuid``. The community docs pass a
    school UUID looked up in ``servers.somtoday.nl/organisaties.json``, but
    Somtoday removed that endpoint in February 2025. Omitting the parameter
    makes Somtoday show its own school picker on the login page, which is both
    more robust and better UX than making the user pick a school in Home
    Assistant first.
    """
    params = {
        "redirect_uri": REDIRECT_URI,
        "client_id": CLIENT_ID,
        "response_type": "code",
        "scope": OAUTH_SCOPE,
        "session": "no_session",
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    }
    return f"{AUTHORIZE_URL}?{urlencode(params)}"


def extract_code(redirect_url: str, expected_state: str | None = None) -> str:
    """Pull the authorization code out of whatever the user pasted.

    Accepts the whole ``somtoday://…/oauth/callback?code=…&state=…`` redirect,
    a DevTools ``location:`` header line, a block of copied response headers,
    or a bare code on its own. Deliberately forgiving: on Chrome the redirect
    never reaches the address bar at all, so the code has to be read out of
    DevTools, and demanding a pristine URL would reject the only paste those
    users can actually produce.

    Raises:
        ValueError: ``login_page`` when the user copied the address too early,
            ``no_code`` when nothing usable is in it, ``state_mismatch`` when
            it belongs to another flow, or ``redirect_error:<code>`` when
            Somtoday reported a failure in the redirect itself.

    """
    value = redirect_url.strip()
    if not value:
        raise ValueError("no_code")

    # Scan the raw text rather than insisting on a well-formed URL. Chrome
    # never navigates to an unregistered scheme, so on the browser most people
    # use, the redirect is invisible in the address bar and has to be read out
    # of DevTools instead — where it arrives as a `location: somtoday://…`
    # header line, sometimes with neighbouring headers attached. Parsing only
    # clean URLs would reject every one of those pastes.
    #
    # `[?&]code=` cannot match `code_challenge=`, so the authorization URL from
    # the form above is never mistaken for a redirect.
    if match := _CODE_RE.search(value):
        code = match.group(1)
        # The state check is best-effort: it only fires when the paste actually
        # carried one, so a trimmed URL is not blocked.
        if expected_state and (found := _STATE_RE.search(value)):
            if found.group(1) != expected_state:
                raise ValueError("state_mismatch")
        return code

    if error := _ERROR_RE.search(value):
        raise ValueError(f"redirect_error:{error.group(1)}")

    # The most common mistake by far: copying the address bar while still on
    # Somtoday's login page. That URL carries an `auth` JWT describing the
    # pending authorization request, never a code — the code only exists once
    # the login completes. Worth its own message, because "no code found"
    # gives the user nothing to act on.
    if _AUTH_RE.search(value) or urlparse(value).netloc.endswith(_LOGIN_HOST):
        raise ValueError("login_page")

    # A bare code that the user copied on its own: no scheme, no path, no
    # whitespace, nothing that looks like a URL someone pasted incompletely.
    if not urlparse(value).scheme and not set(value) & {"/", " ", "=", "?", "&"}:
        return value

    raise ValueError("no_code")


async def async_exchange_code(
    session: aiohttp.ClientSession, code: str, code_verifier: str
) -> SomtodayTokens:
    """Exchange an authorization code for a token set."""
    return await _async_token_request(
        session,
        {
            "grant_type": "authorization_code",
            "code": code,
            "code_verifier": code_verifier,
            "client_id": CLIENT_ID,
            "scope": OAUTH_SCOPE,
            "session": "no_session",
        },
    )


async def async_refresh_tokens(
    session: aiohttp.ClientSession, refresh_token: str
) -> SomtodayTokens:
    """Exchange a refresh token for a fresh token set.

    Somtoday rotates refresh tokens, so the returned set normally carries a new
    one. When it does not, the old token is preserved — spending a rotating
    token and then forgetting it would lock the account out.
    """
    payload = {
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
        # Somtoday embeds the OAuth client in JWT-shaped refresh tokens. Use
        # that value when present so sessions minted by another supported
        # Somtoday client are refreshed as that same client. Old/opaque tokens
        # safely fall back to the native learner client.
        "client_id": _client_id_from_refresh_token(refresh_token),
        "scope": OAUTH_SCOPE,
    }

    try:
        tokens = await _async_token_request(session, payload)
    except SomtodayTokenRequestError as err:
        if err.status != 403:
            raise

        # A malformed/expired token normally produces OAuth invalid_grant
        # (HTTP 400). Somtoday and its edge proxy have also produced bare 403s,
        # which can be transient. Retry once with the same still-unspent token;
        # only a repeated rejection asks the user to sign in again.
        _LOGGER.warning(
            "Somtoday rejected a refresh-token request with HTTP 403; retrying once"
        )
        await asyncio.sleep(1)
        try:
            tokens = await _async_token_request(session, payload)
        except SomtodayTokenRequestError as retry_err:
            if retry_err.status == 403:
                raise SomtodaySessionRejected(
                    "Somtoday repeatedly rejected the stored session"
                ) from retry_err
            raise

    if not tokens.refresh_token:
        tokens.refresh_token = refresh_token
    return tokens


def _client_id_from_refresh_token(refresh_token: str) -> str:
    """Return the OAuth client embedded in a JWT refresh token, if usable.

    This is only routing metadata, not authentication: Somtoday still verifies
    the signed token. Nothing from the unverified payload is logged or used as
    authority.
    """
    try:
        payload = refresh_token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload).decode("utf-8"))
    except (IndexError, ValueError, UnicodeDecodeError, binascii.Error):
        return CLIENT_ID

    client_id = claims.get("client_id") if isinstance(claims, dict) else None
    return client_id if isinstance(client_id, str) and client_id else CLIENT_ID


async def _async_token_request(
    session: aiohttp.ClientSession, payload: dict[str, str]
) -> SomtodayTokens:
    """POST to the token endpoint and parse the response.

    Raises:
        SomtodayInvalidAuth: HTTP 400 with ``error=invalid_grant``.
        SomtodayAuthError: Any other non-200, a malformed body, or a network
            failure. Retryable; never escalate these to reauth.

    """
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept": "application/json",
    }

    try:
        async with session.post(TOKEN_URL, data=payload, headers=headers) as response:
            body = await response.text()
            status = response.status
    except (aiohttp.ClientError, TimeoutError) as err:
        raise SomtodayAuthError(
            f"Network error talking to Somtoday: {str(err) or type(err).__name__}"
        ) from err

    if status != 200:
        error = _error_code(body)
        description = _error_description(body)
        if status == 400 and error == "invalid_grant":
            raise SomtodayInvalidAuth(
                "Somtoday rejected the token as invalid (invalid_grant)"
                + (f": {description}" if description else "")
            )
        raise SomtodayTokenRequestError(status, error, description)

    try:
        data: Any = json.loads(body)
    except ValueError as err:
        raise SomtodayAuthError("Somtoday returned a malformed token response") from err

    if not isinstance(data, dict) or not data.get("access_token"):
        raise SomtodayAuthError("Somtoday token response contained no access token")

    try:
        expires_in = int(data.get("expires_in", 3600))
    except (TypeError, ValueError):
        expires_in = 3600

    return SomtodayTokens(
        access_token=data["access_token"],
        refresh_token=data.get("refresh_token") or "",
        expires_at=datetime.now(timezone.utc) + timedelta(seconds=expires_in),
        api_url=(data.get("somtoday_api_url") or DEFAULT_API_URL).rstrip("/"),
        tenant=data.get("somtoday_tenant"),
    )


def _error_code(body: str) -> str | None:
    """Return the OAuth2 ``error`` code from an error body, if it has one."""
    try:
        parsed = json.loads(body)
    except ValueError:
        return None
    return parsed.get("error") if isinstance(parsed, dict) else None


def _error_description(body: str) -> str | None:
    """Return Somtoday's own explanation of an error, safe to log.

    Anything long enough to be a token or code is blanked out, so the log keeps
    its promise of never holding a secret.
    """
    try:
        parsed = json.loads(body)
    except ValueError:
        return None
    text = parsed.get("error_description") if isinstance(parsed, dict) else None
    if not isinstance(text, str) or not text.strip():
        return None
    return _SECRET_RE.sub("…", " ".join(text.split()))[:_MAX_DESCRIPTION]


class SomtodayAuth:
    """Holds the token set and keeps the access token fresh.

    One instance per config entry. :meth:`async_get_access_token` is the only
    entry point: it refreshes when needed, under a lock so two concurrent
    callers never spend the same rotating refresh token twice.
    """

    def __init__(
        self,
        session: aiohttp.ClientSession,
        tokens: SomtodayTokens,
        on_tokens_updated: Callable[[SomtodayTokens], None] | None = None,
        rejections: RejectionClock | None = None,
    ) -> None:
        """Initialise with an already-obtained token set."""
        self._session = session
        self._tokens = tokens
        self._on_tokens_updated = on_tokens_updated
        self._rejections = rejections if rejections is not None else RejectionClock()
        self._lock = asyncio.Lock()

    def session_rejected(self, err: SomtodaySessionRejected) -> SomtodayAuthError:
        """Return the error to raise for a refused session.

        Within the grace period that is ``err`` itself (retryable); once
        Somtoday has refused the session for longer, it becomes
        :class:`SomtodayInvalidAuth` and Home Assistant asks for a new login.
        """
        now = datetime.now(timezone.utc)
        if self._rejections.since is None:
            self._rejections.since = now
            _LOGGER.warning(
                "Somtoday refused the stored session; keeping it and retrying. "
                "A new sign-in is only requested if this lasts %s",
                SESSION_REJECTION_GRACE,
            )
        if now - self._rejections.since >= SESSION_REJECTION_GRACE:
            return SomtodayInvalidAuth(
                f"Somtoday kept rejecting the stored session for "
                f"{SESSION_REJECTION_GRACE}: {err}"
            )
        return err

    @property
    def tokens(self) -> SomtodayTokens:
        """Return the current token set."""
        return self._tokens

    @property
    def api_url(self) -> str:
        """Return the account's Somtoday API base URL."""
        return self._tokens.api_url

    def _log_failed_refresh(self, err: SomtodayAuthError) -> None:
        """Log why a refresh failed.

        Home Assistant only logs setup retries at info level, which hid what
        happened before a session turned out to be dead.
        """
        if isinstance(err, SomtodayInvalidAuth):
            _LOGGER.warning(
                "Refreshing the Somtoday session failed for good, a new sign-in "
                "is needed (access token expiry: %s): %s",
                self._tokens.expires_at.isoformat(timespec="seconds"),
                err,
            )
            return
        _LOGGER.warning(
            "Refreshing the Somtoday session failed, will retry "
            "(access token expiry: %s): %s",
            self._tokens.expires_at.isoformat(timespec="seconds"),
            err,
        )

    async def async_get_access_token(self) -> str:
        """Return a valid access token, refreshing it first when needed."""
        if not self._tokens.is_expired:
            return self._tokens.access_token

        async with self._lock:
            # Re-check inside the lock: another caller may have refreshed while
            # we waited, and the refresh token they used is now spent.
            if not self._tokens.is_expired:
                return self._tokens.access_token

            _LOGGER.debug("Access token expired, refreshing")
            try:
                tokens = await async_refresh_tokens(
                    self._session, self._tokens.refresh_token
                )
            except SomtodaySessionRejected as err:
                self._log_failed_refresh(err)
                raise self.session_rejected(err) from err
            except SomtodayAuthError as err:
                self._log_failed_refresh(err)
                raise
            self._rejections.since = None
            # Refresh responses can omit account metadata. The parser has to
            # supply a default URL for first-time logins, so detect that default
            # here and keep the entry's already-proven endpoint instead.
            if tokens.api_url == DEFAULT_API_URL and self._tokens.api_url:
                tokens.api_url = self._tokens.api_url
            if tokens.tenant is None:
                tokens.tenant = self._tokens.tenant
            self._tokens = tokens
            # Refresh tokens are single-use and rotate. Persist the replacement
            # before making any data API call, so a later request failure or HA
            # restart cannot strand the entry with the already-spent token.
            if self._on_tokens_updated is not None:
                self._on_tokens_updated(tokens)
            return tokens.access_token
