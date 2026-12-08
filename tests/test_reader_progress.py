import queue

from obd_reader.dtc import DTC_MODULES
from obd_reader.reader import Poller


def test_progress_events_carry_module_name_and_counts():
    events: queue.Queue = queue.Queue()
    report = Poller("unused", events)._progress("Reading DTCs")
    report(0, 2, dict(DTC_MODULES)[0x12])
    report(2, 2, "")
    first = events.get_nowait()
    done = events.get_nowait()
    assert first.kind == "progress"
    assert first.text == "Reading DTCs: DDE (1 of 2)"
    assert (first.done, first.total) == (0, 2)
    assert done.text == "Reading DTCs"
    assert (done.done, done.total) == (2, 2)
