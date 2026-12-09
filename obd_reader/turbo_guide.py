"""Turbo explanation popup: what the Turbo tables measure, how to drive to fill them,
and ISTA-derived diagnostic knowledge for the EDC16C35 turbo system."""

import tkinter as tk
from tkinter import ttk

from .dialogs import _grab_once_mapped
from .turbo import (
    ACTUATOR_LAG_GOOD_S,
    ACTUATOR_LAG_INVESTIGATE_S,
    AIR_MASS_DEV_GOOD,
    AIR_MASS_DEV_INVESTIGATE,
    GAP_GOOD_HPA,
    GAP_INVESTIGATE_HPA,
    INTERCOOLER_DROP_GOOD_C,
    INTERCOOLER_DROP_LOW_C,
    MIN_STEADY_SAMPLES,
    RPM_BIN,
    STEADY_RPM,
    STEADY_SPEED_KMH,
    STEADY_WINDOW_S,
    TORQUE_BIN,
)

STEP_INDENT_PX = 28

GUIDE_SECTIONS: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    ("Turbo system overview (EDC16C35 / PSA DV6)", (
        ("p", "This engine uses a Garrett GT1544V or similar turbocharger with variable turbine geometry (VNT) "
              "and no wastegate. The VNT vanes are moved by a vacuum actuator connected to a control rod. "
              "The DDE control unit drives a pressure converter (boost pressure actuator, BPA) with a 5–95% "
              "PWM square-wave signal to regulate the vacuum applied to the actuator."),
        ("p", "At 650 mbar vacuum the control rod is fully retracted (maximum boost). At 0 mbar vacuum it is "
              "fully extended (minimum boost). Maximum control rod stroke is 10 mm."),
        ("p", "A blow-off (diverter) valve on the charge air hose opens during gear shifts to prevent compressor "
              "surge. It is vacuum-operated via an electric changeover valve."),
        ("p", "Fault code 65 'turbocharger control' is stored on impermissible control deviation or "
              "short/open circuit in the pressure converter. Consequences: boost control deactivated, "
              "EGR deactivated, injection volume limited to 25 mg/stroke (negative deviation)."),
        ("p", "Boost control is also deactivated by fault 06 (EGR positive control deviation) and "
              "fault 36 (boost pressure sensor)."),
    )),
    ("What the tables measure", (
        ("p", f"Boost gap table: samples are grouped by RPM ({RPM_BIN:.0f} rpm bins) and by torque "
              f"({TORQUE_BIN:.0f}% bins). Each bin shows the mean gap, which is target boost minus actual boost "
              f"in hPa. A bin needs at least {MIN_STEADY_SAMPLES} steady samples to get a status."),
        ("p", f"Steady test: a sample counts as steady only if speed varies by no more than "
              f"{STEADY_SPEED_KMH:.0f} km/h and RPM by no more than {STEADY_RPM:.0f} rpm over a "
              f"{STEADY_WINDOW_S:.0f}-second window centred on it."),
        ("p", "Transient table: the same bins, but for samples that fail the steady test. It shows the gap "
              "during acceleration and gear changes, with no status."),
        ("p", f"Status limits (proposed, not a verified spec, use as a rough guide): Good ≤ {GAP_GOOD_HPA:.0f} hPa, "
              f"Borderline ≤ {GAP_INVESTIGATE_HPA:.0f} hPa, Investigate above {GAP_INVESTIGATE_HPA:.0f} hPa."),
        ("p", "Sign: a positive gap means the turbo is under target (underboost). A negative gap means it is "
              "over target (overboost)."),
    )),
    ("Intercooler efficiency", (
        ("p", "The intercooler table shows the temperature drop from intake air (pre-turbo, IATSCD_tAir_Carb) "
              "to charge air (post-intercooler, IATSCD_tAirCats), binned by RPM."),
        ("p", f"A healthy intercooler should drop charge air temperature by at least {INTERCOOLER_DROP_GOOD_C:.0f}°C "
              f"under steady load. Below {INTERCOOLER_DROP_LOW_C:.0f}°C suggests a blocked, damaged or bypassed "
              "intercooler, or a stuck-open charge air cooling bypass."),
        ("p", "High charge air temperatures reduce air density, which increases smoke and can trigger "
              "the smoke limitation (FlMng_qLimSmk), reducing injected fuel quantity and power."),
        ("p", "The charge air temperature sensor is on the charge air pipe between the intercooler and EGR valve. "
              "If it fails (fault codes 4390/4391), injection volume is limited, EGR is deactivated, "
              "and turbo pressure control is deactivated."),
    )),
    ("Air-mass system", (
        ("p", "The air-mass deviation (AirCtl_mGvnrDvt) shows how far the measured air mass differs from "
              "the calculated target, in mg/Hub. Large deviations indicate air system faults."),
        ("p", f"Status limits: Good ≤ {AIR_MASS_DEV_GOOD:.0f} mg/Hub, "
              f"Borderline ≤ {AIR_MASS_DEV_INVESTIGATE:.0f} mg/Hub, Investigate above."),
        ("p", "The air mass system consists of: turbo pressure sensor, intake air temperature sensor, "
              "charge air temperature sensor, air-mass flow sensor (MAF), EGR controller (valve + pressure "
              "transducer), charge-air pressure actuator (turbo + pressure converter), swirl flaps, "
              "air filter, hoses, charge air cooler, and exhaust system."),
        ("p", "ISTA's air-mass system test checks all these components by activating the turbo at min and max "
              "duty while measuring EGR response and air-mass changes. A fault in any component can cause "
              "air-mass deviation."),
        ("p", "EGR position (EGRCD_rOut) is shown on the air-system graph. If EGR is stuck open, it bleeds "
              "off boost pressure and reduces power. If stuck closed, NOx emissions increase. "
              "A range of less than 5% movement over a drive suggests a stuck EGR valve."),
    )),
    ("Actuator response", (
        ("p", "The actuator lag estimate measures how quickly boost pressure responds to changes in "
              "the governor duty cycle. It uses cross-correlation of duty changes and gap changes "
              "on transient (non-steady) samples."),
        ("p", f"A healthy VNT turbo should respond within about {ACTUATOR_LAG_GOOD_S:.1f} s. "
              f"Lag above {ACTUATOR_LAG_INVESTIGATE_S:.1f} s suggests sticky VNT vanes, a weak vacuum "
              "supply, a leaking vacuum line, or a failing pressure converter."),
        ("p", "Common causes of slow turbo response: carbon build-up on VNT mechanism, vacuum leaks "
              "in the control system, worn vacuum pump, sticking control rod, or a failing BPA "
              "(pressure converter)."),
    )),
    ("Stationary & idle diagnostic test routines", (
        ("n", "Test 1: Key-On Engine-Off (KOEO) sensor plausibility. Before starting the engine, turn ignition "
              "on (KOEO, 0 rpm, 0 km/h) and record for 10–15 seconds. Actual boost (BPSCD_pOutVal) and atmospheric "
              "pressure (APSCD_pVal) must agree closely (within ±30 hPa). Intake air temp (IATSCD_tAir_Carb) and "
              "charge air temp (IATSCD_tAirCats) should also read close to ambient temperature on a cold engine. "
              "A significant gap at KOEO indicates an offset or failing manifold pressure sensor or wiring fault."),
        ("n", "Test 2: Warm idle baseline. Start the engine, warm to operating temperature (coolant > 75°C), "
              "and let it idle in neutral with clutch released and no throttle for 30–60 seconds. Idle RPM should be "
              "stable (~750–850 rpm). Boost target and actual should remain near atmospheric pressure (~980–1030 hPa), "
              "with boost gap within ±50 hPa. Boost pressure actuator (BPA) duty cycle typically sits around 60–75% "
              "holding the VNT vanes ready. EGR position should be active (typically 20–40% on warm idle) and air-mass "
              "deviation should stay within ±100 mg/Hub."),
        ("n", "Test 3: Free-rev actuator and EGR response. In neutral, briefly snap the throttle to 2500–3000 rpm "
              "and release. Watch the BPA duty cycle and EGR position response on the live graphs. As throttle is applied, "
              "EGR should close promptly (<10%) to prioritize combustion air. BPA duty cycle should change rapidly to spool "
              "the turbo. On throttle lift-off, check for smooth return of the actuator rod without sticking or hunting."),
        ("n", "Test 4: Vacuum supply and leak check. The VNT actuator and diverter valve depend on mechanical vacuum "
              "from the engine-driven vacuum pump. If BPA duty cycle commands high vacuum but actual boost does not respond, "
              "or if actuator lag exceeds 1.5 s, inspect the rubber vacuum hoses, vacuum reservoir, brake booster line, "
              "and the BPA solenoid valve for leaks, cracked elbows, or oil contamination."),
    )),
    ("How to drive", (
        ("n", "Set up first. Enable the turbo set (it applies to this session only), start logging, and have a "
              "passenger or stop before you begin. Don't read or adjust the screen while driving."),
        ("n", "Use a flat, quiet, straight road with light traffic. Hills and traffic break the steady test."),
        ("n", f"Hold steady states for 15–20 seconds or more. Each bin needs about {MIN_STEADY_SAMPLES} steady "
              f"samples, and the {STEADY_WINDOW_S:.0f}-second window needs time at each end."),
        ("n", "Cover several RPM bands at light load. In a higher gear, hold a constant speed and roll through "
              "roughly 1500, 2000, 2500, 3000 and 3500 rpm. Do this in 4th, 5th and 6th gear. Each speed and gear "
              "combination gives a different RPM."),
        ("n", "Repeat at a few light-throttle levels. Hold the same RPM with the pedal at a different position, "
              "such as a light cruise and a slightly heavier load. This spreads samples across torque bins."),
        ("n", "Do some full-throttle pulls for the transient table. Pull in 2nd to 4th gear from low to high RPM. "
              "These samples are transient, so they get no status, but they show how the turbo responds and "
              "provide data for the actuator lag estimate."),
        ("n", "Let the engine settle between runs. Do a short cool-down drive and avoid repeated high-load pulls "
              "in a row."),
    )),
)


