"""Noticing that a disc has been put in the drive.

Plan section 5.4. udisks2 announces media changes on the system bus, so the app can
react the moment a disc is inserted rather than polling a device node.

Two things make this fiddly in practice, and both are handled here rather than in
the UI:

* **Drives report twice.** A drive spinning up emits ``MediaAvailable`` more than
  once, and a naive handler scans the same disc two or three times. Every event goes
  through :class:`Debouncer` first.
* **D-Bus is not always there.** Inside a container, on a stripped-down session, or
  when udisks2 is not running, there are no signals at all. :class:`PollingWatcher`
  is the documented fallback — and it only polls while the window is focused,
  because polling a 2012 laptop's optical drive on battery is rude.

The debounce and dispatch logic is deliberately free of any ``gi`` import so it can
be tested without a session bus; only :class:`UDisksWatcher` touches D-Bus.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from flashgames.core.log import get_logger

__all__ = [
    "DEBOUNCE_SECONDS",
    "Debouncer",
    "DiscEvent",
    "PollingWatcher",
    "UDisksWatcher",
    "Watcher",
]

log = get_logger(__name__)

#: Plan section 5.4 step 1. Long enough to cover a drive's double-report, short
#: enough that the user does not notice a delay.
DEBOUNCE_SECONDS = 1.5

POLL_SECONDS = 2.0


@dataclass(frozen=True, slots=True)
class DiscEvent:
    """A disc arrived in, or left, a drive."""

    device: str
    present: bool
    label: str | None = None

    @property
    def inserted(self) -> bool:
        return self.present


EventSink = Callable[[DiscEvent], None]


class Debouncer:
    """Collapses repeated events for the same device inside a time window."""

    def __init__(
        self,
        window: float = DEBOUNCE_SECONDS,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.window = window
        self._clock = clock
        self._last: dict[tuple[str, bool], float] = {}

    def should_fire(self, event: DiscEvent) -> bool:
        """Whether this event is new enough to act on.

        Keyed on (device, present) so an insert immediately following an eject is
        still reported — only a repeat of the *same* transition is suppressed.
        """
        key = (event.device, event.present)
        now = self._clock()
        previous = self._last.get(key)
        if previous is not None and (now - previous) < self.window:
            log.debug("debounced %s", event)
            return False
        self._last[key] = now
        # An opposite transition invalidates the memory of this one.
        self._last.pop((event.device, not event.present), None)
        return True

    def reset(self) -> None:
        self._last.clear()


class Watcher(Protocol):
    """What the UI needs from a watcher, whichever backend provides it."""

    def start(self) -> None: ...

    def stop(self) -> None: ...

    @property
    def running(self) -> bool: ...


@dataclass
class _WatcherBase:
    on_event: EventSink
    debouncer: Debouncer = field(default_factory=Debouncer)
    _running: bool = False

    @property
    def running(self) -> bool:
        return self._running

    def dispatch(self, event: DiscEvent) -> None:
        """Filter through the debouncer, then hand the event on."""
        if not self.debouncer.should_fire(event):
            return
        try:
            self.on_event(event)
        except Exception:
            # A crashing handler must not take down the watcher, and by extension
            # the app: a missed disc-insert animation is not worth a dead UI.
            log.exception("disc event handler failed for %s", event.device)


class UDisksWatcher(_WatcherBase):
    """Listens to udisks2 on the system bus.

    Subscribes to ``InterfacesAdded`` (a disc appearing as a new block device) and
    ``PropertiesChanged`` (``MediaAvailable`` flipping on an existing drive). Both
    are needed: which one fires depends on the drive and the kernel.
    """

    def __init__(self, on_event: EventSink, **kwargs: Any) -> None:
        super().__init__(on_event=on_event, **kwargs)
        self._bus: Any = None
        self._subscriptions: list[int] = []

    def start(self) -> None:
        if self._running:
            return
        try:
            import gi

            gi.require_version("Gio", "2.0")
            from gi.repository import Gio
        except (ImportError, ValueError) as exc:
            msg = f"D-Bus bindings unavailable: {exc}"
            raise RuntimeError(msg) from exc

        try:
            self._bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        except Exception as exc:
            msg = f"could not connect to the system bus: {exc}"
            raise RuntimeError(msg) from exc

        self._subscriptions = [
            self._bus.signal_subscribe(
                "org.freedesktop.UDisks2",
                "org.freedesktop.DBus.ObjectManager",
                "InterfacesAdded",
                None,
                None,
                0,
                self._on_interfaces_added,
            ),
            self._bus.signal_subscribe(
                "org.freedesktop.UDisks2",
                "org.freedesktop.DBus.Properties",
                "PropertiesChanged",
                None,
                None,
                0,
                self._on_properties_changed,
            ),
        ]
        self._running = True
        log.info("watching udisks2 for disc insertions")

    def stop(self) -> None:
        if self._bus is not None:
            for subscription in self._subscriptions:
                self._bus.signal_unsubscribe(subscription)
        self._subscriptions = []
        self._bus = None
        self._running = False

    # -- signal handlers ---------------------------------------------------- #

    def _on_interfaces_added(
        self,
        _connection: Any,
        _sender: str,
        _path: str,
        _interface: str,
        _signal: str,
        parameters: Any,
    ) -> None:
        try:
            object_path, interfaces = parameters.unpack()
        except Exception:
            return
        block = interfaces.get("org.freedesktop.UDisks2.Block")
        if not block:
            return
        device = _decode_device(block.get("Device"))
        if device and _is_optical(device):
            self.dispatch(
                DiscEvent(device=device, present=True, label=block.get("IdLabel"))
            )
        _ = object_path

    def _on_properties_changed(
        self,
        _connection: Any,
        _sender: str,
        object_path: str,
        _interface: str,
        _signal: str,
        parameters: Any,
    ) -> None:
        try:
            interface, changed, _invalidated = parameters.unpack()
        except Exception:
            return
        if interface != "org.freedesktop.UDisks2.Drive":
            return
        if "MediaAvailable" not in changed:
            return
        present = bool(changed["MediaAvailable"])
        device = _device_for_drive(object_path)
        if device is None:
            return
        self.dispatch(DiscEvent(device=device, present=present))


def _decode_device(raw: Any) -> str | None:
    """udisks2 reports Device as a NUL-terminated byte array."""
    if raw is None:
        return None
    if isinstance(raw, bytes):
        return raw.rstrip(b"\x00").decode("utf-8", "replace")
    if isinstance(raw, list | tuple):
        return bytes(b for b in raw if b).decode("utf-8", "replace")
    return str(raw)


def _is_optical(device: str) -> bool:
    return Path(device).name.startswith("sr")


def _device_for_drive(object_path: str) -> str | None:
    """Best-effort mapping from a udisks2 Drive object path to a /dev node.

    Only one optical drive is present on the vast majority of machines, so falling
    back to the first ``/dev/sr*`` is right far more often than it is wrong, and a
    wrong guess costs a redundant scan rather than anything harmful.
    """
    from flashgames.disc.mount import optical_devices

    devices = optical_devices()
    if not devices:
        return None
    tail = object_path.rsplit("/", 1)[-1]
    for device in devices:
        if Path(device).name in tail:
            return device
    return devices[0]


class PollingWatcher(_WatcherBase):
    """The fallback: check the drives on a timer.

    Only meant to run while the window is focused. :meth:`poll` is a single check so
    the UI can drive it from its own main-loop timer and stop calling when the
    window loses focus, rather than this module owning a thread.
    """

    def __init__(
        self,
        on_event: EventSink,
        *,
        interval: float = POLL_SECONDS,
        **kwargs: Any,
    ) -> None:
        super().__init__(on_event=on_event, **kwargs)
        self.interval = interval
        self._seen: dict[str, bool] = {}

    def start(self) -> None:
        self._running = True

    def stop(self) -> None:
        self._running = False

    def poll(self, devices: Sequence[str] | None = None) -> list[DiscEvent]:
        """One pass. Returns the events it dispatched, for tests and logging."""
        from flashgames.disc.mount import optical_devices

        targets = list(devices) if devices is not None else optical_devices()
        fired: list[DiscEvent] = []
        for device in targets:
            present = _media_present(device)
            if self._seen.get(device) == present:
                continue
            self._seen[device] = present
            event = DiscEvent(device=device, present=present)
            before = len(fired)
            if self.debouncer.should_fire(event):
                fired.append(event)
            if len(fired) > before:
                try:
                    self.on_event(event)
                except Exception:
                    log.exception("disc event handler failed for %s", device)
        return fired


def _media_present(device: str) -> bool:
    """Whether a disc is loaded, judged by the device reporting a non-zero size.

    An empty drive reports size 0, which is the cheapest reliable test that does not
    require opening the device (opening it makes some drives spin up).
    """
    name = Path(device).name
    size_file = Path("/sys/class/block") / name / "size"
    try:
        return int(size_file.read_text(encoding="utf-8").strip()) > 0
    except (OSError, ValueError):
        return False


def make_watcher(on_event: EventSink) -> Watcher:
    """A udisks2 watcher when the bus is available, else the polling fallback."""
    watcher: Watcher = UDisksWatcher(on_event)
    try:
        watcher.start()
    except RuntimeError as exc:
        log.warning("falling back to polling for disc insertion: %s", exc)
        watcher = PollingWatcher(on_event)
        watcher.start()
    return watcher
