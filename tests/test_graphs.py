import tkinter as tk

from obd_reader import graphs
from obd_reader.graphs import GraphPanel, GraphSpec, combine_groups, same_unit, separate_groups, sync_groups
from obd_reader.series import Series

RPM = GraphSpec(0x000C, "Engine RPM", "rpm", 0, 0.0, 6000.0)
TORQUE = GraphSpec(0x0004, "Engine torque", "%", 1, 0.0, 100.0)
TEMP = GraphSpec(0x0005, "Coolant", "deg C", 0, -40.0, 120.0)
RPM_2 = GraphSpec(0x000D, "Idle RPM", "rpm", 0, 0.0, 1000.0)


def test_fixed_axis_uses_variable_range_regardless_of_data():
    assert graphs.fixed_axis([RPM]) == (0.0, 6000.0)


def test_fixed_axis_of_combined_graph_spans_all_variables():
    assert graphs.fixed_axis([RPM, RPM_2]) == (0.0, 6000.0)


def test_fixed_axis_widens_a_degenerate_range():
    flat = GraphSpec(0x0001, "Flat", "x", 0, 5.0, 5.0)
    assert graphs.fixed_axis([flat]) == (5.0, 6.0)


AUTO_RPM = GraphSpec(0x000C, "Engine RPM", "rpm", 0, None, None)


def _source_with(address: int, values: list[float]) -> callable:
    series = Series()
    for index, value in enumerate(values):
        series.append(float(index), value)
    return lambda a: series if a == address else None


def test_resolve_specs_scales_auto_range_to_data():
    resolved = graphs.resolve_specs([AUTO_RPM], _source_with(0x000C, [740.0, 2651.0]))
    low, high = graphs.fixed_axis(resolved)
    assert low < 740.0 and high > 2651.0


def test_resolve_specs_keeps_explicit_range():
    resolved = graphs.resolve_specs([RPM], _source_with(0x000C, [740.0, 2651.0]))
    assert graphs.fixed_axis(resolved) == (0.0, 6000.0)


def test_resolve_specs_uses_fallback_without_data():
    resolved = graphs.resolve_specs([AUTO_RPM], lambda a: None)
    assert graphs.fixed_axis(resolved) == (0.0, 100.0)


def test_resolve_specs_widens_flat_data():
    resolved = graphs.resolve_specs([AUTO_RPM], _source_with(0x000C, [760.0, 760.0]))
    low, high = graphs.fixed_axis(resolved)
    assert high > low


def test_resolve_specs_covers_negative_values():
    resolved = graphs.resolve_specs([AUTO_RPM], _source_with(0x000C, [-358.9, 2102.6]))
    low, high = graphs.fixed_axis(resolved)
    assert low < -358.9 and high > 2102.6


def test_zoom_uses_5s_steps_up_to_1_min_then_30s_steps():
    assert graphs.zoom_span(60.0, -1) == 55.0
    assert graphs.zoom_span(5.0, -1) == 5.0
    assert graphs.zoom_span(60.0, 1) == 90.0
    assert graphs.zoom_span(90.0, 1) == 120.0
    assert graphs.zoom_span(900.0, 1) is None
    assert graphs.zoom_span(None, 1) is None
    assert graphs.zoom_span(None, -1) == 900.0
    assert graphs.zoom_span(900.0, -1) == 870.0


def test_window_labels_read_naturally():
    assert graphs.window_label(5.0) == "5 s"
    assert graphs.window_label(55.0) == "55 s"
    assert graphs.window_label(90.0) == "1.5 min"
    assert graphs.window_label(60.0) == "1 min"
    assert graphs.window_label(120.0) == "2 min"
    assert graphs.window_label(None) == "All"


def test_panel_zoom_buttons_update_window_and_combobox():
    root = tk.Tk()
    try:
        panel = GraphPanel(root, on_change=lambda: None, groups=[], window_s=60.0)
        panel.set_variables([RPM])
        panel._zoom(-1)
        assert panel.window_s == 55.0
        assert panel._window_var.get() == "55 s"
        panel._zoom(1)
        panel._zoom(1)
        assert panel.window_s == 90.0
        assert panel._window_var.get() == "1.5 min"
    finally:
        root.destroy()


