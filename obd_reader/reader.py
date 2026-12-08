"""Background poller: defines and reads watched RAM addresses through the DDE link."""

import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from .dde_link import CableError, DdeLink, NegativeResponse
from .ecu_info import InfoItem, read_ecu_info
from .dtc import ModuleDtcs, clear_dtcs, read_dtcs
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
    modules: tuple[ModuleDtcs, ...] = ()
    info: tuple[InfoItem, ...] = ()
    done: int = 0
    total: int = 0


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
        self._dtc_request: tuple[int, ...] | None = None
        self._clear_requested: tuple[int, ...] | None = None
        self._info_requested = False

    def set_watch(self, addresses: list[int]) -> None:
        with self._lock:
            self._watch = tuple(addresses)

    def request_dtcs(self, addresses: tuple[int, ...]) -> None:
        self._dtc_request = addresses

    def request_clear_dtcs(self, addresses: tuple[int, ...]) -> None:
        self._clear_requested = addresses

    def request_info(self) -> None:
        self._info_requested = True

    def stop(self) -> None:
        self._stop_requested.set()

    def run(self) -> None:
        try:
            with DdeLink(self._port) as link:
                link.request(bytes([START_COMMUNICATION]))
                self._events.put(ReadEvent("status", text="connected to DDE"))
                while not self._stop_requested.is_set():
                    addresses, self._dtc_request = self._dtc_request, None
                    if addresses is not None:
                        self._read_dtcs(link, addresses)
                        continue
                    if self._info_requested:
                        self._info_requested = False
                        self._events.put(ReadEvent("info", info=read_ecu_info(link)))
                        continue
                    addresses, self._clear_requested = self._clear_requested, None
                    if addresses is not None:
                        self._clear_dtcs(link, addresses)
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

    def _progress(self, label: str) -> Callable[[int, int, str], None]:
        def report(done: int, total: int, name: str) -> None:
            text = f"{label}: {name} ({done + 1} of {total})" if name else label
            self._events.put(ReadEvent("progress", text=text, done=done, total=total))
        return report

    def _read_dtcs(self, link: DdeLink, addresses: tuple[int, ...], label: str = "Reading DTCs") -> None:
        modules = read_dtcs(link, addresses, self._progress(label))
        self._events.put(ReadEvent("dtcs", modules=modules))

    def _clear_dtcs(self, link: DdeLink, addresses: tuple[int, ...]) -> None:
        failures = clear_dtcs(link, addresses, self._progress("Clearing DTCs"))
        if failures:
            self._events.put(ReadEvent("status", text="Clear DTCs failed: " + "; ".join(failures)))
        else:
            self._events.put(ReadEvent("status", text=f"DTCs cleared in {len(addresses)} module(s)"))
        self._read_dtcs(link, addresses, "Re-reading DTCs")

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
