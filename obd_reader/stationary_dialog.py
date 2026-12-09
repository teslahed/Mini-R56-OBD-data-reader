"""Guided modal wizard for stationary and idle diagnostic tests."""

import csv
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Callable, Sequence

from .dialogs import _grab_once_mapped
from .logger import CsvLogger
from .variables import Variable
from .stationary_test import (
    ADDR_ACTUAL,
    ADDR_AIR_MASS_DEV,
    ADDR_ATMOS,
    ADDR_BPA_DUTY,
    ADDR_CHARGE_TEMP,
    ADDR_COOLANT_TEMP,
    ADDR_DUTY,
    ADDR_EGR_POS,
    ADDR_INTAKE_TEMP,
    ADDR_RPM,
    ADDR_SPEED,
    ADDR_TARGET,
    DiagnosticSuiteResult,
    StepEvaluation,
    compile_diagnostic_suite,
    format_step_note,
    format_suite_note,
    evaluate_free_rev_samples,
    evaluate_koeo_samples,
    evaluate_vacuum_system,
    evaluate_warm_idle_samples,
    missing_sensor_evaluation,
)

LIVE_COLUMNS = 2

STATUS_COLORS = {
    "PASS": "#1a7f37",
    "WARN": "#d9822b",
    "FAIL": "#cf222e",
    "INFO": "#555555",
    "SKIPPED": "gray",
}

STEP_CONFIGS = [
    {
        "step_num": 1,
        "title": "Step 1 of 4: KOEO Sensor Plausibility",
        "badge": "Key-On Engine-Off",
        "instructions": (
            "1. Turn ignition ON (Position 2 / Start button without clutch/brake depressed).\n"
            "2. Do NOT crank or start the engine (RPM must be 0, Speed 0 km/h).\n"
            "3. Click 'Start Step 1' to record for 12 seconds.\n\n"
            "The test checks whether the boost sensor (MAP) matches atmospheric pressure "
            "within ±30 hPa and compares intake & charge temperatures."
        ),
        "duration_s": 12,
        "addresses": (ADDR_RPM, ADDR_ACTUAL, ADDR_ATMOS, ADDR_INTAKE_TEMP, ADDR_CHARGE_TEMP),
        "action_label": "Start Step 1 (KOEO)",
    },
    {
        "step_num": 2,
        "title": "Step 2 of 4: Warm Idle Baseline",
        "badge": "Warm Idle",
        "instructions": (
            "1. Start the engine and warm up to operating temperature (Coolant > 75°C).\n"
            "2. Place transmission in neutral, release the clutch pedal, and do not touch the throttle.\n"
            "3. Click 'Start Step 2' to record 25 seconds of stable idle.\n\n"
            "The test checks idle RPM stability (750–850 rpm), boost vs target (±50 hPa), "
            "BPA actuator holding duty (60–75%), EGR activity (20–40%), and air-mass deviation."
        ),
        "duration_s": 25,
        "addresses": (
            ADDR_COOLANT_TEMP, ADDR_RPM, ADDR_ACTUAL, ADDR_TARGET,
            ADDR_BPA_DUTY, ADDR_EGR_POS, ADDR_AIR_MASS_DEV,
        ),
        "action_label": "Start Step 2 (Idle)",
    },
    {
        "step_num": 3,
        "title": "Step 3 of 4: Free-Rev Actuator & EGR Response",
        "badge": "Throttle Snap",
        "instructions": (
            "1. Keep the engine idling in neutral.\n"
            "2. Click 'Start Step 3' (a 30-second recording window will begin).\n"
            "3. Snap the throttle pedal briskly to 2500–3000 RPM and release immediately.\n"
            "4. Repeat the snap 3 to 5 times, waiting for the engine to return to idle between snaps.\n\n"
            "The test verifies that the EGR valve closes immediately (<10%), that the VNT actuator "
            "duty modulates rapidly to spool the turbo, and that RPM returns smoothly."
        ),
        "duration_s": 30,
        "addresses": (ADDR_RPM, ADDR_ACTUAL, ADDR_BPA_DUTY, ADDR_EGR_POS),
        "action_label": "Start Step 3 (Free-Rev)",
    },
    {
        "step_num": 4,
        "title": "Step 4 of 4: Vacuum Supply & Mechanical Leak Check",
        "badge": "Vacuum & Actuator",
        "instructions": (
            "Review the mechanical vacuum supply and actuator linkage:\n"
            "• Engine vacuum pump must supply ≥ 650–800 mbar vacuum.\n"
            "• Inspect rubber vacuum hose elbows to the VNT actuator and diverter valve.\n"
            "• Inspect the vacuum reservoir and brake booster check valve for leaks or cracks.\n"
            "• Inspect the BPA solenoid valve filter and harness connector.\n\n"
            "After inspecting, choose 'Inspection OK (Pass)' or 'Vacuum Fault (Fail)'."
        ),
        "duration_s": 0,
        "addresses": (),
        "action_label": "Complete Diagnostic Suite",
    },
]


