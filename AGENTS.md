# OBD data reader - project notes

> **READ FIRST - `file_editor`, `terminal` and `security_preview` calls:** every call must include the `security_risk` field (`"LOW"` for reads and normal project edits, `"MEDIUM"` for running tests or project scripts). This has been missed repeatedly and each miss rejects the call. Before sending any `file_editor` or `terminal` call, check that `security_risk` is present. After a rejected edit, re-send it with the field and confirm the change with grep or `cat`. Do not assume it applied.

## Target vehicle
- MINI R56 Cooper D (2007-2011), engine W16D16 (PSA DV6 1.6 HDi family, 1.6 L common-rail turbo diesel)
- Connection: BMW K+DCAN OBD cable (FTDI 0403:6001, /dev/ttyUSB0). Verified working on hardware.
- Host: Linux laptop, Python 3.12

## ECU (user-provided)
- Bosch EDC16C35 / C (BMW)
- Hardware ID: 07823934
- Software ID: 07797639 (original, as recorded)
- Current software ID: 07798774 (`1A 87` reply). The ECU has been reflashed with a remap since the original ID was recorded, so this is expected.
- Bosch hardware no.: 1037390910
- Programming date: 15/02/2010

## Tooling
- Every `file_editor` call (view, str_replace, insert, create) must include the `security_risk` field (e.g. `"LOW"`). Calls without it fail with "Failed to provide security_risk field". Check this before each call.
- Node.js 22 (NodeSource apt). Node 18 cannot load ediabasx (ESM chalk).
- ediabasx CLI installed locally: `tools/ediabasx/node_modules/.bin/ediabasx` (not global).
- ediabasx needs BMW .prg description files (e.g. D_MOTOR.prg). Not in repo; supply your own legally obtained copy. Do not download ECU bundles from third-party sites.
- Run identification only: `ediabasx run <file.prg> IDENT --interface serial --serial-port /dev/ttyUSB0`. Offline check: add `--simulation`.
- BMW description files (user's own ISTA install, external drive): `/media/christopher/OS/Car Mapping Stuff/ISTA_v4.29.15 - Sedoy Standalone/ISTA_4.29.1x/Rheingold/Ecu`
- Variant for this car: `d60psa0.prg` ("SGBD fuer DDE608 / R56-PSA - Mini", ADR codes `12 .DV. 0020`/`0021`/`0022` in `t_grtb.prg`).
- Only `IDENT` (service 0x1A) is safe to run. d60psa0 has many write jobs (`*_SCHREIBEN`, `*_PROG`, `FS_LOESCHEN`, `CBS_RESET`, `STEUERN_*`, `LERNWERTE_RUECKSETZEN`): never run them.
- `--simulation` cannot run d60psa0: INITIALISIERUNG uses `xsetpar`, which the simulator does not support.
- INITIALISIERUNG `xsetpar` blocks decoded (word size from byte[1]: 0x00=16-bit, 0x01=32-bit): concept 0x6 (DS2) at 9600; concept 0x10D at 9600 (K-line); concept 0x10F at 115200 (adapter UART); concept 0x110 at 500000 bit/s (CAN). So the DME expects CAN at 500 kbit/s, consistent with D-CAN on pins 6/14. ECU address for DME is 0x12 (ADR `12 ...`); D-CAN ECU id would be 0x612 and tester 0x6F1, not ediabasx's defaults (0x600 / 0x6F1). Verify before use.

- Car test log (ediabasx IDENT via `-i kdcan`, `/dev/ttyUSB0` FTDI 0403:6001): 3 runs, all `ERROR_ECU_INCORRECT_LEN`, with the "response" identical to the request (`82 00 F1 1A 80`), i.e. only the adapter echo, no ECU reply.
  - CAN: `--serial-protocol isotp`, tester 0x6F1, ECU 0x612.
  - CAN with `-O ecuAddress=0x12 -O testerAddress=0xF1`: no change, the job hard-codes target 0x00.
  - K-line: `--serial-protocol kwp --serial-init fast`: no reply.
  - Logs in `logs/ediabasx_ident_kdcan_*.txt`.
- CORRECTION: the cable works. Echo is normal for this cable: the adapter echoes each TX, then the ECU reply follows. The earlier "echo-only = dead cable" conclusion was wrong.
  - Earlier ediabasx runs sent to ECU address 0x00 (hard-coded in job), and ediabasx mis-read the echo as the reply.
  - Verified with the previous project's `DdeLink` (`/home/christopher/workik-apps/OBD mini R56 reader/src/r56_dde/transport.py`): TX `81 12 f1 81 05` at 115200 8N1, reply `81 f1 12` + `c1 45` (positive StartCommunication). Switch in current position works.
  - Reference: previous project `docs/protocol.md` (BMW-FAST framing, D-CAN concept 0x0110) and `probe-output.txt`.
  - DTC read after StartCommunication: `18 02 FF 00` -> NRC 0x12; fallback `19 02 0C` -> NRC 0x11. Same as previous hardware results. No DTCs readable yet.
  - ECU identification works (read-only, after StartCommunication). `1A 80` -> `5A 80 ...`: hardware ID `07823934` (matches notes), programming date `15/02/2010`, calibration string `089S5000 89S50A8U3B`. `1A 87` -> `5A 87`: software ID reads `07798774` (notes say `07797639`; the ECU's own answer should be checked against the sticker/ISTA).
  - Session control: `10 81` -> NRC 0x12, `10 92` -> NRC 0x12 (subfunction not supported). No session opened. Right session IDs unknown; check d60psa0.prg before trying others.
  - OBD basic info over D-CAN: `01 00`, `09 02` (VIN), `09 0A` to DDE 0x12 -> NRC 0x22 (conditions not correct; engine off may be the cause). Functional 0x33 requests: no reply, no echo.
  - Retested with engine running (user-confirmed): `01 00`, `01 0C` (RPM), `09 02`, `09 0A` -> still NRC 0x22. Engine state is not the blocker.
  - ISTA `d60psa0.prg` (decoded with `tools/ediabasx decompile`; path under `/media/christopher/OS/Car Mapping Stuff/ISTA_v4.29.15 - Sedoy Standalone/ISTA_4.29.1x/Rheingold/Ecu/`):
    - `FS_LESEN` (DTC read): sends `84 FF F1 18 02 FF FF` (target 0xFF, not 0x12). Our earlier `18 02 FF 00` to 0x12 differed in target and last byte. Works when sent to 0x12: `18 02 FF FF` -> `58 01 43 DF 68` (1 DTC: `43DF`, status `68`). Raw code; decode via ISTA tables (FOrtTexte/FArtTexte) or `dtc.py` in the previous project. The `0xFF` broadcast gets no reply.
    - `DIAGNOSE_AUFRECHT` (tester present): `82 FF F1 3E 01` (target 0xFF). No `10` session start in `INITIALISIERUNG`.
    - `STATUS_MOTORDREHZAHL` (RPM): `83 12 F1 2C 10` uses service 0x2C (dynamic local ID definition). Not read-only in spirit; do not use without confirming. Look for a 0x21 alternative.
  - Read-only probes to DDE 0x12 (work): `21 06` -> `61 06 05`; `21 20` -> ASCII `OX59E8U3  ` (ECU ID); `22 20 00` -> `62 20 00 01 41 ED 08`; `22 25 00/01/02` -> `62 25 ...` (calibration and data). Refused: `21 01-1F` (except 06, 08, 10), `22 30 00`, `22 10 00` (NRC 0x21).
  - Live values: ISTA table `BETRIEBSWTAB` (330 rows) in `d60psa0.prg` gives per value: `ADR` (RAM address, e.g. `0x1392`), length, `FACT_A`, `FACT_B`, unit, label. Value = raw * FACT_A + FACT_B. Those values are read via ISTA service `0x2C` (dynamic ID list in ECU RAM). Defining with 0x2C changes only the ECU's dynamic-list RAM, not ECU state. It is now allowed as a narrow exception (`2C 10 <addr16>` only, user-approved). Reads use `21 10`, the same as the scan.

## Code layout
- `obd_reader/dde_link.py`: BMW-FAST serial transport (115200 8N1), echo check, response-pending handling.
- `obd_reader/kwp2000.py`: framing + read-only allowlist. Allowed: 0x81, 0x10, 0x18, 0x1A, 0x21, 0x3E, plus 0x2C 0x10 <addr16> (dynamic define only, user-approved exception), plus the exact request `14 FF FF` to the DTC modules only (`kwp2000.CLEAR_DTC_TARGETS`: DDE 0x12, DSC 0x29, CAS 0x40, KOMBI 0x60, FRM 0x72). This is a user-approved exception for clearing DTCs, chosen per module or all at once, behind a chooser dialog and confirm step. `encode_request` enforces it.
- `obd_reader/reader.py`: `Poller` thread; per address: define via 0x2C 0x10, then read 0x21 0x10.
- `obd_reader/dtc.py`: `DTC_MODULES` lists the modules read for DTCs (23 addresses, see the tuple in dtc.py; includes DDE 0x12, JBE 0x00, ACSM 0x01, CAS 0x40, KOMBI 0x60, FRM 0x72, IHKA 0x78 and the audio, nav, PDC and trailer modules). `CLEAR_MODULES` is the subset in `kwp2000.CLEAR_DTC_TARGETS` (the only modules Clear DTCs can reach). The six new addresses are read-only; they are not clear targets. Stored DTC read (`18 02 FF FF`) and raw parse (code hex + status). Read DTCs opens `ReadDtcsDialog` (checkboxes, all ticked by default, Select all/none); the chosen addresses go to `Poller.request_dtcs(addresses)` and are read by `dtc.read_dtcs`, so partial reads save time. Runs in the Poller thread. Raw codes only, no text lookup yet. Status is decoded with the UDS bit meanings (`describe_status`, `STATUS_FLAGS`); the bit meanings are not yet checked against the DDE's ISTA tables. The DTCs tab (after Graphs) has the "Read DTCs" button, enabled while connected, and a list of raw codes with decoded status. "Log DTCs" writes `logs/dtc_log_YYYYMMDD_HHMMSS.csv` (`write_dtc_log`); "Open DTC log" reads one back (`read_dtc_log`) into the table. Both are file-only and never send to the car.
- `assets/icon.png`: user-supplied app icon (copy of `MiniIcon.png`, 200x120, unmodified). Used as the window icon and toolbar logo in `gui.py` (`ICON_PATH`).
- `assets/icon.ico`: built from `assets/MiniR56.png` by `tools/make_ico.py` (standard library only). Crops to the non-white car pixels, scales with nearest-neighbour sampling (hard edges, no blending), and writes uncompressed 16/32/48/256 px entries. Use for the Windows shortcut icon. Rerun the script after changing the source PNG.
- `obd_reader/variables.py`: `Variable` model and `variables.csv` load/save. Empty `name` = unidentified.
- `obd_reader/logger.py`: one CSV per session in `logs/`, one row per poll cycle, labelled headers.
- `obd_reader/gui.py`, `dialogs.py`: Identified / Unidentified tabs, rename and identify dialogs.
- `obd_reader/graphs.py`: Graphs tab. Select variables, then Combine all / Combine like / Separate apply the layout at once (`_apply_layout(mode)`), Ungraph removes them. Combine like groups by unit (`combine_like_groups`). A combined graph holds any number of variables and units, each unit with its own fixed Y range (`unit_ranges`): each unit's scale labels sit above and below the plot, left-aligned in columns of `AXIS_COLUMN_W` (`_draw_y_axes`); the plot spans nearly the full width; the graph title is centred above (`_draw_title`). `combine_groups` puts the selection on one graph. Selecting alone does not create graphs; time-axis zoom.
- `variables.csv`: 330 ISTA BETRIEBSWTAB entries, all read-verified on the car. `poll=yes` for the 51 that changed during the repeat scan.

## Verified facts
- All 330 table entries: 2-byte unsigned, `value = raw * scale + bias`.
- Eng_nAvrg = 0x009E, BPSCD_pOutVal = 0x0091 (actual boost pressure), PCR_pDesVal = 0x00C6 (wanted boost pressure), scale 0.125002, hPa. Confirmed from external sources.

## Protocol
- Working link: BMW-FAST framing at 115200 8N1 via the K+DCAN cable (`obd_reader/dde_link.py`). StartCommunication, identification and live reads all work on the car.
- Physical bus (K-line vs D-CAN) is not separately confirmed. The working code does not depend on it.

## Unverified / open
- Boost (VNT, not wastegate): the user reports that lower `PCR_rGvnr` duty goes with raised boost. The source of this observation is not in the repo logs, so it is UNCONFIRMED here. In every log containing 0x189E (the five 2026-12-07 sessions) it read a constant 0.8, so the repo data does not test it. Separately, BPA duty (0x008F) fell from about 67 % at idle to about 40–50 % at 2500–3000 rpm and under load, while boost rose. BPA direction is now confirmed (see Turbo open questions, with correlations). Governor duty is still to be confirmed on the car.
- DTC read returns one code (`43DF`, status `68`) that has not been decoded yet.
- OBD basic info (`09 02` VIN, `09 0A`, `01 00`) returns NRC 0x22 on DDE 0x12 even with the engine running.

## Decisions
- GUI: Tkinter (python3-tk installed on host)
- Logging: CSV with timestamp column and labelled headers, one file per session in `logs/`
- Scope: READ-ONLY. `kwp2000.encode_request` rejects any service outside the allowlist (0x81, 0x10, 0x18, 0x1A, 0x21, 0x3E), plus 0x2C 0x10 `<addr16>` (dynamic define only, user-approved exception) and `14 FF FF` to the DTC modules in `CLEAR_DTC_TARGETS` only (clear DTCs, user-approved exception). Do not add other write services (0x2E, 0x31, 0x34-0x37, 0x11, etc.).

## Layout
- `main.py` entry point; modules in `obd_reader/` (see Code layout above)
- `variables.csv`: 330 live variable definitions (name, unit, hex address, length, scale, bias, poll, verified, notes). Fill only from verified ECU responses.
- `probe.py` lives in `tools/` and runs as `.venv/bin/python -m tools.probe` from the project root.
- `tests/`: pytest, no mocks. Run with `.venv/bin/python -m pytest`

## Status
- Framing, ECU link (`DdeLink`), variable loader, CSV logger, GUI, gauges, log playback, variable search: done and tested (pytest suite passes)
- Live ECU data: polling works on the car (330 variables defined, 51 polled)
- Log playback and variable search: done, confirmed working by user. Search also has a "Polled only" filter, Escape to clear, and Enter/Down to move focus into the table.
- Cable: /dev/ttyUSB0, verified with ECU
- Graphs: select, then Combine all / Combine like / Separate (apply at once) or Ungraph (up to 2 units per graph, dual Y axes with fixed ranges per unit), time-axis zoom via +/- buttons and mouse wheel (5 s to All, decimal-minute labels from 1 min). Mouse-wheel zoom confirmed by user. Saved mixed-unit groups split on load.
- GUI (Tkinter), scope (read-only) and connection (BMW-FAST over K+DCAN, /dev/ttyUSB0) are settled.

## Live RPM (verified on hardware, engine idling)
- Define: `2C 10 00 9E` to 0x12 (dynamic list 0x10 = Eng_nAvrg, RAM 0x009E, 2 bytes, from BETRIEBSWTAB `ADR`). Reply `6C 10 ...`.
- Read: `21 10` to 0x12 returns `61 10 <hi> <lo>`; rpm = raw × 0.125002 (FACT_A). Idle read ~821 rpm.
- Engine-off read returns 0 (expected). ADR_ALT 0x002D gave no value.
- Define is a RAM-only change (user-approved 0x2C exception to the read-only rule).

## Versions
- v0.1: snapshot in `versions/v0.1/` (source, tests, variables.csv; excludes .venv, logs). Git is not installed.
- v0.2: snapshot in `versions/v0.2/` (same contents as v0.1 plus Gauges tab, gauge ranges in variables.csv, `run.sh`, `pytest.ini`; Add address removed). Excludes .venv, logs, versions, caches.

## Gauges
- Gauges tab shows one animated gauge per polled variable; rebuilt by `_refresh_gauges` from `_apply_watch`, rename and identify.
- Scale range comes from `gauge_min`/`gauge_max` in `variables.csv` (default 0-100 when empty). Ranges are estimates; rail pressure assumes unit hPa (1600 bar = 1,600,000 hPa).
- Graphs: when `gauge_min`/`gauge_max` are both empty the Y axis is auto-fitted to the recorded data (5% headroom, stable across the whole series, not per-window). With a range set the axis is fixed and out-of-range values clamp to the edge.
- `pytest.ini` limits test collection to `tests/` (the `versions/` snapshot would otherwise be collected).

## Tool usage
- Every `file_editor` call (`str_replace`, `insert`, `create`, `view`, `undo_edit`) MUST include the `security_risk` field, e.g. `"security_risk": "LOW"` for a normal project-file edit. Omitting it makes the call fail. Check this before sending each edit.
- When an edit fails, check the error and re-send it with the field. Do not assume the edit was applied: after a failed edit, grep for the names it should have added.

## Testing by OS
- `tests/test_launcher.py` is Linux-only (`.desktop` entry, POSIX file mode 0o755, `/` paths). It fails on Windows. Do not run it on Windows, and do not treat its failures there as regressions.
- On Windows, run: `.venv\Scripts\python.exe -m pytest --ignore tests/test_launcher.py`.
- On Linux, run the full suite: `.venv/bin/python -m pytest`.
- All other tests are cross-platform. The Windows shortcut path in `launcher.py` has no test.

## Running
- `./InstallLinux.sh` (Linux) and `InstallWindows.bat` (Windows) create `.venv` if missing, install requirements, and start the GUI (`main.py`).
- Cross-platform: the cable port is found by `dde_link.find_cable_port()` (FTDI VID 0x0403, else a `ttyUSB` device). Keep Linux working when changing platform code. Do not hardcode `/dev/...` paths.
- Launchers are generated per machine by `obd_reader/launcher.py`, which `InstallLinux.sh` and `InstallWindows.bat` call before starting the app. Nothing hard-coded is shipped. Do not commit generated launcher files (`MINI R56 OBD Reader.desktop`, `.lnk`); they are in `.gitignore`.
  - Offer order (first is the project-folder shortcut, on both platforms).
  - Linux: `mini-r56-obd-reader.desktop` in the project root, then `~/.local/share/applications` (menu), then the Desktop folder (`xdg-user-dir DESKTOP`, fallback `~/Desktop`). All are made executable and marked trusted with `gio`.
  - Windows: `MINI R56 OBD Reader.lnk` in the project root, then the Desktop and the Start Menu (`Programs`) folders, via PowerShell `WScript.Shell`, using `assets/icon.ico`. Folders come from `windows_special_folder()`.
  - Root-folder launcher files are ignored by git (`.gitignore`).
  - Before creating each link, a Yes/No Tkinter dialog asks permission (`offer_link`/`confirm`). An existing link is not asked about again when it is current on Linux (content compare) or present on Windows (existence only; a moved project does not refresh the shortcut). A launcher failure never stops the app from starting.
  - Tested on Linux only (menu + Desktop + dialog). The Windows shortcut path is untested.
- `variables.csv` poll flags and gauge ranges are written by the app when the user saves changes, so diffs in those columns after using the GUI are normal.

## Log playback
- `obd_reader/playback.py`: pure module. `load_recording(path)` reads a session CSV from `logs/` (needs "Elapsed [s]" as column 2; every value column header must contain its `0x....` address). `Playback` holds position, speed, play state; `advance(wall_seconds)` moves time; `text`/`numeric` return the row at the current position.
- GUI: "Open log..." loads a CSV (refused with a message while connected), Play/Pause, "Close log", and a speed slider (x0.25 to x4, default x1). While a log is open, gauges and the variables table show playback values. Connecting is blocked until the log is closed.
- Tests: `tests/test_playback.py` (real temp CSV files, no mocks).

## Tooling rules
- Every `file_editor` call (view, str_replace, insert, create, undo_edit) must include the `security_risk` field (e.g. LOW for view, MEDIUM for edits). Calls without it fail validation with "Failed to provide security_risk field", and the edit is not applied. Check that an edit landed (grep or git diff) before reporting it done.

## Handover: current status (Dec 2026)

Read this first. It describes where work stopped and what is next.

### Repo state
- Branch `main`, local commits ahead of `origin/main` (not pushed):
  - `d66caeb` Turbo tab (session-only poll override, log analysis).
  - `26c32aa` save fix in `variables.py`: `save_variables` keeps each unchanged field's original text and rewrites only changed fields. Rows are LF-terminated.
- `variables.csv` in `26c32aa` has two intentional changes: `0x008f` BPACD_rOut label is "Boost Pressure Actuator output duty cycle", and `0x007b` AirCtl_rEGR poll is `yes`. Its label is still "EGR ratio".
- Tests: 147 passed (`python3 -m pytest -q`).
- `logs/` does not exist yet in the repo. The app creates it.

### Things that went wrong and were fixed (keep in mind)
- Old `save_variables` reformatted every row (`0` became `0.000000`, `1600000` became `1.6e+06`, CRLF line endings). That caused the 496-line diff. Fixed in `26c32aa`.
- A GUI rename test briefly left a test label ("EGR rR") on `0x007b`. It was restored to "EGR ratio". Do not reuse test labels in `variables.csv`.
- Turbo-set polling is session-only (`_saved_variables` restores the pre-turbo poll flags when saving). Only the user's intentional poll changes persist.

### Car test status
- The user is about to run the turbo tests on the car (plan: Enable/Disable turbo set, live graphs at idle, duty direction hold at about 2000 and 3000 rpm, logged steady holds at 1500/2000/2500/3000 rpm, then Analyse log, optional short cruise).
- Results not yet received. When they come back, check the logged CSVs in `logs/` against the analysis output, and confirm the duty direction and the idle boost reading.
- Open questions for the turbo tests:
  - Direction of governor duty (`0x189E`). The user reports lower governor duty goes with raised boost; not in the repo logs (0x189E was constant 0.8). Confirm on the car and find the source log.
  - Direction of BPA duty (`0x008F`): CONFIRMED. The user saw it drop as boost rises on the car. Logs agree (Pearson r of BPA duty vs boost, all samples, computed from `logs/`):
    - `obd_session_20261202_173555`: 1025–2466 hPa, duty 24.6–75.5 %, r = −0.82
    - `obd_session_20261207_094511`: 1022–1357 hPa, duty 48.2–76.2 %, r = −0.72
    - `LongLog.csv`: 1019–2469 hPa, duty 28.8–76.5 %, r = −0.72
    - `obd_session_20261207_113411`: 1022–2453 hPa, duty 29.9–75.4 %, r = −0.58
    - Near ambient (1000–1060 hPa, little boost change), duty stays at 66–68 % and r is weak or positive.
    - Whole-log r includes transients. Use the steady holds for the curve.
  - Whether the steady-state filter (speed within 2 km/h and rpm within 100 over 10 s) keeps enough samples.

### Safety rules (unchanged)
- Read-only. Only the allowlisted KWP2000 services in `kwp2000.py` may be sent. Do not add write services.
- Do not run any `*_SCHREIBEN`, `*_PROG`, `FS_LOESCHEN`, `CBS_RESET`, `STEUERN_*` or `LERNWERTE_RUECKSETZEN` job from ediabasx.
- Do not change the car's state from the app during tests, other than the already-approved narrow exceptions (dynamic define `2C 10 <addr16>` and DTC clear `14 FF FF` to the modules in `CLEAR_DTC_TARGETS`).

### Next steps
1. Get the user's car test results (CSV file names, what they saw in Tests 2 and 3, idle boost reading).
2. Verify the Analyse log output against those numbers. Fix any analysis issue as a bug with a test.
3. Ask before pushing `main` to `origin` or committing anything else.
4. Decode DTC `43DF` (status `68`) using the ISTA tables, or the `dtc.py` in the previous project. Not started.
5. Resolve the OBD basic info NRC 0x22 issue (`09 02`, `09 0A`, `01 00` to DDE 0x12). Not started.

