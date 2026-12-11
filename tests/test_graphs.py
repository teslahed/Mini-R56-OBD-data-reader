import tkinter as tk

from obd_reader import graphs
from obd_reader.graphs import GraphPanel, GraphSpec, combine_like_groups, separate_groups
from obd_reader.series import Series

RPM = GraphSpec(0x000C, "Engine RPM", "rpm", 0, 0.0, 6000.0)
TORQUE = GraphSpec(0x0004, "Engine torque", "%", 1, 0.0, 100.0)
TEMP = GraphSpec(0x0005, "Coolant", "deg C", 0, -40.0, 120.0)
RPM_2 = GraphSpec(0x000D, "Idle RPM", "rpm", 0, 0.0, 1000.0)
INTAKE = GraphSpec(0x0006, "Intake temp", "deg C", 0, -40.0, 120.0)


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


def test_time_bounds_is_the_visible_window_and_handles_short_history():
    assert graphs.time_bounds(100.0, 60.0) == (70.0, 130.0)
    assert graphs.time_bounds(100.0, None) == (0.0, 200.0)
    assert graphs.time_bounds(0.0, 60.0) == (-30.0, 30.0)
    assert graphs.time_bounds(0.0, None) == (-1.0, 1.0)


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


UNITS = {RPM.address: "rpm", RPM_2.address: "rpm", TORQUE.address: "%", TEMP.address: "deg C"}


def test_combine_keeps_any_number_of_units_on_one_graph():
    assert graphs.combine_groups([], [RPM.address, TORQUE.address, TEMP.address]) == [
        [RPM.address, TORQUE.address, TEMP.address]]


def test_combine_moves_selected_variables_off_existing_graphs():
    assert graphs.combine_groups([[TEMP.address, RPM.address]], [RPM.address, TEMP.address]) == [
        [RPM.address, TEMP.address]]


def test_combine_like_puts_each_unit_on_its_own_graph():
    assert graphs.combine_like_groups([], [RPM.address, TORQUE.address, RPM_2.address, TEMP.address], UNITS) == [
        [RPM.address, RPM_2.address], [TORQUE.address], [TEMP.address]]


def test_combine_like_moves_selected_variables_off_existing_graphs():
    assert graphs.combine_like_groups([[RPM.address, TORQUE.address]], [RPM.address, RPM_2.address], UNITS) == [
        [TORQUE.address], [RPM.address, RPM_2.address]]


def test_unit_ranges_gives_each_unit_its_own_fixed_range():
    assert graphs.unit_ranges([RPM, TORQUE, RPM_2]) == {"rpm": (0.0, 6000.0), "%": (0.0, 100.0)}


def test_two_unit_graph_draws_a_fixed_axis_label_for_each_unit():
    root = tk.Tk()
    try:
        graph = graphs.TimeGraph(root, 1, [RPM, TORQUE], on_zoom=lambda steps: None)
        graph.pack()
        root.update()
        graph.show(_source_with(RPM.address, [1000.0, 2000.0]), 1.0, 60.0)
        root.update()
        texts = [graph.itemcget(item, "text") for item in graph.find_all() if graph.type(item) == "text"]
        assert "6000" in texts and "0" in texts
        assert "100.0" in texts and "0.0" in texts
    finally:
        root.destroy()


def test_separate_splits_members_back_into_own_graphs():
    assert separate_groups([[1, 2, 3]], [1, 2]) == [[3], [1], [2]]


def test_selecting_variables_does_not_create_graphs_until_graph_is_pressed():
    root = tk.Tk()
    try:
        panel = GraphPanel(root, on_change=lambda: None, groups=[], window_s=60.0)
        panel.set_variables([RPM, RPM_2, TEMP])
        panel._list.selection_set(0)
        panel._list.selection_set(1)
        assert panel.groups == []
        assert panel._graphs == []
    finally:
        root.destroy()


def test_graph_separate_puts_each_selected_variable_on_its_own_graph():
    root = tk.Tk()
    try:
        panel = GraphPanel(root, on_change=lambda: None, groups=[], window_s=60.0)
        panel.set_variables([RPM, RPM_2, TEMP])
        panel._list.selection_set(0)
        panel._list.selection_set(1)
        panel._apply_layout("separate")
        assert panel.groups == [[RPM.address], [RPM_2.address]]
        assert len(panel._graphs) == 2
    finally:
        root.destroy()


def test_graph_combine_puts_selected_same_unit_variables_on_one_graph():
    root = tk.Tk()
    try:
        panel = GraphPanel(root, on_change=lambda: None, groups=[], window_s=60.0)
        panel.set_variables([RPM, RPM_2, TEMP])
        panel._list.selection_set(0)
        panel._list.selection_set(1)
        panel._apply_layout("all")
        assert panel.groups == [[RPM.address, RPM_2.address]]
        assert [spec.address for spec in panel._built[0]] == [RPM.address, RPM_2.address]
        assert len(panel._graphs) == 1
    finally:
        root.destroy()


