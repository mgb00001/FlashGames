"""Feature 4's screen: rip, list and burn disc images.

The burner half is hidden entirely when ``/proc/sys/dev/cdrom/info`` says the drive
cannot write (plan section 6.3) — a Burn button that always fails is worse than no
Burn button.
"""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk  # noqa: E402

from flashgames.imaging.burn import BurnCapability, drive_capability  # noqa: E402
from flashgames.imaging.rip import RipResult  # noqa: E402
from flashgames.library.catalog import Catalog  # noqa: E402
from flashgames.ui.tasks import progress_bridge, run_async  # noqa: E402
from flashgames.ui.widgets import ProgressCard  # noqa: E402

__all__ = ["VaultPage"]


class VaultPage(Gtk.Box):
    def __init__(
        self, catalog: Catalog, *, capability: BurnCapability | None = None
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.set_margin_top(18)
        self.set_margin_bottom(18)
        self.set_margin_start(18)
        self.set_margin_end(18)

        self.catalog = catalog
        self.capability = capability if capability is not None else drive_capability()

        intro = Gtk.Label(
            label=(
                "Copy a disc to your hard drive so you can play it without the disc "
                "in the drive — and so a scratched disc doesn't become unplayable."
            ),
            wrap=True,
            xalign=0,
        )
        self.append(intro)

        self._card = ProgressCard("Disc Vault")
        self._card.set_visible(False)
        self.append(self._card)

        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._rip = Gtk.Button(label="Copy the disc in the drive")
        self._rip.add_css_class("suggested-action")
        self._rip.connect("clicked", lambda _b: self.rip_disc())
        buttons.append(self._rip)

        capability_note = Gtk.Label(label=self.capability.describe(), xalign=0)
        capability_note.add_css_class("dim")
        buttons.append(capability_note)
        self.append(buttons)

        self._group = Adw.PreferencesGroup(title="Your disc images")
        # See healthcheck.py for why these are tracked rather than walked.
        self._rows: list[Gtk.Widget] = []
        scroller = Gtk.ScrolledWindow(vexpand=True)
        scroller.set_child(self._group)
        self.append(scroller)

        self.refresh()

    def refresh(self) -> None:
        from pathlib import Path

        for row in self._rows:
            self._group.remove(row)
        self._rows = []

        images = self.catalog.list_images()
        if not images:
            empty = Adw.ActionRow(
                title="Nothing here yet",
                subtitle="Copies you make will be listed here.",
            )
            self._group.add(empty)
            self._rows.append(empty)
            return

        for row in images:
            size_mb = (row["size_bytes"] or 0) / 1_000_000
            errors = row["rip_errors"] or 0
            quality = "perfect copy" if errors == 0 else f"{errors} unreadable area(s)"
            entry = Adw.ActionRow(
                title=Path(row["path"]).name,
                subtitle=f"{size_mb:,.0f} MB — {quality}",
            )
            if self.capability.can_burn:
                burn = Gtk.Button(label="Burn to a blank disc")
                burn.set_valign(Gtk.Align.CENTER)
                path = row["path"]
                burn.connect("clicked", lambda _b, p=path: self.burn(p))
                entry.add_suffix(burn)
            self._group.add(entry)
            self._rows.append(entry)

    def rip_disc(self, device: str = "/dev/sr0") -> None:
        from pathlib import Path

        from flashgames.core.paths import paths
        from flashgames.disc.mount import current_mount_point

        resolved = paths()
        resolved.ensure_dirs()
        mount_point = current_mount_point(device)
        name = mount_point.name if mount_point else "disc"
        output = resolved.isos / f"{name}.iso"

        self._card.set_visible(True)
        self._card.set_progress(0, "Getting ready to copy…")
        self._rip.set_sensitive(False)

        bridge = progress_bridge(self._card.set_progress)

        async def go() -> RipResult:
            from flashgames.imaging.rip import rip_disc

            return await rip_disc(device, Path(output), on_progress=bridge)

        run_async(go, on_done=self._ripped, on_error=self._rip_failed)

    def _ripped(self, result: RipResult) -> None:
        self._rip.set_sensitive(True)
        self._card.finish(result.describe())
        if result.ok:
            self.catalog.record_image(
                path=result.image,
                sha256=result.sha256,
                size_bytes=result.size_bytes,
                rip_errors=result.bad_areas,
                map_path=result.map_file,
            )
            self.refresh()

    def _rip_failed(self, exc: Exception) -> None:
        self._rip.set_sensitive(True)
        self._card.finish("The copy didn't finish. The details are in the log file.")

    def burn(self, image_path: str) -> None:
        from pathlib import Path

        self._card.set_visible(True)
        self._card.set_progress(0, "Burning…")
        bridge = progress_bridge(self._card.set_progress)

        async def go() -> object:
            from flashgames.imaging.burn import burn_image

            return await burn_image(
                "/dev/sr0",
                Path(image_path),
                on_progress=bridge,
                capability=self.capability,
            )

        run_async(go, on_done=lambda r: self._card.finish(getattr(r, "message", "")))