class TurboGuideDialog(tk.Toplevel):
    def __init__(self, parent: tk.Misc) -> None:
        super().__init__(parent)
        self.title("Turbo tables explained")
        self.transient(parent)
        self.geometry("660x600")
        frame = ttk.Frame(self, padding=12)
        frame.pack(fill="both", expand=True)
        text = tk.Text(frame, wrap="word", padx=8, pady=6, borderwidth=0, cursor="arrow")
        scroll = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        text.pack(side="left", fill="both", expand=True)
        _fill_guide(text)
        text.configure(state="disabled")
        ttk.Button(frame, text="Close", command=self.destroy).pack(side="bottom", anchor="e", pady=(8, 0))
        self.bind("<Escape>", lambda _e: self.destroy())
        _grab_once_mapped(self)


def _fill_guide(text: tk.Text) -> None:
    text.tag_configure("title", font=("TkDefaultFont", 13, "bold"), spacing1=4, spacing3=8)
    text.tag_configure("heading", font=("TkDefaultFont", 11, "bold"), spacing1=12, spacing3=4)
    text.tag_configure("body", lmargin1=0, lmargin2=0, spacing3=6)
    text.tag_configure("step", lmargin1=0, lmargin2=STEP_INDENT_PX, tabs=(STEP_INDENT_PX,), spacing3=6)
    text.insert("end", "Turbo tables explained\n", "title")
    for heading, items in GUIDE_SECTIONS:
        text.insert("end", heading + "\n", "heading")
        for number, (kind, body) in enumerate(items, start=1):
            if kind == "n":
                text.insert("end", f"{number}.\t{body}\n", "step")
            else:
                text.insert("end", body + "\n", "body")
