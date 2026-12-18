"""The Somtoday integration."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import SomtodayApiClient
from .auth import (
    RejectionClock,
    SomtodayAuth,
    SomtodayTokens,
    tokens_from_entry,
    tokens_to_entry,
)
from .changelog import SomtodayChangeLog
from .confidential import SERVICE_SCHEMA as GET_RECORDS_SCHEMA
from .confidential import async_get_records
from .const import (
    DOMAIN,
    PLATFORMS,
    SERVICE_GET_RECORDS,
    SERVICE_PLANNER_ADD,
    SERVICE_PLANNER_DELETE,
)
from .coordinator import SomtodayCoordinator
from .extras import SeenRecords
from .planner import SomtodayPlanner

_LOGGER = logging.getLogger(__name__)


@dataclass
class SomtodayData:
    """Runtime data attached to a Somtoday config entry."""

    client: SomtodayApiClient
    coordinator: SomtodayCoordinator
    planner: SomtodayPlanner
    change_log: SomtodayChangeLog


type SomtodayConfigEntry = ConfigEntry[SomtodayData]


async def async_setup_entry(hass: HomeAssistant, entry: SomtodayConfigEntry) -> bool:
    """Set up Somtoday from a config entry."""
    session = async_get_clientsession(hass)

    # The access token is persisted next to the refresh token, so a restart
    # within its hour needs no refresh. Every refresh spends a single-use token,
    # and one whose answer never arrives costs the user a new sign-in.
    tokens = tokens_from_entry(entry.data)

    def persist_tokens(updated: SomtodayTokens) -> None:
        """Immediately persist a refreshed token set and related metadata."""
        data = {**entry.data, **tokens_to_entry(updated)}
        if data != entry.data:
            hass.config_entries.async_update_entry(entry, data=data)

    # Kept in hass.data so a Somtoday hiccup that spans several setup retries
    # is still measured from its first refusal.
    rejections: RejectionClock = (
        hass.data.setdefault(DOMAIN, {})
        .setdefault("session_rejections", {})
        .setdefault(entry.entry_id, RejectionClock())
    )
    auth = SomtodayAuth(
        session, tokens, on_tokens_updated=persist_tokens, rejections=rejections
    )
    client = SomtodayApiClient(session, auth)
    coordinator = SomtodayCoordinator(hass, entry, client)
    planner = SomtodayPlanner(hass, entry.entry_id, dict(entry.options))
    await planner.async_load()
    # Loaded before the first refresh, so a change seen on that refresh is never
    # written over by the stored log arriving late.
    change_log = SomtodayChangeLog(hass, entry.entry_id)
    await change_log.async_load()
    coordinator.change_log = change_log
    # Loaded before the first refresh for the same reason: otherwise every
    # grade of the school year would look new after each restart.
    seen = SeenRecords(hass, entry.entry_id)
    await seen.async_load()
    coordinator.seen = seen

    entry.runtime_data = SomtodayData(
        client=client, coordinator=coordinator, planner=planner, change_log=change_log
    )

    # The first refresh runs here, before the platforms are forwarded: from a
    # forwarded platform Home Assistant cannot catch ConfigEntryNotReady and
    # would half-set-up the entry. It also guarantees every platform sees a
    # populated student list when it registers its entities.
    await coordinator.async_config_entry_first_refresh()

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _async_register_services(hass)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SomtodayConfigEntry) -> bool:
    """Unload a Somtoday config entry.

    The aiohttp session is Home Assistant's shared one, so there is nothing to
    close here — Somtoday is authenticated with a bearer header rather than
    cookies, so no per-entry jar is needed either.
    """
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


def _planner_for(hass: HomeAssistant, entry_id: str) -> SomtodayPlanner:
    entry = hass.config_entries.async_get_entry(entry_id)
    if entry is None or not isinstance(
        getattr(entry, "runtime_data", None), SomtodayData
    ):
        raise HomeAssistantError("Unknown Somtoday config entry")
    return entry.runtime_data.planner


def _async_register_services(hass: HomeAssistant) -> None:
    async def add(call: ServiceCall) -> dict[str, Any]:
        return await _planner_for(hass, call.data["config_entry_id"]).async_add(call)

    async def delete(call: ServiceCall) -> None:
        await _planner_for(hass, call.data["config_entry_id"]).async_delete(call)

    async def get_records(call: ServiceCall) -> dict[str, Any]:
        return await async_get_records(hass, call)

    if not hass.services.has_service(DOMAIN, SERVICE_GET_RECORDS):
        hass.services.async_register(
            DOMAIN,
            SERVICE_GET_RECORDS,
            get_records,
            schema=GET_RECORDS_SCHEMA,
            supports_response=SupportsResponse.ONLY,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_PLANNER_ADD):
        hass.services.async_register(
            DOMAIN,
            SERVICE_PLANNER_ADD,
            add,
            schema=vol.Schema(
                {
                    vol.Required("config_entry_id"): cv.string,
                    vol.Required("student_id"): vol.Coerce(int),
                    vol.Required("title"): cv.string,
                    vol.Required("start"): cv.datetime,
                    vol.Required("end"): cv.datetime,
                    vol.Optional("description", default=""): cv.string,
                }
            ),
            supports_response=SupportsResponse.OPTIONAL,
        )
        hass.services.async_register(
            DOMAIN,
            SERVICE_PLANNER_DELETE,
            delete,
            schema=vol.Schema(
                {
                    vol.Required("config_entry_id"): cv.string,
                    vol.Required("item_id"): cv.string,
                }
            ),
        )
