import time
import tkinter as tk
from pathlib import Path
from tkinter import ttk

import pytest

from obd_reader import gui
from obd_reader.dtc import DtcRecord, ModuleDtcs
from obd_reader.ecu_info import InfoItem
from obd_reader.variables import Variable, save_variables

VARIABLES = [
    Variable(address=0x0004, name="CoEng_rTrq", label="Engine torque", unit="%", scale=1.0, poll=False),
    Variable(address=0x000B, name="BPSCD_pLin", label="Barometric pressure", unit="hPa", scale=1.0, poll=True),
    Variable(address=0x000C, name="Eng_nAvrg", label="Engine RPM", unit="rpm", scale=1.0, poll=True),
    Variable(address=0x0005, name="CTSCD_tClntLin", unit="deg C", scale=1.0, poll=False),
]
RPM = VARIABLES[2]
LOG_TEXT = (
    f"Time,Elapsed [s],{RPM.column_label()}\n"
    "12:00:00,0.0,10\n12:00:01,1.0,30\n12:00:03,3.0,70\n12:00:04,4.0,20\n"
)


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    variables_path = tmp_path / "variables.csv"
    save_variables(VARIABLES, variables_path)
    monkeypatch.setattr(gui, "DEFAULT_PATH", variables_path)
    monkeypatch.setattr(gui, "SETTINGS_PATH", tmp_path / "settings.json")
    try:
        window = gui.ReaderApp()
    except tk.TclError as exc:
        pytest.skip(f"no display available: {exc}")
    window.withdraw()
    yield window
    window.destroy()


@pytest.fixture
def session_log(tmp_path: Path) -> Path:
    path = tmp_path / "session.csv"
    path.write_text(LOG_TEXT, encoding="utf-8")
    return path


def find_widget(root: tk.Misc, cls: type, text: str):
    for child in root.winfo_children():
        if isinstance(child, cls) and _text_of(child) == text:
            return child
        try:
            return find_widget(child, cls, text)
        except LookupError:
            continue
    raise LookupError(f"no {cls.__name__} with text {text!r}")


def _text_of(widget: tk.Misc) -> str:
    try:
        return str(widget.cget("text"))
    except tk.TclError:
        return ""


def visible_addresses(app: gui.ReaderApp) -> set[int]:
    return {int(iid) for iid in app._tree.get_children()}


def test_search_typing_filters_rows_and_count(app: gui.ReaderApp):
    assert visible_addresses(app) == {v.address for v in VARIABLES}
    app._search_entry.focus_force()
    app._search_entry.insert(0, "rpm")
    assert visible_addresses(app) == {RPM.address}
    assert app._count_label.cget("text") == "Showing 1 of 4"


def test_escape_in_search_box_clears_filter(app: gui.ReaderApp):
    app.deiconify()
    app.update()
    app._search_entry.focus_force()
    app.update()
    app._search_entry.insert(0, "rpm")
    app._search_entry.event_generate("<Escape>")
    app.update()
    assert app._search.get() == ""
    assert visible_addresses(app) == {v.address for v in VARIABLES}


def test_polled_only_checkbox_hides_unpolled_rows_and_combines_with_search(app: gui.ReaderApp):
    checkbox = find_widget(app, ttk.Checkbutton, "Polled only")
    checkbox.invoke()
    assert visible_addresses(app) == {0x000B, 0x000C}
    app._search_entry.insert(0, "pressure")
    assert visible_addresses(app) == {0x000B}
    checkbox.invoke()
    assert visible_addresses(app) == {0x000B}
    app._clear_search()
    assert visible_addresses(app) == {v.address for v in VARIABLES}


def test_opening_log_shows_banner_and_playback_values(app: gui.ReaderApp, session_log: Path):
    app._load_playback(session_log)
    assert app._banner.cget("text") == "PLAYBACK (paused): session.csv   0.0 / 4.0 s"
    assert app._play_btn.cget("text") == "Play"
    assert str(app._play_btn.cget("state")) == "normal"
    assert app._tree.item(str(RPM.address), "values")[3] == "10"


