"""Syncthing conflict copies: find them, name them, resolve them without losing data.

Syncthing names a conflict copy ``<name>.sync-conflict-<YYYYMMDD>-<HHMMSS>-<device>.<ext>``,
where <device> is the short ID (first 7 characters) of the device that made the
winning version (the one now in the main file); the copy holds the other version.
Resolving never deletes: whatever is discarded goes to ``.stversions`` with the same
``name~YYYYMMDD-HHMMSS.ext`` naming Syncthing uses for its own versions.
"""
from __future__ import annotations

import os
import re
import shutil
from datetime import datetime
from pathlib import Path

VERSIONS_DIR = ".stversions"
_SKIP_DIRS = {VERSIONS_DIR, ".stfolder", ".nas-drive"}
_CONFLICT = re.compile(
    r"^(?P<stem>.+?)\.sync-conflict-(?P<date>\d{8})-(?P<time>\d{6})-(?P<device>[A-Z0-9]{7})"
    r"(?P<ext>\.[^.]*)?$"
)


def parse(name: str) -> dict | None:
    m = _CONFLICT.match(name)
    if not m:
        return None
    return {
        "original": m["stem"] + (m["ext"] or ""),
        "device": m["device"],
        "date": datetime.strptime(m["date"] + m["time"], "%Y%m%d%H%M%S"),
    }


def find(root: Path | str, device_names: dict[str, str]) -> list[dict]:
    """All conflict copies under root (relative paths), newest first."""
    root = Path(root)
    found = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
        rel_dir = Path(dirpath).relative_to(root)
        for name in filenames:
            info = parse(name)
            if not info:
                continue
            device_name = device_names.get(info["device"], info["device"])
            original = (rel_dir / info["original"]).as_posix()
            found.append({
                "path": (rel_dir / name).as_posix(),
                "original": original,
                "device": info["device"],
                "device_name": device_name,
                "date": info["date"].isoformat(timespec="seconds"),
                "label": f"{original} (conflicto con {device_name})",
            })
    found.sort(key=lambda c: c["date"], reverse=True)
    return found


def _version_path(root: Path, rel: Path, now: datetime) -> Path:
    stamp = now.strftime("%Y%m%d-%H%M%S")
    target = root / VERSIONS_DIR / rel.parent / f"{rel.stem}~{stamp}{rel.suffix}"
    n = 1
    while target.exists():
        target = root / VERSIONS_DIR / rel.parent / f"{rel.stem}~{stamp}-{n}{rel.suffix}"
        n += 1
    return target


def _move_to_versions(root: Path, src: Path, rel_as: Path, now: datetime) -> Path:
    target = _version_path(root, rel_as, now)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(src, target)
    return target


def resolve(root: Path | str, conflict_path: str, keep: str, now: datetime | None = None) -> Path | None:
    """Resolve one conflict, keeping 'copia' (the conflict copy) or 'original'.

    Returns where the discarded version was saved (None if there was nothing to save).
    """
    if keep not in ("copia", "original"):
        raise ValueError("keep debe ser 'copia' u 'original'")
    root = Path(root).resolve()
    copy = (root / conflict_path).resolve()
    if not copy.is_relative_to(root) or VERSIONS_DIR in copy.relative_to(root).parts:
        raise ValueError(f"{conflict_path} no está dentro de la carpeta sincronizada")
    info = parse(copy.name)
    if not info:
        raise ValueError(f"{conflict_path} no es una copia en conflicto")
    if not copy.is_file():
        raise FileNotFoundError(conflict_path)
    now = now or datetime.now()
    original = copy.with_name(info["original"])
    rel_original = original.relative_to(root)

    if keep == "original":
        return _move_to_versions(root, copy, rel_original, now)
    backup = None
    if original.exists():
        backup = _move_to_versions(root, original, rel_original, now)
    os.replace(copy, original)
    return backup
