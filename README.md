# MINI R56 OBD live data reader

A mostly read-only Tkinter app that reads live engine variables from the DDE (Bosch EDC16C35) of a 2007–2010 MINI R56 Cooper D through a BMW K+DCAN cable. It shows values as gauges and graphs, logs them to human-readable CSV files, replays saved logs, analyses turbo behaviour from logs, reads and logs stored DTCs, and reads ECU identification. Its only ECU writes are two named exceptions (see Safety model): a dynamic-list define and a user-confirmed DTC clear.

## Requirements

- Python 3.12 or newer, with Tkinter
- BMW K+DCAN cable (FTDI 0403:6001; `/dev/ttyUSB0` on Linux, `COMx` on Windows)
- Python packages from `requirements.txt` (`pyserial>=3.5`, `pytest>=8.0`, `Pillow>=10`), installed into `.venv` by the installer

### Windows

- Install Python 3.12+ from python.org and tick the tcl/tk option (on by default).
- The FTDI driver usually installs automatically. The cable appears under **Ports (COM & LPT)** in Device Manager.

### Linux

```bash
sudo apt update
sudo apt install python3 python3-venv python3-tk
sudo usermod -aG dialout $USER   # log out and back in afterwards
```

## Starting the app

Linux:

```bash
./InstallLinux.sh
```

Windows:

```bat
InstallWindows.bat
```

Each installer:

1. Creates `.venv` if it is missing.
2. Runs `pip install -r requirements.txt`.
3. Checks that `tkinter` imports.
4. Runs `obd_reader.launcher`, which offers shortcuts.
5. Starts `main.py`.

### Shortcuts

On first run the launcher asks Yes/No before creating each shortcut. An existing shortcut is not asked about again.

| Platform | Locations (in offer order) |
|---|---|
| Linux | `mini-r56-obd-reader.desktop` in the project root, `~/.local/share/applications`, Desktop (`xdg-user-dir DESKTOP`, fallback `~/Desktop`) |
| Windows | `MINI R56 OBD Reader.lnk` in the project root, Desktop, Start Menu (`Programs`), using `assets/icon.ico` |

Generated launcher files are git-ignored. A launcher failure prints a message and the app still starts.

### Serial port problems

- **Linux: port cannot be opened.** Check that your user is in `dialout` (see Requirements).
- **Windows: port cannot be opened.** Check that no other program, including an earlier session of this app, has the COM port open.
- **Port missing.** Use **Refresh**. Auto-detection looks for an FTDI device (VID `0x0403`), then a `ttyUSB` device.

## Connecting

1. Plug in the cable and choose the port in **Port:**. Use **Refresh** if it is missing.
2. Click **Connect**. The poller sends StartCommunication (`0x81`) and reports `connected to DDE`. It then polls every variable marked `poll = yes`.
3. Click **Disconnect** to stop.

Connecting is blocked while a log is open in playback. Playback cannot be opened while connected. The Turbo set cannot be changed while a log is being recorded.

```mermaid
sequenceDiagram
    participant GUI
    participant Poller as Poller thread
    participant DDE as DDE 0x12
    GUI->>Poller: Connect (port)
    Poller->>DDE: 81 (StartCommunication)
    DDE-->>Poller: positive reply
    loop each watched address
        Poller->>DDE: 2C 10 <addr16> (define)
        DDE-->>Poller: 6C 10 ...
        Poller->>DDE: 21 10 (read)
        DDE-->>Poller: 61 10 <hi> <lo>
    end
    Poller-->>GUI: value events, cycle time
```

Raw bytes decode as `value = raw × scale + bias`, with a big-endian unsigned integer. Unidentified variables show the raw integer.

## Tabs

The tabs are, in order: **Variables**, **Gauges**, **Graphs**, **Turbo**, **DTCs**, **Info**, **Notes**, **About**. **Dark mode** is a toolbar checkbox.

### Variables

Every known variable, with its name, unit, address, poll setting and gauge range.

- Double-click a row to toggle polling, or use **Toggle poll**.
- Double-click a Min/Max cell, or use **Edit range...**, to set the gauge and graph range.
- **Rename selected...** sets a display name. Blank restores the ISTA name.
- **Identify selected...** sets the name, unit, scale, bias, decimal places and notes. The name is required and must not contain spaces.
- **Search** filters the list. **Polled only** hides variables that are not polled. **Clear** or Escape resets the search.

