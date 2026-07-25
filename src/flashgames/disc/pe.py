"""A small, self-contained PE reader.

DRM detection needs four things from a Windows executable: its section names, the
DLLs it imports, which section the entry point lives in, and how much data sits
after the last section (the overlay). All four are a couple of hundred lines of
header parsing, so this module reads them directly rather than taking a
dependency — which also means DRM detection is testable against synthetic
fixtures on any platform, with nothing to vendor.

``pefile`` is still an optional extra, used later for icon extraction (plan 5.3),
where the resource tree genuinely warrants a library.
"""

from __future__ import annotations

import struct
from collections.abc import Mapping
from pathlib import Path

from flashgames.core.log import get_logger
from flashgames.core.models import PeInfo

__all__ = ["MACHINES", "read_pe", "scan_signatures"]

log = get_logger(__name__)

MACHINES: dict[int, str] = {
    0x014C: "i386",
    0x0166: "r4000",
    0x01C0: "arm",
    0x01C4: "armnt",
    0x0200: "ia64",
    0x8664: "amd64",
    0xAA64: "arm64",
}

_MAGIC_PE32 = 0x10B
_MAGIC_PE32_PLUS = 0x20B

# How much of a large file to search for marker strings. Protection stubs put
# their markers in the first megabytes; a 700 MB video blob has nothing for us.
_HEAD_SCAN = 4 * 1024 * 1024
_TAIL_SCAN = 1 * 1024 * 1024
_FULL_SCAN_LIMIT = 16 * 1024 * 1024


def _read(path: Path, size: int) -> bytes:
    with path.open("rb") as handle:
        return handle.read(size)


def scan_signatures(path: Path, needles: Mapping[str, bytes]) -> tuple[str, ...]:
    """Labels of every byte pattern in ``needles`` found in the file.

    Large files are sampled (head + tail) rather than read whole — see the module
    docstring for why that is sufficient.
    """
    if not needles:
        return ()
    try:
        size = path.stat().st_size
        with path.open("rb") as handle:
            if size <= _FULL_SCAN_LIMIT:
                data = handle.read()
            else:
                head = handle.read(_HEAD_SCAN)
                handle.seek(max(size - _TAIL_SCAN, _HEAD_SCAN))
                data = head + handle.read(_TAIL_SCAN)
    except OSError as exc:
        log.debug("signature scan failed for %s: %s", path, exc)
        return ()

    return tuple(label for label, needle in needles.items() if needle in data)


