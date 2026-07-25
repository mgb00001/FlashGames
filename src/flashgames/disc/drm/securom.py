"""SecuROM (Sony DADC).

Identified by the CMS/SINTF loader DLLs and by its own PE sections. Later versions
(7.x and up, roughly 2006 onward) add a kernel driver and ring-0 checks; earlier
ones sometimes run under Wine once the right runtimes are present, which is why
this is not unconditionally hopeless.
"""

from __future__ import annotations

from flashgames.disc.drm.base import Detector

__all__ = ["DETECTOR"]

DETECTOR = Detector(
    scheme="securom",
    display_name="SecuROM",
    artefacts=(
        "cms16.dll",
        "cms_95.dll",
        "cms_nt.dll",
        "sintf16.dll",
        "sintf32.dll",
        "sintfnt.dll",
        "securom.dll",
        "paul.dll",
        "paul.txt",
    ),
    sections=(".cms_t", ".cms_d", ".securom", ".sforce"),
    # SecuROM's other well-known marker, "AddD", is deliberately absent: it is a
    # prefix of the ordinary exported symbol "AddDevice" and false-positives on
    # anything that imports a driver API.
    signatures={
        "securom-name": b"SecuROM",
        "securom-sintf": b"SINTF",
    },
    needs_kernel_driver=False,
    explanation=(
        "This disc uses SecuROM copy protection. SecuROM checks the physical shape "
        "of the disc in ways Wine can't fully reproduce, so it often refuses to "
        "start even with the original disc in the drive. Later versions also need a "
        "Windows driver that Wine doesn't have. Check whether the publisher released "
        "a patch; otherwise a Windows XP virtual machine is the reliable route."
    ),
    docs_url="https://wiki.winehq.org/Copy_Protection",
)