def test_playback_lists_changing_variables_first_ignoring_polling(app: gui.ReaderApp, session_log: Path):
    live_first = app._tree.get_children()[0]
    assert live_first == str(VARIABLES[1].address)
    app._load_playback(session_log)
    assert app._tree.get_children()[0] == str(RPM.address)
    app._close_playback()
    assert app._tree.get_children()[0] == live_first


def test_play_button_starts_and_pauses_playback(app: gui.ReaderApp, session_log: Path):
    app._load_playback(session_log)
    find_widget(app, ttk.Button, "Play").invoke()
    assert app._playback.playing
    assert app._play_btn.cget("text") == "Pause"
    assert "PLAYBACK (playing)" in app._banner.cget("text")
    app._last_tick = time.monotonic() - 1.0
    app._playback_tick()
    assert app._playback.position == pytest.approx(1.0, abs=0.05)
    assert app._tree.item(str(RPM.address), "values")[3] == "30"
    find_widget(app, ttk.Button, "Pause").invoke()
    assert not app._playback.playing


def test_threshold_next_and_previous_buttons_jump_between_crossings(app: gui.ReaderApp, session_log: Path):
    app._load_playback(session_log)
    app._cross_var.set(RPM.column_label())
    app._threshold.set("50")
    find_widget(app, ttk.Button, "Next >").invoke()
    assert app._playback.position == pytest.approx(3.0)
    find_widget(app, ttk.Button, "Next >").invoke()
    assert app._playback.position == pytest.approx(4.0)
    find_widget(app, ttk.Button, "Next >").invoke()
    assert app._crossing_msg.get() == "No further crossings."
    assert app._playback.position == pytest.approx(4.0)
    find_widget(app, ttk.Button, "< Previous").invoke()
    assert app._playback.position == pytest.approx(3.0)


def test_crossing_controls_report_missing_inputs(app: gui.ReaderApp, session_log: Path):
    find_widget(app, ttk.Button, "Next >").invoke()
    assert app._crossing_msg.get() == "Open a log first."
    app._load_playback(session_log)
    find_widget(app, ttk.Button, "Next >").invoke()
    assert app._crossing_msg.get() == "Choose a variable."
    app._cross_var.set(RPM.column_label())
    app._threshold.set("fifty")
    find_widget(app, ttk.Button, "Next >").invoke()
    assert app._crossing_msg.get() == "Enter a numeric threshold."


def test_set_a_b_and_loop_buttons_repeat_the_range(app: gui.ReaderApp, session_log: Path):
    assert str(find_widget(app, ttk.Button, "Set A").cget("state")) == "disabled"
    app._load_playback(session_log)
    assert str(find_widget(app, ttk.Button, "Set A").cget("state")) == "normal"
    app._on_seek("1.0")
    find_widget(app, ttk.Button, "Set A").invoke()
    app._on_seek("3.0")
    find_widget(app, ttk.Button, "Set B").invoke()
    assert app._range_var.get() == "A-B: 1.0 s to 3.0 s"
    find_widget(app, ttk.Checkbutton, "Loop").invoke()
    assert app._playback.loop
    find_widget(app, ttk.Button, "Play").invoke()
    assert app._playback.position == pytest.approx(1.0)
    app._last_tick = time.monotonic() - 2.5
    app._playback_tick()
    assert app._playback.playing
    assert app._playback.position == pytest.approx(1.5, abs=0.05)
    find_widget(app, ttk.Button, "Clear A-B").invoke()
    assert app._range_var.get() == "A-B: not set"


def test_seek_handler_moves_playback_and_banner(app: gui.ReaderApp, session_log: Path):
    app._load_playback(session_log)
    app._on_seek("2.5")
    assert app._playback.position == pytest.approx(2.5)
    assert app._banner.cget("text").endswith("2.5 / 4.0 s")
    assert app._tree.item(str(RPM.address), "values")[3] == "30"