def test_same_unit_accepts_matching_units_and_rejects_mixed():
    assert same_unit([RPM, RPM_2])
    assert not same_unit([RPM, TORQUE])


def test_split_mixed_units_separates_units_and_keeps_same_unit_groups():
    units = {RPM.address: "rpm", RPM_2.address: "rpm", TORQUE.address: "%"}
    groups = [[RPM.address, TORQUE.address], [RPM.address, RPM_2.address]]
    assert graphs.split_mixed_units(groups, units) == [
        [RPM.address], [TORQUE.address], [RPM.address, RPM_2.address]]


def test_split_mixed_units_keeps_hidden_addresses():
    units = {RPM.address: "rpm", TORQUE.address: "%"}
    assert graphs.split_mixed_units([[0x9999, RPM.address, TORQUE.address]], units) == [
        [RPM.address, 0x9999], [TORQUE.address]]


def test_sync_gives_new_selections_their_own_graph():
    assert sync_groups([], [1, 2]) == [[1], [2]]


def test_sync_keeps_combined_group_and_drops_deselected_members():
    assert sync_groups([[1, 2, 3]], [1, 3]) == [[1, 3]]


def test_sync_removes_group_when_all_members_deselected():
    assert sync_groups([[1, 2], [3]], [3]) == [[3]]


def test_combine_merges_addresses_into_one_group():
    assert combine_groups([[1], [2], [3]], [1, 2]) == [[3], [1, 2]]


def test_combine_ignores_a_single_variable():
    assert combine_groups([[1], [2]], [1]) == [[1], [2]]


def test_separate_splits_members_back_into_own_graphs():
    assert separate_groups([[1, 2, 3]], [1, 2]) == [[3], [1], [2]]


def test_panel_default_is_one_graph_per_variable_and_combine_merges_them():
    root = tk.Tk()
    try:
        panel = GraphPanel(root, on_change=lambda: None, groups=[], window_s=60.0)
        panel.set_variables([RPM, RPM_2, TEMP])
        panel._list.selection_set(0)
        panel._list.selection_set(1)
        panel._selection_changed()
        assert panel.groups == [[RPM.address], [RPM_2.address]]
        assert len(panel._graphs) == 2

        panel._combine()
        assert panel.groups == [[RPM.address, RPM_2.address]]
        assert [spec.address for spec in panel._built[0]] == [RPM.address, RPM_2.address]
        assert len(panel._graphs) == 1

        series = Series()
        series.append(0.0, 10.0)
        series.append(1.0, 20.0)
        panel.draw(lambda address: series, 1.0)

        panel._separate()
        assert panel.groups == [[RPM.address], [RPM_2.address]]
        assert len(panel._graphs) == 2
    finally:
        root.destroy()


def test_panel_refuses_to_combine_mixed_units(monkeypatch):
    messages = []
    monkeypatch.setattr(graphs.messagebox, "showinfo", lambda *a, **k: messages.append(a))
    root = tk.Tk()
    try:
        panel = GraphPanel(root, on_change=lambda: None, groups=[], window_s=60.0)
        panel.set_variables([RPM, TEMP])
        panel._list.selection_set(0)
        panel._list.selection_set(1)
        panel._selection_changed()
        panel._combine()
        assert panel.groups == [[RPM.address], [TEMP.address]]
        assert len(messages) == 1
    finally:
        root.destroy()


def test_panel_restores_saved_groups_on_startup():
    root = tk.Tk()
    try:
        panel = GraphPanel(root, on_change=lambda: None, groups=[[RPM.address, RPM_2.address]], window_s=60.0)
        panel.set_variables([RPM, RPM_2, TEMP])
        assert len(panel._graphs) == 1
        assert [spec.address for spec in panel._built[0]] == [RPM.address, RPM_2.address]
        assert panel._list.curselection() == (0, 1)
    finally:
        root.destroy()