def test_two_combined_graphs_can_coexist_with_different_variable_sets():
    root = tk.Tk()
    try:
        panel = GraphPanel(root, on_change=lambda: None, groups=[], window_s=60.0)
        panel.set_variables([RPM, RPM_2, TEMP, INTAKE])
        panel._list.selection_set(0)
        panel._list.selection_set(1)
        panel._apply_layout("all")
        panel._list.selection_clear(0, tk.END)
        panel._list.selection_set(2)
        panel._list.selection_set(3)
        panel._apply_layout("all")
        assert panel.groups == [[RPM.address, RPM_2.address], [TEMP.address, INTAKE.address]]
    finally:
        root.destroy()


def test_regraphing_moves_a_variable_onto_the_new_graph():
    root = tk.Tk()
    try:
        panel = GraphPanel(root, on_change=lambda: None, groups=[[RPM.address], [RPM_2.address]], window_s=60.0)
        panel.set_variables([RPM, RPM_2, TEMP])
        panel._list.selection_set(0)
        panel._list.selection_set(1)
        panel._apply_layout("all")
        assert panel.groups == [[RPM.address, RPM_2.address]]
    finally:
        root.destroy()


def test_ungraph_removes_selected_variables_from_their_graph():
    root = tk.Tk()
    try:
        panel = GraphPanel(root, on_change=lambda: None, groups=[[RPM.address, RPM_2.address], [TEMP.address]],
                           window_s=60.0)
        panel.set_variables([RPM, RPM_2, TEMP])
        panel._list.selection_clear(0, tk.END)
        panel._list.selection_set(0)
        panel._ungraph()
        assert panel.groups == [[RPM_2.address], [TEMP.address]]
        assert len(panel._graphs) == 2
    finally:
        root.destroy()


def test_panel_combine_of_mixed_units_shares_one_graph():
    root = tk.Tk()
    try:
        panel = GraphPanel(root, on_change=lambda: None, groups=[], window_s=60.0)
        panel.set_variables([RPM, RPM_2, TORQUE, TEMP])
        for i in range(4):
            panel._list.selection_set(i)
        panel._apply_layout("all")
        assert panel.groups == [[RPM.address, RPM_2.address, TORQUE.address, TEMP.address]]
        assert len(panel._graphs) == 1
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


def test_list_marks_show_which_variables_are_graphed():
    root = tk.Tk()
    try:
        panel = GraphPanel(root, on_change=lambda: None, groups=[[RPM.address]], window_s=60.0)
        panel.set_variables([RPM, RPM_2, TEMP])
        labels = list(panel._list.get(0, tk.END))
        assert labels[0].startswith(f"{graphs.GRAPHED_MARK} #1")
        assert labels[1].startswith(graphs.UNGRAPHED_MARK)
        assert labels[2].startswith(graphs.UNGRAPHED_MARK)
        panel._list.selection_clear(0, tk.END)
        panel._list.selection_set(1)
        panel._apply_layout("separate")
        labels = list(panel._list.get(0, tk.END))
        assert labels[0].startswith(f"{graphs.GRAPHED_MARK} #1")
        assert labels[1].startswith(f"{graphs.GRAPHED_MARK} #2")
        assert labels[2].startswith(graphs.UNGRAPHED_MARK)
        assert list(panel._list.curselection()) == [1]
        panel._ungraph()
        labels = list(panel._list.get(0, tk.END))
        assert labels[0].startswith(f"{graphs.GRAPHED_MARK} #1")
        assert labels[1].startswith(graphs.UNGRAPHED_MARK)
    finally:
        root.destroy()


def test_all_and_none_select_or_clear_every_variable_in_the_list():
    root = tk.Tk()
    try:
        panel = graphs.GraphPanel(root, on_change=lambda: None, groups=[], window_s=60.0)
        panel.pack()
        panel.set_variables([RPM, TORQUE, TEMP])
        root.update()
        panel._list.selection_set(1)
        panel._set_all_selected(True)
        assert list(panel._list.curselection()) == [0, 1, 2]
        assert not panel._select_all.get() and not panel._select_none.get()
        panel._set_all_selected(False)
        assert list(panel._list.curselection()) == []
    finally:
        root.destroy()


def test_panel_combine_like_gives_each_unit_its_own_graph():
    root = tk.Tk()
    try:
        panel = GraphPanel(root, on_change=lambda: None, groups=[], window_s=60.0)
        panel.set_variables([RPM, RPM_2, TORQUE, TEMP])
        for i in range(4):
            panel._list.selection_set(i)
        panel._apply_layout("like")
        assert panel.groups == [[RPM.address, RPM_2.address], [TORQUE.address], [TEMP.address]]
        assert len(panel._graphs) == 3
    finally:
        root.destroy()


def test_time_at_inverts_window_mapping():
    left, right = 40.0, 440.0
    assert graphs.time_at(left, left, right, 100.0, 30.0) == 85.0
    assert graphs.time_at(right, left, right, 100.0, 30.0) == 115.0
    assert graphs.time_at(240.0, left, right, 100.0, 30.0) == 100.0
    assert graphs.time_at(240.0, left, right, 100.0, None) == 100.0