def test_close_log_resets_playback_controls(app: gui.ReaderApp, session_log: Path):
    app._load_playback(session_log)
    find_widget(app, ttk.Button, "Close log").invoke()
    assert app._playback is None
    assert app._banner.cget("text") == ""
    assert str(app._play_btn.cget("state")) == "disabled"
    assert app._tree.item(str(RPM.address), "values")[3] == "-"


def test_parse_log_size_mb_converts_valid_values():
    assert gui.parse_log_size_mb("10") == 10 * 1024 * 1024
    assert gui.parse_log_size_mb(" 0.5 ") == 512 * 1024


@pytest.mark.parametrize("text", ["", "ten", "0", "0.05", "2048", "nan", "inf"])
def test_parse_log_size_mb_rejects_invalid_values(text: str):
    with pytest.raises(ValueError, match="Max file size"):
        gui.parse_log_size_mb(text)


def test_max_file_size_entry_defaults_to_ten_mb_and_is_editable(app: gui.ReaderApp):
    assert app._max_mb.get() == "10"
    assert str(app._max_mb_entry.cget("state")) == "normal"


def test_dtc_tab_lists_codes_per_module_and_reports_empty_and_error(app):
    app._dtc_notes = {}
    app._show_dtcs((
        ModuleDtcs(name="DDE", address=0x12, records=(DtcRecord(code="43DF", status=0x68),)),
        ModuleDtcs(name="DSC", address=0x29, records=(DtcRecord(code="012A", status=0x10),)),
        ModuleDtcs(name="KOMBI", address=0x60, error="no response"),
    ))
    rows = [app._dtc_tree.item(iid, "values") for iid in app._dtc_tree.get_children()]
    assert rows[0] == ("DDE", "43DF", "", "implausible signal, test conditions met, present now and stored, no warning lamp (68)")
    assert rows[1] == ("DSC", "012A", "", "no matching symptom, test conditions not yet met, never occurred, no warning lamp (10)")
    assert app._dtc_msg.get() == "2 stored DTC(s). Read failed: KOMBI: no response"

    app._show_dtcs((ModuleDtcs(name="DDE", address=0x12),))
    assert app._dtc_tree.get_children() == ()
    assert app._dtc_msg.get() == "No stored DTCs."


def test_clicking_dtc_heading_cycles_ascending_descending_and_default(app):
    app._show_dtcs((
        ModuleDtcs(name="DSC", address=0x29, records=(DtcRecord(code="012A", status=0x10),)),
        ModuleDtcs(name="DDE", address=0x12, records=(DtcRecord(code="43DF", status=0x68),)),
        ModuleDtcs(name="KOMBI", address=0x60, records=(DtcRecord(code="0AAA", status=0x10),)),
    ))
    tree = app._dtc_tree

    def modules():
        return [tree.item(iid, "values")[0] for iid in tree.get_children()]

    assert modules() == ["DSC", "DDE", "KOMBI"]
    app._sort_dtc_tree("module")
    assert modules() == ["DDE", "DSC", "KOMBI"]
    assert tree.heading("module", "text") == "Module ▲"
    app._sort_dtc_tree("module")
    assert modules() == ["KOMBI", "DSC", "DDE"]
    assert tree.heading("module", "text") == "Module ▼"
    app._sort_dtc_tree("module")
    assert modules() == ["DSC", "DDE", "KOMBI"]
    assert tree.heading("module", "text") == "Module"


def test_clicking_variable_heading_sorts_by_column_and_cycles_back_to_default(app):
    tree = app._tree

    def names():
        return [tree.set(iid, "name") for iid in tree.get_children()]

    default = names()
    app._sort_variables("name")
    assert names() == sorted(default, key=str.casefold)
    assert tree.heading("name", "text") == "Name ▲"
    app._sort_variables("name")
    assert names() == sorted(default, key=str.casefold, reverse=True)
    assert tree.heading("name", "text") == "Name ▼"
    app._sort_variables("name")
    assert names() == default
    assert tree.heading("name", "text") == "Name"


