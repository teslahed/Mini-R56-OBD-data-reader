import tkinter as tk

import pytest

from obd_reader.turbo import (
    ACTUATOR_LAG_GOOD_S,
    ACTUATOR_LAG_INVESTIGATE_S,
    AIR_MASS_DEV_GOOD,
    AIR_MASS_DEV_INVESTIGATE,
    GAP_GOOD_HPA,
    GAP_INVESTIGATE_HPA,
    INTERCOOLER_DROP_GOOD_C,
    INTERCOOLER_DROP_LOW_C,
    MIN_STEADY_SAMPLES,
)
from obd_reader.turbo_guide import GUIDE_SECTIONS, TurboGuideDialog


@pytest.fixture
def root():
    try:
        window = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"no display available: {exc}")
    window.withdraw()
    yield window
    window.destroy()


def test_guide_text_uses_turbo_constants():
    text = " ".join(body for _heading, items in GUIDE_SECTIONS for _kind, body in items)
    assert f"at least {MIN_STEADY_SAMPLES} steady samples" in text
    assert f"Good ≤ {GAP_GOOD_HPA:.0f} hPa" in text
    assert f"Investigate above {GAP_INVESTIGATE_HPA:.0f} hPa" in text
    assert f"at least {INTERCOOLER_DROP_GOOD_C:.0f}°C" in text
    assert f"Below {INTERCOOLER_DROP_LOW_C:.0f}°C" in text
    assert f"Good ≤ {AIR_MASS_DEV_GOOD:.0f} mg/Hub" in text
    assert f"Borderline ≤ {AIR_MASS_DEV_INVESTIGATE:.0f} mg/Hub" in text
    assert f"within about {ACTUATOR_LAG_GOOD_S:.1f} s" in text
    assert f"above {ACTUATOR_LAG_INVESTIGATE_S:.1f} s" in text


def test_guide_dialog_shows_every_section(root):
    dialog = TurboGuideDialog(root)
    try:
        dialog.update_idletasks()
        text_widgets = [w for w in dialog.winfo_children()[0].winfo_children() if isinstance(w, tk.Text)]
        assert len(text_widgets) == 1
        shown = text_widgets[0].get("1.0", "end")
        for heading, _items in GUIDE_SECTIONS:
            assert heading in shown
        assert text_widgets[0].cget("state") == "disabled"
    finally:
        dialog.destroy()