Poll flags and gauge ranges are written to `variables.csv` when you save changes, so diffs in those columns after GUI use are normal.

### Gauges

One animated gauge per polled variable. The scale comes from `gauge_min` and `gauge_max` in `variables.csv`. When no range is set, the default is 0–100. Some ranges are estimates.

### Graphs

Select variables in the list, then press a layout button. Each applies immediately. A variable already on a graph moves to the new one.

- **Combine all**: all selected variables on one graph.
- **Combine like**: one graph per unit; variables with the same unit share a graph.
- **Separate**: one graph per selected variable.
- **Ungraph**: removes the selected variables from their graphs.

A graph can hold any number of variables and units. Each unit has its own fixed Y range, drawn above (high) and below (low) the plot, left-aligned, one column per unit. The graph number is centred above the plot. Without a set range, the Y axis fits the recorded data (5% headroom), so the trace is never flat.

**Time axis** sets how much history each graph shows. Zoom with the **Time axis** dropdown, the **Zoom in (+)** and **Zoom out (−)** buttons, or the mouse wheel over a graph.

| Span | Step |
|---|---|
| 5 s to 60 s | 5 s |
| 90 s to 15 min | 30 s |
| All | — |

Spans under a minute show seconds (`55 s`). Spans of a minute or more show decimal minutes (`1 min`, `1.5 min`). Zoom stops at 5 s and at All. The chosen window is remembered between sessions.

### Turbo

Turbo analysis for the boost system. The set is off by default.

- **Enable turbo set** polls nine turbo variables for this session only. **Disable turbo set** restores the previous poll settings. Range changes are still saved.
- The four live graphs are Boost target and actual, Governor duty and BPA duty, plus Gap (target − actual). Zoom works as on the Graphs tab.
- **Explanation** opens a guide on the tables and how to drive to fill them.
- **Expand tables** / **Show graphs** swaps the graphs for the analysis tables.

| Address | Role |
|---|---|
| `0x00C6` | Boost target (PCR_pDesVal) |
| `0x0091` | Boost actual (BPSCD_pOutVal) |
| `0x189E` | Governor duty |
| `0x008F` | BPA duty (BPACD_rOut) |
| `0x009E` | Engine speed (Eng_nAvrg) |
| `0x0004` | Torque |
| `0x000D` | Vehicle speed |
| `0x0086` | Accelerator pedal |
| `0x008B` | Atmospheric pressure |

**Analysis.** Gap is target minus actual, in hPa. A positive gap means the turbo is under target. A sample is steady when speed varies by no more than 2 km/h and RPM by no more than 100 rpm over a 10-second window centred on it. Steady samples are binned by RPM (250 rpm) and torque (5%). A bin needs at least 10 steady samples to get a status.

| Status | Mean gap |
|---|---|
| Good | ≤ 50 hPa |
| Borderline | ≤ 150 hPa |
| Investigate | > 150 hPa |
| Few samples | fewer than 10 samples |

These limits are proposed, not a verified specification. Transient samples (not steady) are shown in a separate table without a status.

### DTCs

- **Read DTCs** opens a chooser with all 23 modules ticked by default. The read runs in the poller thread.
- **Clear DTCs** opens a chooser: all modules, or one of DDE, DSC, CAS, KOMBI or FRM. It needs a confirmation. The list is read again afterwards. Clear is enabled only while connected.
- **Describe selected...** stores a text description for a code in `dtc_notes.csv`. A blank description clears it.
- **Look up codes (bmwfault.codes)** copies the selected code to the clipboard and opens `https://bmwfault.codes/` in your browser.
- **Log DTCs** writes `logs/dtc_log_YYYYMMDD_HHMMSS.csv` with one row per code. A module with no codes, or a failed read, still gets a row.
- **Open DTC log** loads a saved DTC log, read-only. **Close DTC log** returns to live data. Opening a log does not contact the car.

Each code is shown raw, with its decoded status. Status decoding is symptom, test-conditions, presence and warning lamp. The meanings of bits 5–7 are not yet checked against ISTA.

### Info

**Read ECU info** sends the identification options `0x80`, `0x87`, `0x89`, `0x8B`, `0x8E`, `0x96`, `0x97`, `0x9D` and `0x9F` (service `0x1A`), plus local ID `0x20` (service `0x21`). Each item shows decoded text and the raw reply. Refused options show `not supported (NRC 0x..)`. **Copy selected** copies the highlighted rows.