def test_range_columns_show_and_store_edited_range(app):
    iid = str(RPM.address)
    assert app._tree.set(iid, "gauge_min") == "auto"
    assert app._tree.set(iid, "gauge_max") == "auto"
    app._set_range(RPM.address, 500.0, 6500.0)
    assert app._tree.set(iid, "gauge_min") == "500"
    assert app._tree.set(iid, "gauge_max") == "6500"
    assert app._variables[RPM.address].gauge_max == 6500.0
    app._set_range(RPM.address, None, None)
    assert app._tree.set(iid, "gauge_min") == "auto"


def test_refilling_dtc_table_resets_sort_to_default_order(app):
    app._show_dtcs((
        ModuleDtcs(name="DSC", address=0x29, records=(DtcRecord(code="012A", status=0x10),)),
        ModuleDtcs(name="DDE", address=0x12, records=(DtcRecord(code="43DF", status=0x68),)),
    ))
    app._sort_dtc_tree("code")
    app._show_dtcs((
        ModuleDtcs(name="DSC", address=0x29, records=(DtcRecord(code="012A", status=0x10),)),
        ModuleDtcs(name="DDE", address=0x12, records=(DtcRecord(code="43DF", status=0x68),)),
    ))
    assert [app._dtc_tree.item(i, "values")[0] for i in app._dtc_tree.get_children()] == ["DSC", "DDE"]
    assert app._dtc_tree.heading("code", "text") == "Code (raw)"


def test_clicking_info_heading_sorts_rows_and_cycles_back_to_default(app):
    app._show_info((
        InfoItem("Serial number", "1A 89", raw=b"0317"),
        InfoItem("Hardware ID", "1A 80", raw=b"\x00\x01"),
        InfoItem("ECU ID", "21 20", raw=b"OX59"),
    ))
    tree = app._info_tree

    def labels():
        return [tree.item(iid, "values")[0] for iid in tree.get_children()]

    assert labels() == ["Serial number", "Hardware ID", "ECU ID"]
    app._sort_info_tree("label")
    assert labels() == ["ECU ID", "Hardware ID", "Serial number"]
    assert tree.heading("label", "text") == "Item ▲"
    app._sort_info_tree("label")
    assert labels() == ["Serial number", "Hardware ID", "ECU ID"]
    assert tree.heading("label", "text") == "Item ▼"
    app._sort_info_tree("label")
    assert labels() == ["Serial number", "Hardware ID", "ECU ID"]
    assert tree.heading("label", "text") == "Item"


def test_gauge_without_explicit_range_fits_recording_during_playback(app: gui.ReaderApp, session_log: Path):
    assert app._gauge_range(RPM.address) == (0.0, 100.0)
    app._load_playback(session_log)
    lo, hi = app._gauge_range(RPM.address)
    assert lo < 10 and hi > 70
    assert lo > 0 and hi < 100
    gauge = app._gauges[RPM.address]
    assert (gauge._lo, gauge._hi) == (lo, hi)
    app._close_playback()
    assert app._gauge_range(RPM.address) == (0.0, 100.0)


def test_read_dialog_selects_all_by_default_and_returns_ticked_modules(app: gui.ReaderApp, monkeypatch):
    from obd_reader import dialogs
    from obd_reader.dialogs import ReadDtcsDialog
    from obd_reader.dtc import DTC_MODULES

    dialog = ReadDtcsDialog(app)
    dialog._on_read()
    assert dialog.result == tuple(address for address, _name in DTC_MODULES)

    dialog = ReadDtcsDialog(app)
    dialog._set_all(False)
    dialog._vars[0x12].set(True)
    dialog._vars[0x60].set(True)
    dialog._on_read()
    assert dialog.result == (0x12, 0x60)

    dialog = ReadDtcsDialog(app)
    dialog._set_all(False)
    shown = []
    monkeypatch.setattr(dialogs.messagebox, "showinfo", lambda *a, **k: shown.append(a))
    dialog._on_read()
    assert dialog.result is None and shown