def read_pe(
    path: Path,
    *,
    siblings: frozenset[str] | None = None,
    signatures: Mapping[str, bytes] | None = None,
    relative_path: str | None = None,
) -> PeInfo:
    """Read headers, sections and imports from a PE file.

    ``siblings`` is the set of lowercase filenames in the same directory, used to
    spot the SafeDisc pattern of a small ``GAME.EXE`` stub beside ``GAME.ICD``.
    Failures are reported in :attr:`PeInfo.error`; this never raises.
    """
    display = relative_path or path.name
    try:
        size = path.stat().st_size
    except OSError as exc:
        return PeInfo(path=display, is_pe=False, error=str(exc))

    has_icd = False
    if siblings is not None:
        has_icd = f"{path.stem.lower()}.icd" in siblings

    # 4 KiB covers the DOS stub, PE headers and the section table for any
    # realistic executable; the import table is read separately by offset.
    header = _read(path, 4096)
    if len(header) < 64 or header[:2] != b"MZ":
        return PeInfo(
            path=display,
            is_pe=False,
            size=size,
            has_sibling_icd=has_icd,
            signatures=scan_signatures(path, signatures or {}),
            error="not a DOS/PE executable",
        )

    (e_lfanew,) = struct.unpack_from("<I", header, 0x3C)
    if e_lfanew + 24 > len(header) or header[e_lfanew : e_lfanew + 4] != b"PE\0\0":
        return PeInfo(
            path=display,
            is_pe=False,
            size=size,
            has_sibling_icd=has_icd,
            signatures=scan_signatures(path, signatures or {}),
            error="missing PE signature (16-bit or DOS binary)",
        )

    coff = e_lfanew + 4
    machine, section_count, _stamp, _sym, _nsym, opt_size, _chars = struct.unpack_from(
        "<HHIIIHH", header, coff
    )
    opt = coff + 20

    entry_rva = 0
    code_size = 0
    import_rva = 0
    if opt_size >= 24 and opt + 24 <= len(header):
        (magic,) = struct.unpack_from("<H", header, opt)
        (code_size,) = struct.unpack_from("<I", header, opt + 4)
        (entry_rva,) = struct.unpack_from("<I", header, opt + 16)
        # DataDirectory starts after the windows-specific fields; its offset
        # differs between PE32 and PE32+.
        dd_offset = opt + (96 if magic == _MAGIC_PE32 else 112)
        if magic in (_MAGIC_PE32, _MAGIC_PE32_PLUS) and dd_offset + 16 <= len(header):
            (rva_count,) = struct.unpack_from("<I", header, dd_offset - 4)
            if rva_count >= 2:
                (import_rva,) = struct.unpack_from("<I", header, dd_offset + 8)

    sections: list[tuple[str, int, int, int, int]] = []
    table = opt + opt_size
    for index in range(min(section_count, 96)):
        offset = table + index * 40
        if offset + 40 > len(header):
            break
        raw_name = header[offset : offset + 8]
        name = raw_name.split(b"\0", 1)[0].decode("latin-1", "replace").strip()
        virtual_size, virtual_addr, raw_size, raw_ptr = struct.unpack_from(
            "<IIII", header, offset + 8
        )
        sections.append((name, virtual_addr, virtual_size, raw_ptr, raw_size))

    entry_section: str | None = None
    for name, virtual_addr, virtual_size, _ptr, raw_size in sections:
        span = max(virtual_size, raw_size)
        if virtual_addr <= entry_rva < virtual_addr + max(span, 1):
            entry_section = name
            break

    end_of_sections = max(
        (ptr + raw for _n, _va, _vs, ptr, raw in sections if ptr > 0), default=0
    )
    overlay = max(size - end_of_sections, 0) if end_of_sections else 0

    imports = _read_imports(path, import_rva, sections)

    return PeInfo(
        path=display,
        is_pe=True,
        machine=MACHINES.get(machine, f"0x{machine:04x}"),
        sections=tuple(name for name, *_rest in sections),
        imports=imports,
        entry_section=entry_section,
        size=size,
        code_size=code_size,
        overlay_size=overlay,
        has_sibling_icd=has_icd,
        signatures=scan_signatures(path, signatures or {}),
    )


def _rva_to_offset(
    rva: int, sections: list[tuple[str, int, int, int, int]]
) -> int | None:
    for _name, virtual_addr, virtual_size, raw_ptr, raw_size in sections:
        span = max(virtual_size, raw_size)
        if virtual_addr <= rva < virtual_addr + max(span, 1):
            return raw_ptr + (rva - virtual_addr)
    return None


def _read_imports(
    path: Path, import_rva: int, sections: list[tuple[str, int, int, int, int]]
) -> tuple[str, ...]:
    """DLL names from the import directory, lowercased and deduplicated."""
    if import_rva <= 0 or not sections:
        return ()
    table_offset = _rva_to_offset(import_rva, sections)
    if table_offset is None:
        return ()

    names: list[str] = []
    try:
        with path.open("rb") as handle:
            handle.seek(table_offset)
            descriptors = handle.read(20 * 256)
            for index in range(0, len(descriptors) - 19, 20):
                fields = struct.unpack_from("<IIIII", descriptors, index)
                if not any(fields):
                    break
                name_rva = fields[3]
                name_offset = _rva_to_offset(name_rva, sections)
                if name_offset is None:
                    continue
                handle.seek(name_offset)
                blob = handle.read(256)
                name = blob.split(b"\0", 1)[0].decode("latin-1", "replace").strip()
                if name:
                    names.append(name.lower())
    except (OSError, struct.error) as exc:
        log.debug("import table unreadable in %s: %s", path, exc)
        return tuple(dict.fromkeys(names))

    return tuple(dict.fromkeys(names))