Only `0x80` and `0x87` replies are verified on the car. The decoders for other options are not verified.

### Notes

Notes for the open playback log. In playback, **Add note** appends a row to the end of the CSV. The **Session notes** dialog appears after you stop logging, with **Skip** and **Save notes**.

## Logging

Click **Start logging** while connected. Each session writes one CSV to `logs/`, named `obd_session_YYYYMMDD_HHMMSS.csv`, with one row per poll cycle.

- Columns are `Time` (ISO timestamp with milliseconds) and `Elapsed [s]` (seconds, one decimal).
- Identified variables have headers like `Name [unit] (0xADDR)`. Unidentified ones have `Unidentified 0xADDR (raw)`.
- A cell is empty if the variable has no value in that cycle.
- **Max file (MB)** sets the rotation size (default 10 MB). After a row pushes the file past the limit, logging continues in `_part2`, `_part3` and so on.
- Click **Stop logging** to finish the session.

The header and row format are what playback and turbo analysis read. Do not change them by hand.

## Playback

**Open log...** loads a session CSV from `logs/`. While a log is open, gauges, the variables table and graphs show values at the playback position.

- **Play** / **Pause** control playback. **Speed** sets the rate from x0.25 to x4.
- **Threshold crossings of** [variable] **at** [value] finds where the variable crosses the value. **< Previous** and **Next >** jump between crossings.
- **Set A**, **Set B**, **Clear A-B** and **Loop** repeat a section of the log.
- **Close log** returns to live mode.

## Files

| Path | Purpose |
|---|---|
| `main.py` | Entry point (`ReaderApp().mainloop()`) |
| `InstallLinux.sh` | Linux: sets up `.venv`, runs the launcher, starts the app |
| `InstallWindows.bat` | Windows: same steps as the Linux installer |
| `requirements.txt` | Python dependencies |
| `pytest.ini` | Limits test collection to `tests/` |
| `variables.csv` | Variable definitions: name, label, unit, address, length, scale, bias, decimals, gauge range, poll flag, verified flag, notes |
| `dtc_notes.csv` | DTC descriptions added with **Describe selected...** |
| `about.txt` | About text shown in the About tab |
| `settings.json` | Saved window geometry, graph groups, time window, dark mode, port and log size (not in version control) |
| `logs/` | Session, DTC and probe output files (not in version control) |
| `assets/icon.png` | Window icon and toolbar logo |
| `assets/icon.ico` | Windows shortcut icon, built by `tools/make_ico.py` |
| `obd_reader/dde_link.py` | Serial transport (115200 8N1), echo check, reply matching |
| `obd_reader/kwp2000.py` | Frame encoding/decoding and the read-only allowlist |
| `obd_reader/reader.py` | Poller thread: polling, DTC read/clear, ECU info |
| `obd_reader/variables.py` | `Variable` model; load and save `variables.csv` |
| `obd_reader/logger.py` | CSV session logger with rotation |
| `obd_reader/playback.py` | Load saved logs; playback position, speed, crossings |
| `obd_reader/dtc.py` | DTC modules, parsing, status decode, DTC logs |
| `obd_reader/ecu_info.py` | ECU identification read and decode |
| `obd_reader/turbo.py` | Turbo analysis: gap, steady filter, binning |
| `obd_reader/turbo_tab.py`, `turbo_guide.py` | Turbo tab and its explanation dialog |
| `obd_reader/session_notes.py` | Notes stored at the end of session CSVs |
| `obd_reader/settings.py` | Load and save `settings.json` |
| `obd_reader/gui.py`, `dialogs.py`, `graphs.py`, `gauges.py`, `theme.py`, `series.py` | GUI, dialogs, graphs, gauges, theme and data series |
| `obd_reader/launcher.py` | Creates shortcuts on each start |
| `tools/probe.py` | Read-only K-line probe |
| `tools/module_scan.py` | Read-only scan of candidate ECU addresses |
| `tools/make_ico.py` | Builds `assets/icon.ico` from the source PNG |
| `tools/ediabasx/` | Node.js helper for identification runs (developer use) |
| `tests/` | pytest suite (no mocks) |

## Safety model

The app allows only the requests in `kwp2000.is_allowed`. `encode_request` raises `ReadOnlyViolation` for anything else.