def test_clear_dialog_returns_all_modules_or_the_single_chosen_one(app: gui.ReaderApp):
    from obd_reader.dialogs import ClearDtcsDialog
    from obd_reader.dtc import CLEAR_MODULES

    dialog = ClearDtcsDialog(app)
    dialog._on_clear("all")
    assert dialog.result == tuple(address for address, _name in CLEAR_MODULES)

    dialog = ClearDtcsDialog(app)
    dialog._on_clear("96")
    assert dialog.result == (0x60,)


def test_info_tab_shows_each_item_with_raw_reply_and_count(app: gui.ReaderApp):
    items = (
        InfoItem("Software ID", "1A 87", raw=bytes.fromhex("30 37 37 39 38 37 34")),
        InfoItem("Identification option 0x88", "1A 88", error="not supported (NRC 0x12)"),
    )
    app._show_info(items)
    rows = [app._info_tree.item(iid, "values") for iid in app._info_tree.get_children()]
    assert rows == [
        ("Software ID", "1A 87", "0779874", "30 37 37 39 38 37 34"),
        ("Identification option 0x88", "1A 88", "not supported (NRC 0x12)", ""),
    ]
    assert app._info_msg.get() == "Read 1 of 2 items."


def test_info_selection_copies_selected_rows_as_tab_separated_text(app: gui.ReaderApp):
    items = (
        InfoItem("Software ID", "1A 87", raw=bytes.fromhex("30 37 37 39 38 37 34")),
        InfoItem("Identification option 0x88", "1A 88", error="not supported (NRC 0x12)"),
    )
    app._show_info(items)
    first, second = app._info_tree.get_children()
    app._info_tree.selection_set((first, second))
    app._copy_info_selection()
    assert app.clipboard_get() == (
        "Software ID\t1A 87\t0779874\t30 37 37 39 38 37 34\n"
        "Identification option 0x88\t1A 88\tnot supported (NRC 0x12)\t"
    )


def test_info_copy_with_no_selection_leaves_clipboard_alone(app: gui.ReaderApp):
    app.clipboard_clear()
    app.clipboard_append("unchanged")
    app._info_tree.selection_remove(app._info_tree.selection())
    app._copy_info_selection()
    assert app.clipboard_get() == "unchanged"
    assert app._info_msg.get() == "Select one or more rows to copy."


def test_info_button_is_enabled_only_while_connected(app: gui.ReaderApp):
    assert str(app._info_btn.cget("state")) == "disabled"
    app._info_btn.configure(state="normal")
    app._on_closed()
    assert str(app._info_btn.cget("state")) == "disabled"


def test_turbo_graphs_use_variables_csv_ranges(app: gui.ReaderApp):
    from obd_reader.turbo import ADDR_ACTUAL, ADDR_BPA_DUTY
    app._variables[ADDR_ACTUAL] = Variable(address=ADDR_ACTUAL, name="Boost", unit="hPa", scale=1.0,
                                           gauge_min=800.0, gauge_max=3000.0)
    app._variables[ADDR_BPA_DUTY] = Variable(address=ADDR_BPA_DUTY, name="BPA", unit="%", scale=1.0,
                                             gauge_min=0.0, gauge_max=100.0)
    app._turbo.refresh_ranges()
    specs = {spec.address: spec for graph in app._turbo._graphs for spec in graph._specs}
    assert (specs[ADDR_ACTUAL].y_min, specs[ADDR_ACTUAL].y_max) == (800.0, 3000.0)
    assert (specs[ADDR_BPA_DUTY].y_min, specs[ADDR_BPA_DUTY].y_max) == (0.0, 100.0)


