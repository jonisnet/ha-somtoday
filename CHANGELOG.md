# Changelog

All notable changes to the Somtoday integration are documented here.
Development happens in beta releases (`X.Y.Z-beta.N`) between occasional real
releases, where this file is consolidated into one summary per real version.


## 0.2.2

### Fixed
- **A restart no longer refreshes the session without need.** Every refresh
  spends a single-use token, and when Somtoday's answer does not arrive the
  session is lost. The access token is now kept in the config entry too, so a
  restart within the hour it is valid for goes on with it. This lowers the
  chance of having to sign in again; a hiccup during a regular refresh can
  still cost the session.
- A timeout while refreshing is handled like any other network error.

### Changed
- **Failed refreshes are visible in the log** as a warning, with the status and
  Somtoday's own explanation. Anything that looks like a token is left out.
- The README said Home Assistant stores the tokens encrypted. It does not: they
  are in `.storage` as plain text, and so in backups.


## 0.2.1

### Fixed
- **Messages finally come through.** Somtoday's conversations carry no `self`
  link, so every message was dropped and `get_records` always answered
  `messages: []`. The id now comes from the `koppeling` link, with a stable
  fallback. Thanks to @Marcel-Tegelaar (#14).
- **No grade in the event.** `somtoday_new_record` for a grade carried
  `<id>:<result>` in `uids`, so the result ended up in the recorder database.
  It now carries only the grade's id; a changed result still counts as new.

### Added
- Messages the account sent itself are listed too (*Verzonden items*), with
  `folder` (`inbox` or `sent`) and `recipients`. They are never unread and
  never announced as a new message (#14).


## 0.2.0

### Added
- **Everything Somtoday shares with your account.** New sensors per student:
  *Next holiday* (with countdown, the year's holidays and school-year
  progress), *Class* (class, year, programme, location and full subject names),
  *Assignments to hand in* (deadline and status) and *Somtoday notices*
  (outages and maintenance). Homework items gain `time_indication` and `links`.
- **Grades, subject averages, absences, measures and messages**, served by the
  new `somtoday.get_records` service instead of entities, because every
  signed-in user can read every entity. The integration options get one list of
  users per category; nobody is on it until you add them. Automations and the
  blueprint always get everything. Messages are never marked as read.
- **Both levels of a dual-level class.** Somtoday grades vmbo BB/KB classes on
  two levels per test. Grades gain `level`, `alt_level`, `alt_result`,
  `alt_value` and `alt_sufficient`; subject averages gain `alt_value` and
  `alt_sufficient`. The other level's average is read from its own field.
- **`somtoday_new_record` events** for new grades (including a changed result),
  absences, measures, messages, assignments and Somtoday notices. Confidential
  kinds carry ids only. What was seen survives a restart, and the first poll
  learns silently.
- **A notification blueprint**, `somtoday_meldingen.yaml`: one automation for
  every kind, with a section per kind to pick who gets it, who sees the content
  (the grade, the start of a message) instead of only "something new came in",
  which child it is about, which level of a dual-level grade to show, and which
  tab of the Somtoday Card opens when the notification is tapped
  (`?somtoday_view=`, Somtoday Card 0.4.0+).
- Lessons carry their `title`, also in the week sensors and the
  timetable-change event, so a block without a subject ("STARR") can be named.

### Changed
- The planner's user list in the options is now a list of Home Assistant users
  to tick instead of a text field with user ids.

### Fixed
- **Far fewer "sign in again" requests.** Home Assistant no longer asks for a
  new Somtoday login the moment Somtoday refuses the stored session. A refused
  refresh (HTTP 403), a fresh access token that is refused (401) and server
  errors (500) are treated as temporary: the session is kept, the sensors keep
  their last data, and the integration tries again on the next update. Only
  when Somtoday keeps refusing the session for **6 hours**, or explicitly says
  the token is invalid (`invalid_grant`), does Home Assistant start the
  re-authentication flow. When Somtoday spends the old token but never
  delivers the new one (the 500 case), no client can recover that session; you
  are then still asked to sign in, but after 6 hours instead of within half an
  hour.

## 0.1.10

### Fixed
- **Lesson material is recognised.** Somtoday marks some study-guide items as
  `LESSTOF` (what was covered in class). These used to be logged as an
  unrecognised type and reported as `unknown`, which also made them count as
  open homework. They now have their own type, `lesson_material`, and no longer
  count towards *Open homework*: they describe the lesson, they are not work to
  hand in.

## 0.1.9

### Added
- **A Schedule changes sensor per student** (`Roosterwijzigingen`). Its state is
  when the most recent timetable change came in; the `changes` attribute lists
  every change of the last fourteen days, newest first, each with its
  `detected_at` moment, what changed and what it was before. Somtoday never says
  when a lesson was changed, so the moment shown is when the integration first
  saw it. The log is kept in `.storage`, so it survives a restart. The Somtoday
  Card shows it in its new *Changes* view.

## 0.1.8

### Fixed
- **Somtoday Login Helper 0.1.4 accepts the callback produced by the live login.**
  Somtoday appends the explicit default port `:443` to the custom callback URL.
  Version 0.1.3 observed the redirect but rejected that otherwise valid URL.
  The helper now accepts only no explicit port or exactly port `443`; every
  other port remains rejected.
- **The listener also observes every request type on the login host.** This
  keeps the helper compatible if Somtoday submits a future login with fetch or
  XHR instead of a document request.
- **The browser smoke test now uses the callback shape captured from the live
  Somtoday login**, including its explicit port and document redirect.

## 0.1.7

### Fixed
- **Somtoday Login Helper 0.1.3 now catches the redirect users actually get.**
  Some successful Somtoday login routes omit OAuth `state`; the helper
  previously rejected those valid callbacks. It now accepts the same callback
  shape as Home Assistant, observes both the redirect event and its
  `Location` header, and automatically replaces the unchanged login tab with
  a visible result page.
- **The Windows setup helper survives browser profile selection.** It first
  opens Chrome or Edge normally, waits for the user to select the intended
  profile, and only then opens the extensions page. The internal extensions
  address is also copied to the clipboard as a reliable fallback.

## 0.1.6

### Added
- **A manual Reconfigure action for refreshing Somtoday credentials.** It uses
  the same PKCE login and account-identity check as automatic reauthentication,
  so a token can be replaced without deleting the integration or accidentally
  binding its entities to another account.

### Fixed
- **Rotated refresh tokens are persisted immediately.** Somtoday replaces a
  refresh token whenever it is used. The integration previously saved the new
  token only after every data request had completed, so a later request failure
  or restart could leave the already-spent token on disk. The replacement is
  now stored before the first data request, and the OAuth client embedded in a
  JWT-shaped refresh token is retained when present.
- **A bare HTTP 403 during refresh gets one controlled retry, then starts
  reauthentication.** Invalid tokens normally produce OAuth `invalid_grant`,
  while a bare 403 may come from Somtoday's edge proxy. Authorization-code and
  normal API 403 responses remain retryable and never create a reauth loop.

## 0.1.5

### Added
- **An optional Manifest V3 Somtoday Login Helper feasibility release.** It
  catches only the exact custom-scheme OAuth callback from Somtoday's login
  host, keeps it in memory for at most five minutes, and makes it available to
  copy into the existing config flow. It lives in `login_helper/`, has its own
  dependency-free tests and security documentation, and does not alter the
  integration or replace the DevTools fallback.
- **A downloadable Login Helper ZIP with a small Windows setup assistant.** It
  opens the correct Chrome or Edge extensions page and the folder to select,
  reducing installation to extracting the ZIP, enabling Developer mode and
  choosing **Load unpacked**. Browser-store installation is deliberately not
  implied: Chrome and Edge do not allow one-click installation from GitHub.
  Version 0.1.2 starts the selected browser in a new window and shows the exact
  internal extensions address as a fallback when Windows cannot open it.

## 0.1.4

### Added
- **A blueprint for the schedule-change notification.** Phones are picked from
  a searchable device list and the notify service names are derived from them,
  so nobody has to type `notify.mobile_app_...` by hand — which is exactly
  where the plain YAML version kept going wrong. Two groups of recipients can
  each get their own dashboard to land on, the day window is a slider that
  still bridges the weekend, and a parent account can limit it to one child.
  Home Assistant has no dashboard picker, so those paths stay text fields.

### Fixed
- **On a parent account every child showed every child's homework**
  ([#1](https://github.com/jonisnet/ha-somtoday/issues/1)). Somtoday's
  per-student homework filter only concerns differentiated work; a parent
  account still gets all children's items back from each call. Every item now
  carries its students (`additional=leerlingen`) and is only kept for the
  children it names — the same split Somtoday's own app makes. This fixes
  `upcoming_work`, `open_homework` and `next_test`. An item that arrives
  without a student list is kept for everyone, so a single-student account
  never loses homework over it.
- **Deprecation warning about `device_registry.async_get_device`**
  ([#2](https://github.com/jonisnet/ha-somtoday/issues/2)), which stops working
  in Home Assistant 2027.8. The schedule-change event now looks up the child's
  device among this entry's own devices, which works on every supported
  Home Assistant version.
- Replaced real teacher abbreviations in the test data with invented ones.
- **The `future_week` sensors had no name.** Same class of miss as the four
  before them: a `translation_key` used in code that was never declared, which
  hassfest does not check. The local validation script does.

## 0.1.3

### Changed
- **Eight future timetable weeks are now available to dashboard cards.** Each
  week is exposed separately to keep entity attributes comfortably below Home
  Assistant's size limits. Existing entries with a shorter fetch option are
  transparently given the full eight-week card window.
- **The example notification only covers the next few days now**, and links
  each recipient to their own dashboard. Two days ahead normally; Thursday and
  Friday reach through to Monday, because a Friday change to Monday's timetable
  is exactly what is worth knowing on Friday. A change three weeks out no longer
  interrupts anyone, and when every change falls outside the window nothing is
  sent at all.

  This filtering deliberately lives in the automation rather than in the
  integration: the event reports every change it can see, and how far ahead is
  worth interrupting someone for is a question about people, not about data.
  Adjusting it needs no new release.

## 0.1.2

### Fixed
- **A newly published week is no longer announced as eight new lessons.**
  Schools release the timetable a fortnight or so ahead, and a day nobody had
  any data for suddenly having lessons was being reported as eight `added`
  changes. That is the schedule being published, not changed. Only lessons
  landing on a day that already had lessons count as an insertion now — a
  genuinely extra lesson is still reported.
- **The example automation logged a template error per change per device.**
  It read `c.previous`, which does not exist on an `added` change; a missing
  key is an error in Home Assistant's templating even when the surrounding
  `if` handles it. It uses `c.get('previous')` now. The message itself was
  always correct — this only filled the log.

## 0.1.1

### Fixed
- **The calendar no longer loses days you have already lived through.** The
  fetch window looked back a fixed one day, so at midnight the day before
  yesterday simply vanished. It now reaches back to the Monday of the current
  week, so the week you are in keeps all of its days and rolls over only when
  the next week starts. A timetable is a record of the week as much as a plan
  for it, and quietly rewriting the part that already happened is worse than
  fetching a few extra days.

  This does not change notifications: change detection has always ignored
  lessons that have already started, so days dropping off the back of the
  window could never produce a "removed" message. There are now tests naming
  that scenario explicitly.

## 0.1.0

### Fixed
- **Removed a real first name from the example automation.** The
  notification example listed notify services named after an actual child
  (`mobile_app_telefoon_van_<name>`); they are now generic. No school name,
  surname or account identifier was ever present in this repository.

## 0.0.2

### Changed
- **The schedule window now defaults to four weeks instead of two.** The normal
  week is derived from the pattern across the weeks actually held, so the window
  doubles as the sample size for that derivation: at two weeks a recurring slot
  is barely distinguishable from a coincidence, at four it is a pattern. The
  30-day choice became 28 so the options read 1, 2, 3 and 4 weeks.
- An entry configured with the old 30-day window now falls back to the default
  in the options form rather than opening a blank dropdown, which would read as
  the setting having been lost.

### Fixed
- **Four sensors had no name.** `today`, `next_week`, `upcoming_work` and
  `planner` referenced translation keys that were never declared, so Home
  Assistant had nothing to call them. Three were also missing an icon. hassfest
  does not check that a `translation_key` used in code actually exists, which is
  why CI passed on 0.0.1 with this in it.

### Added
- A release workflow that builds `somtoday.zip` from the released tag and
  attaches it, and fails the release if `manifest.json` and the tag disagree.

## 0.0.1

First release. Read-only access to a student's Somtoday timetable, homework and
tests.

### Added
- **Next-week and upcoming-schoolwork sensors** for richer dashboard timelines.
- **Local student planner** stored in Home Assistant, with add/delete services,
  administrator access and an option to grant specific users edit rights.
- **Today sensor** with the complete current school day. Unlike the next-school-
  day sensor, it keeps today's finished and cancelled lessons visible until
  midnight.
- **Authorization code + PKCE login**, completed in the user's own browser and
  finished by pasting the failed `somtoday://` redirect back into Home
  Assistant. Works for every school, including SSO and two-factor ones, and no
  password ever reaches Home Assistant. Only the refresh token is persisted;
  rotated tokens are written back on every poll.
- **Re-authentication flow** using the same paste step, guarded so that signing
  in with a *different* Somtoday account aborts instead of silently rebinding
  the existing entities.
- **One device per student**, so a parent account with several children gets a
  separate, unambiguous set of entities for each.
- **`calendar` entity** with the full timetable. Cancelled lessons stay visible
  with a `Vervallen: ` prefix rather than disappearing, so a dropped lesson is
  distinguishable from an empty slot. Any period outside the cached window is
  fetched on demand instead of coming back empty.
- **Sensors**: current lesson, next lesson, next school day (with the whole
  day's lesson list as an attribute), open homework, next test, and a
  diagnostic last-update sensor.
- **Options flow**: refresh interval (15 minutes to 4 hours, default 30) and how
  far ahead the schedule is pre-fetched (1 to 4 weeks, default 2).
- **Dutch and English translations**, with Dutch error messages that explain
  what to do rather than what failed.
- **Diagnostics** reporting structure rather than redacted payloads — counts,
  statuses, timings and field coverage, with no name, teacher, room, homework
  topic or token in the output. The account belongs to a child and diagnostics
  end up on public issues.
- **Example automations and dashboard cards** in `examples/`.

### Fixed
- **Copying the address bar before the login finished now says so.** That URL
  carries an `auth=` parameter and no code, and the generic "no login code
  found" gave the user nothing to act on. It is the most common mistake by far,
  so it gets its own message telling them to finish signing in first.
- **A wrong paste no longer invalidates the login the user has open.** The
  authorization link used to be regenerated on every re-render, including after
  a paste that never reached Somtoday. The code they were about to receive was
  bound to the *old* challenge, so a new verifier turned a recoverable typo into
  a PKCE mismatch and a second full login. The link is now only replaced when it
  is genuinely spent — after a rejected code, a failed exchange, or an account
  with no students.

- **Chrome users could not complete the login at all.** Chrome silently
  discards redirects to schemes it has no handler for - no error page, no
  address-bar change - so the `somtoday://` redirect carrying the code was
  invisible, and the instructions ("copy the address from the address bar")
  described something that never appears there. Somtoday's OAuth client rejects
  every alternative redirect address with HTTP 400, so there is no redirect a
  browser could show instead. The config flow now says this outright and walks
  through reading the `location` header out of DevTools, and the input field
  accepts that paste: it looks for the code anywhere in the text, so a whole
  `location:` line or a block of copied response headers works.

- **The DevTools instructions pointed at the wrong request.** They said to
  click the topmost entry in Chrome's Network list, but Chrome appends new
  requests to the *bottom* - so the top entry is the original authorization
  request, whose `location` points straight back at the login page. Following
  the instructions literally produced exactly the symptom they were meant to
  cure. They now say to search the request list for `somtoday://` instead,
  which lands on the right response regardless of ordering.

- **"Could not reach Somtoday" now says why, in the log.** The token exchange
  is the first request Home Assistant itself makes to Somtoday - everything
  before it happens in the user's browser - so it is exactly where a DNS,
  firewall or outage problem on the Home Assistant host first surfaces. Both
  that failure and a failing account read are logged at error level with the
  underlying status, instead of at debug: asking someone to enable debug
  logging for an integration they have not managed to add yet means editing
  `configuration.yaml`. The two are worded differently, because "cannot reach
  the login host" and "signed in but cannot reach the data API" have different
  fixes. Neither message can contain a code or a token.

- **Somtoday's `206 Partial Content` was treated as a failure, and its list
  endpoints are paginated.** Reading the student list came back 206, the client
  accepted only 200, and setup died with "Could not reach Somtoday" on an
  account that had signed in perfectly. Beyond unblocking setup this was a
  correctness bug waiting to happen: only the first page was ever read, and a
  fortnight of lessons passes a hundred appointments easily, so the schedule
  would have been silently short. The client now walks the pages, requesting
  `Range: items=…` and stopping on a short page - a rule that holds whether or
  not the server sends a usable `Content-Range`, and that cannot be talked into
  looping by a header that never advances.

### Added
- **Schedule-change detection**, fired as `somtoday_schedule_changed`. The
  coordinator compares each poll against the previous one and reports lessons
  cancelled, reinstated, moved, given another room or teacher, added or
  removed — each with a `previous` block holding the same fields as they were,
  so a notification can put "was" and "now" side by side without special-casing
  per change type. One event per student per poll with every change batched, so
  a whole day being dropped is one notification rather than seven, and a
  `device_id` on the payload so a parent account can route per child.
- **`examples/automations/notify_schedule_changed.yaml`** — notifies several
  devices, showing the old and new details together.
- **`examples/dashboards/somtoday_overzicht.yaml`** — status, the day's
  timetable with the current lesson marked and cancellations struck through,
  the next test with a countdown, and homework by due date. Built from Home
  Assistant's own cards, so it needs no extra install.

- **A derived normal week, and the active week measured against it.** Somtoday
  has no base-timetable endpoint, so the normal week is worked out from the
  pattern: per weekday and lesson period, the most common lesson across the
  weeks held, requiring at least two distinct weeks before a slot counts and
  excluding cancelled lessons from the vote. The active-week sensor then marks
  each lesson as `cancelled`, `different_room`, `different_teacher`,
  `different_time`, `extra` or unchanged, and lists per day the normal-week
  lessons that have no appointment this week — otherwise a quietly removed
  lesson would just be absent. `weeks_observed` is published so the derivation
  can be read with the right amount of trust, and the base-week sensor is
  disabled by default rather than quietly presenting a one-week guess as the
  timetable.
- **`examples/dashboards/weekrooster.yaml`** — the active week with deviations
  flagged, and the normal week underneath.

### Fixed
- **The notification example built the service name with a trap in it.** It
  prefixed `notify.` onto each `for_each` entry, so pasting the full service
  name — which is what Developer tools → Actions shows, and therefore what
  anyone would paste — produced `notify.notify.<device>` and a "Template
  rendered invalid service" error. The list now takes full service names and
  the action passes them through unchanged.
- **A manual Run no longer looks like a broken template.** Pressing Run
  executes the actions with no trigger, so `trigger.event.data` raised
  `UndefinedError` — which reads as a broken automation rather than as "this
  needs an event". Both templates now fall back to a short explanation, and the
  README documents firing the event from Developer tools to test it properly.

- **`subject_short` on the week views**, because a horizontal week grid needs
  abbreviations — "lichamelijke opvoeding" wraps into an unreadable stack in a
  150px column.
- **`examples/dashboards/weekrooster_horizontaal.yaml`** — the week as coloured
  lesson blocks in columns side by side, laid out with `flex-wrap` rather than
  a fixed column count, so it reflows on the width actually available instead
  of on guessed breakpoints. A single card, for a sections view.
- **`examples/dashboards/huiswerk_en_toets.yaml`** — homework and the next test
  as colour-accented blocks, each with the teacher's full description behind a
  native `<details>` expander. A markdown card has no `tap_action` and no click
  handler, so a real dialog needs a custom card or browser_mod; a disclosure
  element is the interaction that is actually available without a dependency.

### Deliberate decisions
- **The `somtodaypython` package is not used.** It is synchronous (its async
  support was explicitly removed), had no release after August 2025, warns in
  its own README to expect authentication bugs, and does not implement SSO.
  Home Assistant needs async I/O, so the client lives in `api.py` instead.
- **No username/password login.** Somtoday disabled the OAuth2 password grant
  (`Password grant is disabled for insecure clients`), and the alternative —
  POSTing to the login page's form fields — is HTML scraping that breaks on
  every UI change and fails outright at SSO schools.
- **No school picker.** The community docs look schools up in
  `servers.somtoday.nl/organisaties.json`, which Somtoday removed in February
  2025. Omitting `tenant_uuid` from the authorization request makes Somtoday
  show its own school picker instead, which is both more robust and less work
  for the user.
- **No iCalendar mode.** Somtoday's official iCalendar feed carries schedule
  appointments only — no homework, no tests — and is unavailable to parent
  accounts. Home Assistant's built-in Remote Calendar integration already reads
  any ICS URL, so reimplementing it here would duplicate core for less data.
- **Grades, absences and messages are out of scope for now.** They are
  reachable, but they are the most sensitive data in the account.
- **An unrecognised lesson status is reported as `unknown`, never guessed.**
  Silently reporting a dropped lesson as scheduled would be worse than an
  honest gap, so unmapped values are surfaced with a one-shot warning and a
  link to open an issue.
