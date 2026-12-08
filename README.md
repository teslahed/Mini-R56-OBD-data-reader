# MINI R56 DDE live reader

A mostly read-only Tkinter app (its only write is the user-confirmed clear of stored DTCs in the DTC modules) that reads live engine variables from the DDE (EDC16C35) of a 2007–2011 MINI R56 Cooper D through a BMW K+DCAN cable. It shows the values as gauges and graphs and logs them to human-readable CSV files.

The app never writes to the ECU. It only sends read and identification services, plus one dynamic-list define (service 0x2C 0x10) that changes the ECU's RAM read list and nothing else. The one other exception is clearing stored DTCs: the exact request `14 FF FF` (service 0x14, ClearDiagnosticInformation), sent only to the DTC modules in `kwp2000.CLEAR_DTC_TARGETS` and only after the user confirms.

## Requirements

- Python 3.12 or newer, with Tkinter
- BMW K+DCAN cable (FTDI, appears as `/dev/ttyUSB0` on Linux or `COMx` on Windows)

### Windows

- Install Python 3.12+ from python.org and tick the tcl/tk option (it is on by default).
- Windows usually installs the FTDI driver automatically. The cable shows up under **Ports (COM & LPT)** in Device Manager.

### Linux

- Tkinter: `sudo apt install python3-tk` (Debian/Ubuntu)

## Starting the app

Linux:

```bash
./InstallLinux.sh
```

Windows:

```bat
InstallWindows.bat
```

The first run creates `.venv` and installs `requirements.txt`. After that it just starts the GUI.

If the serial port cannot be opened on Linux, check that your user has access to it. On Debian/Ubuntu, adding your user to the `dialout` group is the usual fix (log out and back in afterwards). On Windows, check that no other program (such as a previous session of this app) has the COM port open.

## Connecting

1. Plug in the cable and choose the port in **Port:**. Use **Refresh** if it is missing.
2. Click **Connect**. The app starts the diagnostic session and polls the variables marked `poll = yes`.
3. Click **Disconnect** to stop.

Connecting is blocked while a log is open in playback, and playback cannot be opened while connected.

## Tabs

### Variables

Every known variable, with its name, unit, address and poll setting.

- Double-click a row, or use **Toggle poll**, to change whether it is read and logged.
- On the Graphs tab, the **All** and **None** check boxes beside the Variables list select or clear every variable in the list.
- **Rename selected...** and **Identify selected...** let you name variables you have worked out. Unidentified variables have an empty name.
- **Search** filters the list. **Polled only** hides variables that are not polled. **Clear** or Escape resets the search.

### Gauges

One animated gauge per polled variable. The scale comes from `gauge_min` and `gauge_max` in `variables.csv`. The default is 0–100 when no range is set, and some ranges are estimates. Graphs use the same range on their Y axis when one is set, so it stays fixed during playback; values outside the range are drawn at the edge. When no range is set, the graph axis is fitted to the recorded data instead, so the trace is never squashed into a flat line.

### Graphs

Select variables in the list on the left, then press one of the layout buttons. Each applies at once, and a variable already on a graph is moved to the new one:

- **Combine all** puts all selected variables on one graph.
- **Combine like** puts variables with the same unit on one graph, and each different unit on its own graph.
- **Separate** gives each selected variable its own graph.
- **Ungraph** removes the selected variables from their graphs.
- **Combine rule:** a graph holds any number of variables, of any units. Each unit is drawn against its own fixed Y range: each unit's Y scale is written above (high value) and below (low value) the plot, left-aligned, one column per unit (labels take the trace colour when there is more than one unit). The graph number is centred above the plot.

**Time axis** sets how much history each graph shows. Zoom with:

- the **Time axis** dropdown,
- the **Zoom in (+)** and **Zoom out (−)** buttons beside it,
- the mouse wheel over any graph.

The start and end times of the visible window are shown once, in the time bar, since all graphs share the same time axis.

The windows are:

| Span | Step |
|---|---|
| 5 s to 60 s | 5 s |
| 90 s to 15 min | 30 s |
| All | — |

Spans under a minute show seconds (for example `55 s`). Spans of a minute or more show decimal minutes (for example `1 min`, `1.5 min`). Zoom stops at 5 s at the short end and at All at the long end. The chosen window is remembered between sessions.

## Logging

Click **Start logging** while connected. Each session writes one CSV file to `logs/`, named `obd_session_YYYYMMDD_HHMMSS.csv`, with one row per poll cycle.

- The first two columns are `Time` and `Elapsed [s]`.
- Identified variables have headers like `Name [unit] (0xADDR)`. Unidentified ones have headers like `Unidentified 0xADDR (raw)`.
- When a file reaches the **Max file (MB)** limit (default 10 MB), logging continues in a new file with `_part2`, `_part3` and so on.
- Click **Stop logging** to end the session.

### DTC logs

On the **DTCs** tab, **Clear DTCs** opens a chooser: all modules, or one module (DDE, DSC, CAS, KOMBI or FRM). After a confirm step it erases the stored fault codes and freeze-frame data of the chosen modules. This is permanent. The list is read again afterwards. It is only enabled while connected.

On the **DTCs** tab, **Log DTCs** saves the codes currently listed (after **Read DTCs**) to `logs/dtc_log_YYYYMMDD_HHMMSS.csv`, one row per code. Modules with no codes or a failed read still get a row. **Open DTC log** loads one of these files into the table. It only reads files and does not contact the car.

## Playback

**Open log...** loads a session CSV from `logs/`. While a log is open:

- **Play** and **Pause** control it, and **Speed** sets the rate from x0.25 to x4.
- Gauges, the variables table and graphs show the values at the playback position.
- **Threshold crossings** finds where a chosen variable crosses a value. **< Previous** and **Next >** jump between crossings.
- **Set A**, **Set B**, **Clear A-B** and **Loop** repeat a section of the log.
- **Close log** returns to live mode.

## Files

| Path | Purpose |
|---|---|
| `main.py` | Entry point |
| `InstallLinux.sh` | Linux: sets up `.venv` and starts the app |
| `InstallWindows.bat` | Windows: sets up `.venv` and starts the app |
| `variables.csv` | Variable definitions: name, unit, address, scale, bias, poll flag, gauge range, notes |
| `settings.json` | Saved window layout, graph groups and time axis (not in version control) |
| `logs/` | Session CSV files (not in version control) |
| `tools/` | Developer tools, including the probe |

## Tests

Linux: `.venv/bin/python -m pytest`

Windows: `.venv\Scripts\python.exe -m pytest`

## Notes for developers

Protocol details, verified ECU values and the rules on which services may be sent are in `AGENTS.md`. Read it before changing anything that sends data to the ECU.
