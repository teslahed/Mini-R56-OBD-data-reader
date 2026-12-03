"""Background poller: defines and reads watched RAM addresses through the DDE link."""

import queue
import threading
import time
from dataclasses import dataclass

from .dde_link import CableError, DdeLink, NegativeResponse
from .dtc import DtcRecord, read_dtcs
from .kwp2000 import (
    DYNAMIC_LIST_ID,
    READ_DATA_BY_LOCAL_ID,
    START_COMMUNICATION,
    dynamic_define_request,
)

POSITIVE_DEFINE = bytes([0x6C, DYNAMIC_LIST_ID])
POSITIVE_READ = bytes([0x61, DYNAMIC_LIST_ID])
IDLE_SLEEP_S = 0.2


@dataclass(frozen=True)
class ReadEvent:
    kind: str
    address: int | None = None
    raw: bytes = b""
    text: str = ""
    dtcs: tuple[DtcRecord, ...] = ()


def read_address(link: DdeLink, address: int) -> bytes:
    defined = link.request(dynamic_define_request(address))
    if defined[:2] != POSITIVE_DEFINE:
        raise CableError(f"unexpected define reply {defined.hex(' ')}")
    data = link.request(bytes([READ_DATA_BY_LOCAL_ID, DYNAMIC_LIST_ID]))
    if data[:2] != POSITIVE_READ:
        raise CableError(f"unexpected read reply {data.hex(' ')}")
    return data[2:]


class Poller(threading.Thread):
    def __init__(self, port: str, events: "queue.Queue[ReadEvent]") -> None:
        super().__init__(daemon=True)
        self._port = port
        self._events = events
        self._watch: tuple[int, ...] = ()
        self._lock = threading.Lock()
        self._stop_requested = threading.Event()
        self._dtc_requested = threading.Event()

    def set_watch(self, addresses: list[int]) -> None:
        with self._lock:
            self._watch = tuple(addresses)

    def request_dtcs(self) -> None:
        self._dtc_requested.set()

    def stop(self) -> None:
        self._stop_requested.set()

    def run(self) -> None:
        try:
            with DdeLink(self._port) as link:
                link.request(bytes([START_COMMUNICATION]))
                self._events.put(ReadEvent("status", text="connected to DDE"))
                while not self._stop_requested.is_set():
                    if self._dtc_requested.is_set():
                        self._dtc_requested.clear()
                        self._read_dtcs(link)
                        continue
                    with self._lock:
                        watch = self._watch
                    if not watch:
                        time.sleep(IDLE_SLEEP_S)
                        continue
                    self._run_cycle(link, watch)
        except (CableError, OSError) as exc:
            self._events.put(ReadEvent("fatal", text=str(exc)))
        finally:
            self._events.put(ReadEvent("closed"))

    def _read_dtcs(self, link: DdeLink) -> None:
        try:
            records = read_dtcs(link)
        except (NegativeResponse, ValueError) as exc:
            self._events.put(ReadEvent("dtc_error", text=str(exc)))
            return
        self._events.put(ReadEvent("dtcs", dtcs=tuple(records)))

    def _run_cycle(self, link: DdeLink, watch: tuple[int, ...]) -> None:
        started = time.monotonic()
        for address in watch:
            if self._stop_requested.is_set():
                return
            try:
                raw = read_address(link, address)
            except NegativeResponse as exc:
                self._events.put(ReadEvent("refused", address=address, text=str(exc)))
                continue
            self._events.put(ReadEvent("value", address=address, raw=raw))
        self._events.put(ReadEvent("cycle", text=f"{time.monotonic() - started:.1f}"))