def wizard_addresses() -> tuple[int, ...]:
    return tuple(sorted({a for cfg in STEP_CONFIGS for a in cfg["addresses"]}))


class GuidedStationaryDialog(tk.Toplevel):
    """Step-by-step guided modal dialog that instructs the user, logs OBD samples,
    and automatically calculates diagnostic verdicts for each stationary test routine."""

    def __init__(
        self,
        parent: tk.Misc,
        latest_provider: Callable[[], dict[int, float]],
        is_connected: Callable[[], bool],
        reconnect: Callable[[], None],
        export_dir: Path | None = None,
        set_watch: Callable[[tuple[int, ...] | None], None] | None = None,
        set_wizard_logging: Callable[[bool], bool] | None = None,
        variables: dict[int, Variable] | None = None,
        start_log: Callable[[], Path | None] | None = None,
        add_note: Callable[[str], None] | None = None,
        finish_log: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.title("Guided Stationary & Idle Diagnostic Wizard")
        self.transient(parent)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.geometry("800x700")
        self.minsize(780, 680)

        self._latest_provider = latest_provider
        self._is_connected = is_connected
        self._reconnect = reconnect
        self._set_watch = set_watch or (lambda _addresses: None)
        self._set_wizard_logging = set_wizard_logging or (lambda _locked: True)
        self._variables = variables or {}
        self._export_dir = export_dir or Path.home()
        self._add_note = add_note or (lambda _text: None)
        self._finish_log = finish_log or (lambda: None)

        self._current_step_idx = 0
        self._step_samples: dict[int, list[dict[int, float]]] = {1: [], 2: [], 3: [], 4: []}
        self._step_results: dict[int, StepEvaluation] = {}
        self._suite_result: DiagnosticSuiteResult | None = None

        self._is_recording = False
        self._recording_with_link = False
        self._seconds_remaining = 0
        self._timer_id: str | None = None
        self._telemetry_id: str | None = None

        self._build_ui()
        self._update_step_view()
        _grab_once_mapped(self)

    def _build_ui(self) -> None:
        root_frame = ttk.Frame(self, padding=12)
        root_frame.pack(fill="both", expand=True)

        # Header bar
        header_frame = ttk.Frame(root_frame)
        header_frame.pack(fill="x", pady=(0, 8))
        self._header_title = ttk.Label(header_frame, text="", font=("TkDefaultFont", 12, "bold"))
        self._header_title.pack(side="left")
        self._header_badge = ttk.Label(header_frame, text="", font=("TkDefaultFont", 10, "italic"), foreground="#0055aa")
        self._header_badge.pack(side="right")

        ttk.Separator(root_frame, orient="horizontal").pack(fill="x", pady=(0, 8))

        # Instructions Box
        self._instruct_frame = ttk.LabelFrame(root_frame, text=" Instructions & Procedure ", padding=10)
        self._instruct_frame.pack(fill="x", pady=(0, 8))
        self._instruct_label = ttk.Label(self._instruct_frame, text="", wraplength=660, justify="left")
        self._instruct_label.pack(fill="x")

        # Live Monitor / Precondition Banner
        self._live_frame = ttk.LabelFrame(root_frame, text=" Live Preconditions & Telemetry ", padding=8)
        self._live_frame.pack(fill="x", pady=(0, 8))

        self._live_sensor_row = ttk.Frame(self._live_frame)
        self._live_sensor_row.pack(fill="x")
        self._live_cells: dict[int, tuple[tk.StringVar, Variable | None]] = {}

        link_row = ttk.Frame(self._live_frame)
        link_row.pack(fill="x", pady=(4, 0))
        self._link_var = tk.StringVar(value="Link: --")
        self._link_label = ttk.Label(link_row, textvariable=self._link_var, font=("TkDefaultFont", 9, "bold"))
        self._link_label.pack(side="left")

        # Progress / Timer section
        self._progress_frame = ttk.Frame(root_frame)
        self._progress_frame.pack(fill="x", pady=(4, 8))
        self._progress_bar = ttk.Progressbar(self._progress_frame, orient="horizontal", mode="determinate")
        self._progress_bar.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self._timer_label = ttk.Label(self._progress_frame, text="Ready", width=12)
        self._timer_label.pack(side="right")

        # Result Details Area
        self._result_frame = ttk.LabelFrame(root_frame, text=" Step Analysis & Verdict ", padding=8)
        self._result_frame.pack(fill="both", expand=True, pady=(0, 8))
        self._result_text = tk.Text(self._result_frame, wrap="word", height=7, font=("TkDefaultFont", 9))
        self._result_scroll = ttk.Scrollbar(self._result_frame, orient="vertical", command=self._result_text.yview)
        self._result_text.configure(yscrollcommand=self._result_scroll.set)
        self._result_scroll.pack(side="right", fill="y")
        self._result_text.pack(side="left", fill="both", expand=True)
        for status, color in STATUS_COLORS.items():
            self._result_text.tag_configure(status, foreground=color)
        self._result_text.tag_configure("HEADING", font=("TkDefaultFont", 9, "bold"))

        # Action Buttons
        self._btn_frame = ttk.Frame(root_frame)
        self._btn_frame.pack(fill="x", pady=(4, 0))

        self._action_btn = ttk.Button(self._btn_frame, text="Start Test", command=self._on_action_click)
        self._action_btn.pack(side="left")

        self._pass_btn = ttk.Button(self._btn_frame, text="Inspection OK (Pass)", command=lambda: self._on_inspection(True))
        self._fail_btn = ttk.Button(self._btn_frame, text="Vacuum Fault (Fail)", command=lambda: self._on_inspection(False))

        self._skip_btn = ttk.Button(self._btn_frame, text="Skip Step", command=self._on_skip)
        self._skip_btn.pack(side="left", padx=(8, 0))

        self._export_btn = ttk.Button(self._btn_frame, text="Export Report", command=self._on_export)
        self._export_btn.pack(side="left", padx=(8, 0))

        self._reconnect_btn = ttk.Button(self._btn_frame, text="Reconnect", command=self._on_reconnect, state="disabled")
        self._reconnect_btn.pack(side="left", padx=(8, 0))

        self._close_btn = ttk.Button(self._btn_frame, text="Close", command=self._on_close)
        self._close_btn.pack(side="right")

        self._next_btn = ttk.Button(self._btn_frame, text="Next Step ▶", command=self._on_next)
        self._next_btn.pack(side="right", padx=(0, 8))

        self._prev_btn = ttk.Button(self._btn_frame, text="◀ Previous", command=self._on_prev)
        self._prev_btn.pack(side="right", padx=(0, 8))

        # Start 200ms background poller for live monitor
        self._poll_live_telemetry()

    def _build_live_rows(self, addresses: tuple[int, ...]) -> None:
        for child in self._live_sensor_row.winfo_children():
            child.destroy()
        self._live_cells = {}
        if not addresses:
            ttk.Label(self._live_sensor_row, text="No live sensors are read in this step.").grid(
                row=0, column=0, sticky="w")
            return
        for index, address in enumerate(addresses):
            meta = self._variables.get(address)
            cell_var = tk.StringVar(value=self._format_sensor(address, meta, None))
            ttk.Label(self._live_sensor_row, textvariable=cell_var, font=("TkDefaultFont", 9),
                      wraplength=320, justify="left").grid(
                row=index // LIVE_COLUMNS, column=index % LIVE_COLUMNS, sticky="w", padx=(0, 16), pady=1)
            self._live_cells[address] = (cell_var, meta)
        for column in range(LIVE_COLUMNS):
            self._live_sensor_row.columnconfigure(column, weight=1, uniform="live")

    @staticmethod
    def _format_sensor(address: int, meta: Variable | None, value: float | None) -> str:
        name = meta.display_name if meta is not None and meta.display_name else f"0x{address:04X}"
        if value is None:
            return f"{name}: NO DATA"
        unit = f" {meta.unit}" if meta is not None and meta.unit else ""
        decimals = meta.decimals if meta is not None else 1
        return f"{name}: {value:.{decimals}f}{unit}"

    def _poll_live_telemetry(self) -> None:
        connected = self._is_connected()
        self._link_var.set("Link: connected" if connected else "Link: LOST - press Reconnect")
        self._reconnect_btn.configure(state="disabled" if connected else "normal")
        if self._current_step_idx >= len(STEP_CONFIGS):
            self._telemetry_id = self.after(200, self._poll_live_telemetry)
            return
        cfg = STEP_CONFIGS[self._current_step_idx]
        try:
            latest = {a: v for a, v in self._latest_provider().items() if a in cfg["addresses"]}
            for address, (cell_var, meta) in self._live_cells.items():
                cell_var.set(self._format_sensor(address, meta, latest.get(address)))

            if self._is_recording and (connected or not self._recording_with_link):
                self._step_samples[cfg["step_num"]].append(dict(latest))
        except Exception:
            pass

        self._telemetry_id = self.after(200, self._poll_live_telemetry)

    def _update_step_view(self) -> None:
        if self._current_step_idx >= len(STEP_CONFIGS):
            self._show_summary_view()
            return

        cfg = STEP_CONFIGS[self._current_step_idx]
        step_num = cfg["step_num"]
        self._set_watch(cfg["addresses"])
        self._build_live_rows(cfg["addresses"])

        self._header_title.configure(text=cfg["title"])
        self._header_badge.configure(text=cfg["badge"])
        self._instruct_label.configure(text=cfg["instructions"])
        inspecting = step_num == 4 and step_num not in self._step_results
        self._set_inspection_mode(inspecting, recording_step=step_num != 4)
        self._action_btn.configure(text=cfg["action_label"], state="normal")

        self._prev_btn.configure(state="normal" if self._current_step_idx > 0 else "disabled")
        self._next_btn.configure(
            text="Next Step ▶" if self._current_step_idx < len(STEP_CONFIGS) - 1 else "View Summary",
            state="disabled" if inspecting else "normal",
        )

        self._progress_bar["value"] = 0
        self._timer_label.configure(text="Ready")

        self._result_text.configure(state="normal")
        self._result_text.delete("1.0", "end")

        if step_num in self._step_results:
            self._display_step_evaluation(self._step_results[step_num])
        else:
            self._result_text.insert("end", "Waiting to start test. Follow the instructions above.\n")
        self._result_text.configure(state="disabled")

    def _on_action_click(self) -> None:
        cfg = STEP_CONFIGS[self._current_step_idx]
        step_num = cfg["step_num"]

        if self._is_recording:
            return

        # Precondition check: verify connection
        if not self._is_connected():
            if not messagebox.askyesno(
                "Diagnostic Connection",
                "The OBD reader is currently disconnected from the DDE.\n"
                "Would you like to run the test anyway (e.g. for simulation/testing)?",
                parent=self,
            ):
                return

        # Reset samples for this step
        self._step_samples[step_num] = []
        duration = cfg["duration_s"]
        self._seconds_remaining = duration
        self._recording_with_link = self._is_connected()
        self._is_recording = True
        self._action_btn.configure(state="disabled")
        self._skip_btn.configure(state="disabled")
        self._next_btn.configure(state="disabled")
        self._prev_btn.configure(state="disabled")

        self._progress_bar["maximum"] = duration
        self._progress_bar["value"] = 0
        self._timer_label.configure(text=f"Logging... {duration}s")

        self._result_text.configure(state="normal")
        self._result_text.delete("1.0", "end")
        self._result_text.insert("end", f"▶ Recording Step {step_num} live data...\n")
        self._result_text.configure(state="disabled")

        self._tick_recording()

    def _tick_recording(self) -> None:
        if not self._is_recording:
            return

        if self._recording_with_link and not self._is_connected():
            self._timer_label.configure(text=f"Link lost - {self._seconds_remaining}s paused")
            self.after(1000, self._tick_recording)
            return

        self._seconds_remaining -= 1
        cfg = STEP_CONFIGS[self._current_step_idx]
        elapsed = cfg["duration_s"] - self._seconds_remaining
        self._progress_bar["value"] = elapsed
        self._timer_label.configure(text=f"{self._seconds_remaining}s left")

        if self._seconds_remaining <= 0:
            self._is_recording = False
            self._timer_label.configure(text="Finished")
            self._action_btn.configure(state="normal")
            self._skip_btn.configure(state="normal")
            self._next_btn.configure(state="normal")
            self._prev_btn.configure(state="normal" if self._current_step_idx > 0 else "disabled")
            self._evaluate_current_step()
        else:
            self.after(1000, self._tick_recording)

    def _evaluate_current_step(self) -> None:
        cfg = STEP_CONFIGS[self._current_step_idx]
        step_num = cfg["step_num"]
        samples = self._step_samples[step_num]

        evaluators = {1: evaluate_koeo_samples, 2: evaluate_warm_idle_samples, 3: evaluate_free_rev_samples}
        if step_num not in evaluators:
            return
        eval_res = missing_sensor_evaluation(step_num, cfg["title"], samples, cfg["addresses"]) or evaluators[step_num](samples)

        self._step_results[step_num] = eval_res
        self._add_note(format_step_note(eval_res))
        self._result_text.configure(state="normal")
        self._result_text.delete("1.0", "end")
        self._display_step_evaluation(eval_res)
        self._result_text.configure(state="disabled")

    def _evaluate_step_4(self, inspection_passed: bool | None) -> None:
        step2 = self._step_results.get(2, StepEvaluation(2, "Idle", "SKIPPED", "Skipped"))
        step3 = self._step_results.get(3, StepEvaluation(3, "Rev", "SKIPPED", "Skipped"))
        eval_res = evaluate_vacuum_system(step2, step3, inspection_passed=inspection_passed)
        self._step_results[4] = eval_res
        self._add_note(format_step_note(eval_res))

    def _on_inspection(self, passed: bool) -> None:
        self._evaluate_step_4(inspection_passed=passed)
        self._update_step_view()

    def _set_inspection_mode(self, inspecting: bool, recording_step: bool) -> None:
        for btn in (self._action_btn, self._pass_btn, self._fail_btn):
            btn.pack_forget()
        if inspecting:
            self._pass_btn.pack(side="left", before=self._skip_btn)
            self._fail_btn.pack(side="left", padx=(8, 0), before=self._skip_btn)
        elif recording_step:
            self._action_btn.pack(side="left", before=self._skip_btn)

    def _display_step_evaluation(self, eval_res: StepEvaluation) -> None:
        self._insert_verdict(eval_res.status, f"Status: [{eval_res.status}] - {eval_res.summary}\n\n")
        self._insert_checks(eval_res.details)
        if eval_res.metrics:
            self._result_text.insert("end", "\nKey Metrics:\n", "HEADING")
            for k, v in eval_res.metrics.items():
                self._result_text.insert("end", f"   - {k}: {v}\n")

    def _insert_verdict(self, status: str, text: str) -> None:
        self._result_text.insert("end", text, status)

    def _insert_checks(self, details: Sequence[str]) -> None:
        passed: list[str] = []
        flagged: list[tuple[str, str]] = []
        other: list[str] = []
        for d in details:
            status = getattr(d, "status", "INFO")
            if status == "PASS":
                passed.append(d)
            elif status in ("WARN", "FAIL"):
                flagged.append((status, d))
            else:
                other.append(d)
        if passed:
            self._result_text.insert("end", "Passed checks:\n", "HEADING")
            for d in passed:
                self._result_text.insert("end", f" ✔ {d}\n", "PASS")
        if flagged:
            self._result_text.insert("end", "Failed / warning checks:\n", "HEADING")
            for status, d in flagged:
                self._result_text.insert("end", f" ✘ {d}\n", status)
        for d in other:
            self._result_text.insert("end", f" • {d}\n", "INFO")

    def _show_summary_view(self) -> None:
        self._current_step_idx = len(STEP_CONFIGS)
        self._header_title.configure(text="Stationary Diagnostic Suite: Overall Results")
        self._header_badge.configure(text="Summary")
        self._instruct_label.configure(
            text="Comprehensive evaluation compiled from all guided stationary test steps. "
                 "Review findings and recommendations below."
        )

        all_steps = [
            self._step_results.get(i, StepEvaluation(i, STEP_CONFIGS[i-1]["badge"], "SKIPPED", "Not completed."))
            for i in range(1, 5)
        ]
        self._suite_result = compile_diagnostic_suite(all_steps)
        self._add_note(format_suite_note(self._suite_result))

        self._set_inspection_mode(False, recording_step=True)
        self._action_btn.configure(text="Restart Wizard", command=self._restart_wizard)
        self._skip_btn.configure(state="disabled")
        self._next_btn.configure(state="disabled")
        self._prev_btn.configure(state="normal")
        self._timer_label.configure(text=f"Verdict: {self._suite_result.overall_status}")
        self._progress_bar["value"] = self._progress_bar["maximum"]

        self._result_text.configure(state="normal")
        self._result_text.delete("1.0", "end")

        self._insert_verdict(self._suite_result.overall_status,
                             f"OVERALL VERDICT: [{self._suite_result.overall_status}] - {self._suite_result.verdict}\n")
        self._result_text.insert("end", "=" * 65 + "\n\n")

        for s in self._suite_result.steps:
            self._insert_verdict(s.status, f"Step {s.step_num} ({s.name}): [{s.status}] - {s.summary}\n")
            self._insert_checks(s.details)
            self._result_text.insert("end", "\n")

        self._result_text.insert("end", "Diagnostic Recommendations:\n", "HEADING")
        for r in self._suite_result.recommendations:
            self._result_text.insert("end", f" → {r}\n")

        self._result_text.configure(state="disabled")

    def _restart_wizard(self) -> None:
        self._current_step_idx = 0
        self._step_samples = {1: [], 2: [], 3: [], 4: []}
        self._step_results = {}
        self._suite_result = None
        self._action_btn.configure(command=self._on_action_click)
        self._skip_btn.configure(state="normal")
        self._update_step_view()

    def _on_next(self) -> None:
        if self._is_recording:
            return
        if self._current_step_idx < len(STEP_CONFIGS) - 1:
            self._current_step_idx += 1
            self._update_step_view()
        else:
            self._show_summary_view()

    def _on_prev(self) -> None:
        if self._is_recording:
            return
        if self._current_step_idx > 0:
            self._current_step_idx -= 1
            self._action_btn.configure(command=self._on_action_click)
            self._skip_btn.configure(state="normal")
            self._update_step_view()

    def _on_skip(self) -> None:
        if self._is_recording:
            return
        step_num = STEP_CONFIGS[self._current_step_idx]["step_num"]
        self._step_results[step_num] = StepEvaluation(
            step_num=step_num,
            name=STEP_CONFIGS[self._current_step_idx]["badge"],
            status="SKIPPED",
            summary="Test skipped by user.",
            details=["Step was skipped without recording samples."]
        )
        self._on_next()

    def _on_export(self) -> None:
        path = filedialog.asksaveasfilename(
            parent=self,
            title="Save Stationary Diagnostic Report",
            initialdir=self._export_dir,
            defaultextension=".txt",
            filetypes=[("Text Report", "*.txt"), ("All Files", "*.*")],
        )
        if not path:
            return

        try:
            content = self._result_text.get("1.0", "end")
            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            header = f"MINI R56 EDC16C35 Stationary Diagnostic Report\nGenerated: {timestamp}\n\n"
            Path(path).write_text(header + content, encoding="utf-8")
            messagebox.showinfo("Export Successful", f"Report saved to:\n{path}", parent=self)
        except Exception as exc:
            messagebox.showerror("Export Failed", str(exc), parent=self)

    def _on_reconnect(self) -> None:
        self._reconnect()

    def _on_close(self) -> None:
        self._is_recording = False
        self._set_watch(None)
        if self._telemetry_id is not None:
            self.after_cancel(self._telemetry_id)
        self.destroy()
        self._finish_log()
        self._set_wizard_logging(False)
