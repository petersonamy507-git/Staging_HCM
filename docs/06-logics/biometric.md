# Logic: biometric devices and punch grouping

Read this when: punches look wrong, a device does not sync, or you add a device type.
Skip it when: you edit attendance by hand (see [attendance.md](attendance.md)).

## Purpose
Read raw punches from ZKTeco devices (or a pushed/uploaded log) and turn them into each employee's thumb in and thumb out per shift.

## Where the code lives
- `backend/app/services/zk_device.py`: `check_address` (private IPs only), `fetch_punches(host, port, password)`, `set_clock`, `DeviceError`.
- `backend/app/services/device_sync.py`: `device_rows`, `address_of`, `sync_row`, `sync_all`, `start(minutes)`; `EARLIEST = 2015-01-01`.
- `backend/app/services/punches.py`: `parse_time`, `parse_log`, `shift_days`, `ingest`; `LEAD_HOURS = 4`, `LATE_HOURS = 5`, `OFF_DAY_OUT_HOURS = 8`, `DUPLICATE_SECONDS = 300`, `ShiftDay`, `in_out`, `MANUAL_SOURCES = {"amend", "request", "upload"}`, `MAX_LINES = 50,000`.
- Endpoints in `backend/app/api/v1/endpoints/attendance.py`: `/attendance/device-punches`, `/device-punches/upload`, `/devices/sync`, `/devices/set-time`, `/device-key`.
- Frontend: Organization Settings > Biometric Device Settings (`src/components/pages/BiometricPage.tsx`, device list `biometricDeviceCatalog` in `src/data/orgCatalogs.ts` with row actions Sync Now and Set Time).

## Inputs
- Device rows `org-biometric-device`: cells `[IP, Port, DeviceType, Station, Password, LastSync, Name, PublicAddress]`. Live: 10 devices (INOVIOTECH - NASTP 10.100.1.5, INOVIOTECH-2 - NASTP 10.100.1.4, THE ORION STUDIOS 10.7.1.5, THE APEX SOLUTIONS 10.3.1.5, JD TECH 10.1.1.5, THE INK BLAZE 10.2.101.5, THE VANGUARD STUDIOS 10.5.101.5, INOVIOTECH (ALPHA) - PECHS 10.1.1.4, INV2(ZEN) 10.4.101.5, THE CODEX SYSTEMS 10.8.101.5, all port 4370) each with its public address host:port (for example 113.203.239.254:52561) plus the older `10.100.3.20 MB360`.
- Punch lines `(punch_code, datetime)` or `(punch_code, datetime, state)`; the device read (`zk_device.fetch_punches`) gives the state the person pressed: Check-In/Overtime-In `in`, Check-Out/Overtime-Out `out`, break keys `break`; a text log or a push has no state. Employees matched by `employees.punch`.
- The employee's shifts for the days around each punch (`attendance.plan`, `attendance.shifts`).

