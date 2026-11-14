"""~/.config/nas-drive/config.toml"""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, fields
from pathlib import Path

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "nas-drive"
CONFIG_FILE = CONFIG_DIR / "config.toml"


@dataclass
class Config:
    nas_host: str = "nas"                         # SSH host of the NAS
    nas_path: str = "/volume4/PC-Linux/Drive"     # the shared folder on the NAS
    nas_compose_dir: str = "/volume4/docker/nas-drive"
    nas_gui_port: int = 8386                      # NAS Syncthing API, bound to the NAS loopback
    nas_sync_port: int = 22001
    local_path: str = "~/NAS"
    folder_id: str = "nas-drive"
    folder_label: str = "NAS Drive"
    versions_days: int = 30

    @property
    def local_dir(self) -> Path:
        return Path(self.local_path).expanduser()


def load(path: Path = CONFIG_FILE) -> Config:
    if not path.exists():
        return Config()
    data = tomllib.loads(path.read_text())
    known = {f.name for f in fields(Config)}
    unknown = set(data) - known
    if unknown:
        raise ValueError(f"Claves desconocidas en {path}: {', '.join(sorted(unknown))}")
    return Config(**data)


def runtime_dir() -> Path:
    base = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return Path(base) / "nas-drive"


def status_file() -> Path:
    return runtime_dir() / "status.json"
