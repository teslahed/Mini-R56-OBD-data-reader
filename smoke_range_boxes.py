"""Throwaway smoke test: app launches, gauges/graphs render with clickable range boxes."""
import tempfile
from pathlib import Path

from obd_reader import gui
import tkinter as tk

tmp = Path(tempfile.mkdtemp())
gui.SETTINGS_PATH = tmp / "settings.json"  # keep the user's real settings.json untouched

app = gui.ReaderApp()
app._notebook.select(2)  # Graphs tab, so the canvases get mapped and sized
app.update()

gauges = list(app._gauges.values())
assert gauges, "no gauges were built"
gauge_items = sum(len(g.find_withtag("rangebox")) for g in gauges)
assert gauge_items >= 2 * len(gauges), f"range boxes missing on gauges ({gauge_items} items)"

graphs = list(app._graphs._graphs)
if not graphs:
    # Graphs are built from the tab's variable list; select everything like a user would.
    app._graphs._list.selection_set(0, tk.END)
    app._graphs._set_mode(False)
    app._graphs._graph()
    app.update()
graphs = list(app._graphs._graphs)
assert graphs, "no graphs were built even after selecting variables"
graph_items = sum(len(g.find_withtag("rangebox")) for g in graphs)
assert graph_items >= 2 * len(graphs), f"range boxes missing on graphs ({graph_items} items)"

for g in gauges:
    assert "rangebox" in g.gettags(g.find_withtag("rangebox")[0])
app.update()
app.destroy()
print(f"OK: {len(gauges)} gauges, {len(graphs)} graphs, all range boxes drawn")