## Rules
1. Devices are read every `DEVICE_SYNC_MINUTES` (5) by a daemon thread started in `app/main.py`, and on Sync Now. Not under tests.
2. A device is tried on its company address first, then on its public address (`addresses_of`, `with_each_address`). `check_address` refuses multicast, unspecified and `.255` addresses and text that is not an IP. Connection timeout 10 seconds. A failed device is logged and skipped. The round reads all active devices at the same time and saves them one after the other; Inactive rows and duplicate addresses are skipped.
3. Punches before 2015-01-01 or more than a day in the future are ignored and counted as `ignored` (a device with an unset clock reported year 2000; Set Time fixes the clock).
4. Unknown punch codes are reported (`unknown_codes`, first 50) and not saved.
5. **Grouping by shift** (`shift_days`): for each scheduled shift instance, its window runs from 4 hours before the start to 5 hours after the end, never past the halfway point to the neighbouring shift instance. A punch inside a window belongs to that shift's day. The first punch is the thumb in, the last the thumb out (`in_out`); every punch between them is ignored. Taps less than `DUPLICATE_SECONDS` (5 minutes) apart are one punch, so a double tap never becomes a sign-out. Shift length comes from the shift itself, so 5, 7 or 10 hour shifts work.
5b. **Sign-out only from a Check-Out punch** (30 Oct 2026, owner's QA): when the device said which punches are Check-Outs (`device_punches.state`), the sign-in is the first Check-In and the sign-out the last Check-Out after it. A day with no Check-Out punch has no sign-out, so `evaluate` makes it Missing Attendance (it also lands in the dashboard's Missing Entry list); a later Check-Out completes it. Punches with no state keep rule 5a / the first-and-last fallback. Raw punches saved before the migration learn their state the next time the device is read (the 5-minute reader does this), and the day is then regrouped from the raw punches with their states; saved day times that no raw punch accounts for stay as they were.
5a. **One punch only** (a missing punch): in the first half of its shift it is the sign-in and the sign-out is blank; from the middle of the shift on it is the sign-out and the sign-in is blank (the day then reads Missing Attendance either way). The middle is worked out from the shift's own start and end, so it holds for night shifts that cross midnight. A day with no shift keeps a lone punch as the sign-in.
6. A night shift (21:00 to 06:00) therefore owns its morning punch; that punch is never the next day's thumb in. The row keeps `date_out` = next day.
7. Punches on days with no shift (days off, unscheduled) group by calendar day.
7a. **A late Check-Out on the day off after a night shift** (16 Nov 2026, owner's QA; `_night_before`): a punch the device marked Check-Out, on a day with no shift, within `OFF_DAY_OUT_HOURS` (8) of the end of a night shift that ended that same morning, and with no day-off punch before it, is that night shift's thumb out, not a day-off punch. The day off gets no row and stays Holiday (weekend) instead of Missing Att On Holiday. When the night's row was corrected by hand (rule 10) the punch is simply not used. A Check-In first (real work on the day off), a punch with no state, or a Check-Out more than 8 hours after the shift keep rule 7.
8. Punches outside every window on a scheduled day are not stored (a stray 08:00 punch on a night-shift day is dropped).
9a. **Only the days a read concerns are written** (31 Oct 2026): the pool of raw punches reaches 3 days before and 4 days after a read's punches for context, but only days within one day of those punches are saved or deleted, so a shift cut by the edge of the pool never overwrites a correct day made from another device's punches.
9. Re-reading a device is idempotent: the stored `device` punches for the range are pooled with the new ones and regrouped; a `device` row whose day no longer has punches is deleted.
10. Days with a time whose source is `amend`, `request` or `upload` are never changed by a device (`kept_manual_days`).
11. After ingest the caller runs `attendance.refresh_status` for the touched employees and range and writes an audit row `device_sync`.
12. `X-Device-Key` push: the key is created on first `GET /attendance/device-key` (write:setting) and compared with `hmac`; `rotate=true` replaces it.
13. Log upload accepts tab or comma separated `code<TAB>yyyy-mm-dd HH:MM:SS` lines (ZKTeco export) or an .xlsx with two columns.

14. **Connection check** (`POST /attendance/devices/status`, `device_sync.check_row`): every device is probed at the same time (`zk_device.probe`, 5 s timeout) on its network address, then its public address; the answer is connected (serial, device clock, users, stored punches) or not connected with the reason. Nothing is stored. Manage Devices shows it in a Connection column (when the list opens and every 2 minutes), and saving a device checks it and reads its punches at once when it answers.
### Device key and device addresses (24 Nov 2026)
- The device key is kept as SHA-256 (`deviceKeyHash`) with its last four characters (`deviceKeyHint`); `punches.new_device_key` returns the key once, `device_key_matches` compares hashes in constant time, `device_key_status` answers `{exists, hint}`. A plain-text `deviceKey` of an earlier version is hashed the first time it is read. None of the three fields can be read or written through `/settings/biometric`.
- `POST /attendance/device-punches`: 10 wrong keys from one address in 15 minutes (`WRONG_KEY_LIMIT`, `WRONG_KEY_WINDOW`) and that address gets 429 until the window passes; each refusal is audited with the address.
- `zk_device.check_address(host, port)` runs before every read, probe and clock set: see `15-integrations.md` for the rule and `DEVICE_NETWORKS` / `DEVICE_PORTS`.
- The log upload takes `.txt`, `.dat`, `.csv`, `.log` (text only: a zip header or zero bytes are refused) or a real `.xlsx`.

## Edge cases
- The device clock was 2000 when first connected; punches were recovered by setting the time and using the clock offset.
- Regrouping the live data moved 4,630 device rows to 4,173 (morning punches merged into the night before).
- A device user id that differs from the punch code is reported as unknown.

## Sample
Shift `Night` 21:00 to 06:00 on 2 and 3 March; stamps 2026-03-02 21:30, 2026-03-03 06:29, 2026-03-03 21:12, 2026-03-04 06:05 → two rows: day 2026-03-02 (21:30 → 06:29 on the 3rd) and day 2026-03-03 (21:12 → 06:05 on the 4th). Reading again changes nothing.

## Tests
`backend/tests/test_biometric.py` (8), `backend/tests/test_biometric_shifts.py` (15, among them the late Check-Out on the day off after a night shift: first and last punch with duplicates and midday taps, a lone arrival or departure on day and night shifts, double tap, early / day / evening / night / short shifts, a night shift followed one hour later by a day shift, a shift that starts at midnight, days without a shift and hand corrections).

- Punch code owner: when two employee records hold the same punch code (a rehired person and their former, Inactive record) `punches.ingest` assigns the punches to the Active one (decision 80).