def test_dtc_progress_events_update_bar_and_message_until_results_arrive(app):
    from obd_reader.reader import ReadEvent

    app._dtc_notes = {}
    app._set_dtc_busy(True, "Reading DTCs...")
    app._handle(ReadEvent("progress", text="Reading DTCs: DDE (1 of 4)", done=0, total=4))
    assert app._dtc_progress["maximum"] == 4
    assert app._dtc_progress["value"] == 0
    assert app._dtc_msg.get() == "Reading DTCs: DDE (1 of 4)"

    app._handle(ReadEvent("progress", text="Reading DTCs", done=4, total=4))
    assert app._dtc_progress["value"] == 4
    app._handle(ReadEvent("dtcs", modules=(ModuleDtcs(name="DDE", address=0x12),)))
    assert app._dtc_progress["value"] == 0
    assert app._dtc_msg.get() == "No stored DTCs."


def test_dtc_buttons_follow_busy_state_only_while_connected(app):
    import queue
    from obd_reader.reader import Poller

    app._poller = None
    app._set_dtc_busy(False)
    assert str(app._dtc_btn["state"]) == "disabled"
    assert str(app._clear_dtc_btn["state"]) == "disabled"

    app._poller = Poller("unused", queue.Queue())
    app._set_dtc_busy(False)
    assert str(app._dtc_btn["state"]) == "normal"
    assert str(app._clear_dtc_btn["state"]) == "normal"
    app._set_dtc_busy(True, "Clearing DTCs...")
    assert str(app._dtc_btn["state"]) == "disabled"
    assert str(app._clear_dtc_btn["state"]) == "disabled"
    app._set_dtc_busy(False)
    assert str(app._dtc_btn["state"]) == "normal"
    app._poller = None


@pytest.mark.parametrize("dark", [False, True])
def test_dtc_progress_bar_is_green_in_both_themes(app, dark):
    from obd_reader.theme import PROGRESS_COLOR, PROGRESS_STYLE

    app._dark_mode.set(dark)
    app._apply_theme()
    style = ttk.Style(app)
    assert str(app._dtc_progress.cget("style")) == PROGRESS_STYLE
    assert style.lookup(PROGRESS_STYLE, "background") == PROGRESS_COLOR


def test_turbo_range_buttons_send_each_graph_its_addresses(app: gui.ReaderApp, monkeypatch: pytest.MonkeyPatch):
    from obd_reader.turbo import ADDR_ACTUAL, ADDR_BPA_DUTY, ADDR_DUTY, ADDR_TARGET
    for address in (ADDR_TARGET, ADDR_ACTUAL, ADDR_DUTY, ADDR_BPA_DUTY):
        app._variables[address] = Variable(address=address, name=f"v{address:x}", unit="u", scale=1.0)
    asked: list[list[int]] = []
    monkeypatch.setattr(app, "_edit_graph_range", lambda addresses: asked.append(list(addresses)))
    for graph in app._turbo._graphs[:2]:
        graph._on_edit()
    assert asked == [[ADDR_TARGET, ADDR_ACTUAL], [ADDR_DUTY, ADDR_BPA_DUTY]]


def test_turbo_gap_range_dialog_saves_settings_and_updates_graph(app: gui.ReaderApp, monkeypatch: pytest.MonkeyPatch):
    from obd_reader.settings import load_settings
    from obd_reader.turbo import GAP_KEY

    class FakeDialog:
        def __init__(self, *_args, **_kwargs):
            self.result = (-10.0, 120.0)

    monkeypatch.setattr(gui, "RangeDialog", FakeDialog)
    monkeypatch.setattr(app, "wait_window", lambda _dialog: None)
    app._edit_turbo_range([GAP_KEY])
    assert (app._settings.gap_min, app._settings.gap_max) == (-10.0, 120.0)
    saved = load_settings(gui.SETTINGS_PATH)
    assert (saved.gap_min, saved.gap_max) == (-10.0, 120.0)
    gap_spec = app._turbo._graphs[2]._specs[0]
    assert (gap_spec.y_min, gap_spec.y_max) == (-10.0, 120.0)