| Request | Purpose | Allowed to |
|---|---|---|
| `81` | StartCommunication | any target |
| `10 81` | Default session | any target |
| `3E` or `3E 00` / `3E 80` | Tester present | any target |
| `18` | ReadDTCByStatus | any target |
| `1A xx` | ReadECUIdentification | any target |
| `21 xx` | ReadDataByLocalID | any target |
| `2C 10 <addr16>` | Define one address in the dynamic read list (RAM only) | any target |
| `14 FF FF` | Clear DTCs (user-confirmed) | `0x12`, `0x29`, `0x40`, `0x60`, `0x72` only |

The rule is in `kwp2000.py`: write services are not on the list. Do not add `0x2E`, `0x31`, `0x34`–`0x37` or `0x11`.

```mermaid
flowchart TD
    A[Request bytes] --> B{On the allowlist?}
    B -- no --> X[ReadOnlyViolation]
    B -- yes --> C{Is it 14 FF FF?}
    C -- no --> D[Encode and send]
    C -- yes --> E{Target in CLEAR_DTC_TARGETS?}
    E -- no --> X
    E -- yes --> D
```

## Tests

Linux:

```bash
.venv/bin/python -m pytest
```

Windows (`test_launcher.py` is Linux-only; it checks `.desktop` files, POSIX modes and `/` paths):

```bat
.venv\Scripts\python.exe -m pytest --ignore tests/test_launcher.py
```

## Tools

Both tools are read-only and write their output to `logs/`. Use `--port` if auto-detection does not find the cable.

```bash
.venv/bin/python -m tools.probe [--port PORT] [--target 0x12] [--init fast|5baud] [--no-echo]
.venv/bin/python -m tools.module_scan [--port PORT] [--addresses 0x60,0x29,0x72,0x40,0x44]
```

`tools/probe.py` runs a fast or 5-baud init, then StartDiagnosticSession, ReadECUIdentification (`0x87`, `0x90`, `0x91`, `0x92`, `0x9A`) and ReadDTCByStatus. `tools/module_scan.py` runs StartCommunication, then identification and a DTC read for each address that answers.

## Error cases

| Condition | What you see | Handling |
|---|---|---|
| No cable or port found | Auto-detect returns nothing; the tools exit with `No FTDI cable found. Pass --port explicitly.` | Choose the port manually or use **Refresh**. |
| Port cannot be opened | Connection fails with a fatal event | Check `dialout` (Linux) or that no other program has the port (Windows). |
| Echo mismatch | `cable echo mismatch: sent …, got …` | Input buffers are cleared and the request fails. |
| Timeout | `timeout: expected N bytes, got M` | Same as echo mismatch. |
| Bad frame | `bad reply from 0x12: …` (checksum, length mismatch) | Input buffers are cleared and the request fails. |
| Reply from wrong ECU | `reply from 0x…, expected 0x…` | Frame is rejected. |
| Stale replies | `no reply to … from 0x…` after 5 mismatched frames | Request fails. |
| Negative response | `negative response to service 0x…: NRC 0x…` | Per-variable refusals show in the log; the poller continues. |
| Response pending (NRC `0x78`) | Waits and retries | After 20 responses: `ECU kept answering with response-pending`. |
| Refused by allowlist | `ReadOnlyViolation` | The request is never sent. |
| Clear DTC reply wrong | `unexpected clear reply …` | Reported in the status line, and the module is listed as failed. |
| Playback file invalid | `Not an OBD session log (missing Elapsed column).` | Log is not opened. |
| Playback address missing | `Column has no DDE address: …` | Log is not opened. |
| Playback row bad | `Row N has X fields, expected Y.` | Log is not opened. |
| Empty playback log | `Log contains no data rows.` | Log is not opened. |
| Not a DTC log | `not a DTC log` | File is not loaded. |
| Turbo analysis missing data | `incorrect logging info. Boost rows (PCR_pDesVal, BPSCD_pOutVal) are missing.` | Enable the turbo set and record again. |
| Tkinter missing | Installer exits with a reinstall or `apt install python3-tk` message | Install Tkinter, then run the installer again. |
| Shortcut creation fails | Error printed | The app still starts. |

## Notes for developers

Read `AGENTS.md` before changing anything that sends data to the ECU. It holds the protocol details, the verified ECU values and the rules on allowed services.

`tools/ediabasx` is for identification runs only. Do not run its write jobs, and do not use it with `--simulation` on `d60psa0.prg`. The `.prg` description files are not in this repository.

Keep the Linux path working when you change platform code. Do not hard-code `/dev/...` paths. Use `dde_link.find_cable_port()` instead.
