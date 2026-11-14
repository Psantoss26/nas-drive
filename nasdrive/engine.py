"""Reads the local Syncthing, writes the status file the GNOME extension watches."""
from __future__ import annotations

import json
import os
import socket
import time
from pathlib import Path

from . import conflicts, status
from .config import Config
from .syncthing import Api, SyncthingError

DEVICES_DIR = ".nas-drive/equipos"   # inside the synced folder: <short id> -> host name
WATCHED_EVENTS = ",".join([
    "StateChanged", "FolderSummary", "FolderCompletion", "FolderErrors", "FolderPaused",
    "FolderResumed", "DeviceConnected", "DeviceDisconnected", "LocalIndexUpdated",
    "RemoteIndexUpdated", "ItemFinished", "ConfigSaved",
])


class Engine:
    def __init__(self, api: Api, cfg: Config):
        self.api, self.cfg = api, cfg
        self._my_id = None

    @property
    def my_id(self) -> str:
        if not self._my_id:
            self._my_id = self.api.my_id()
        return self._my_id

    def folder_config(self) -> dict:
        try:
            return self.api.get(f"/rest/config/folders/{self.cfg.folder_id}")
        except SyncthingError as e:
            raise SyncthingError(f"La carpeta {self.cfg.folder_id} no está configurada: ejecuta «nasdrive configurar»") from e

    def nas_id(self, folder_cfg: dict) -> str | None:
        others = [d["deviceID"] for d in folder_cfg.get("devices", []) if d["deviceID"] != self.my_id]
        return others[0] if others else None

    def device_names(self) -> dict[str, str]:
        names = {d["deviceID"][:7]: d.get("name") or d["deviceID"][:7]
                 for d in self.api.get("/rest/config/devices") or []}
        tags = self.cfg.local_dir / DEVICES_DIR
        if tags.is_dir():
            for f in tags.iterdir():
                if f.is_file() and len(f.name) == 7:
                    names[f.name] = f.read_text().strip()[:40] or names.get(f.name, f.name)
        return names

    def publish_device_name(self) -> None:
        """So the other machines can say «conflicto de portatil» instead of a device ID."""
        if not (self.cfg.local_dir / ".stfolder").exists():
            raise OSError("la carpeta aún no la ha creado Syncthing")
        tag = self.cfg.local_dir / DEVICES_DIR / self.my_id[:7]
        name = socket.gethostname()
        if not tag.exists() or tag.read_text().strip() != name:
            tag.parent.mkdir(parents=True, exist_ok=True)
            tag.write_text(name + "\n")

    def snapshot(self) -> dict:
        try:
            fcfg = self.folder_config()
            fid = self.cfg.folder_id
            folder = self.api.get("/rest/db/status", folder=fid)
            errors = (self.api.get("/rest/folder/errors", folder=fid) or {}).get("errors") or []
            nas = self.nas_id(fcfg)
            connected, upload = False, 0
            if nas:
                conns = (self.api.get("/rest/system/connections") or {}).get("connections", {})
                connected = bool(conns.get(nas, {}).get("connected"))
                comp = self.api.get("/rest/db/completion", folder=fid, device=nas) or {}
                upload = int(comp.get("needItems") or 0) + int(comp.get("needDeletes") or 0)
            found = conflicts.find(self.cfg.local_dir, self.device_names()) if self.cfg.local_dir.is_dir() else []
            result = status.summarize(paused=bool(fcfg.get("paused")), folder=folder, folder_errors=errors,
                                      nas_connected=connected, upload_pending=upload, conflicts=found, error=None)
        except SyncthingError as e:
            result = status.summarize(paused=False, folder=None, folder_errors=[], nas_connected=False,
                                      upload_pending=0, conflicts=[], error=str(e))
        result["folder"] = str(self.cfg.local_dir)
        return result

    # --- actions -------------------------------------------------------------------
    def scan(self) -> None:
        self.api.post("/rest/db/scan", folder=self.cfg.folder_id)

    def set_paused(self, paused: bool) -> None:
        self.api.patch(f"/rest/config/folders/{self.cfg.folder_id}", {"paused": paused})


def write_status(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    os.replace(tmp, path)


def serve(engine: Engine, out: Path, *, refresh_s: float = 60, debounce_s: float = 1.5,
          sleep=time.sleep, max_loops: int | None = None) -> None:
    """Long-polls Syncthing events and rewrites the status file on every relevant change."""
    since, last, loops, published = 0, None, 0, False
    while max_loops is None or loops < max_loops:
        loops += 1
        snap = engine.snapshot()
        comparable = {k: v for k, v in snap.items() if k != "updated"}
        if comparable != last:
            write_status(out, snap)
            last = comparable
        if snap["state"] == "error" and "no responde" in snap.get("detail", ""):
            sleep(10)
            continue
        if not published:
            try:
                engine.publish_device_name()
                published = True
            except (OSError, SyncthingError):
                pass
        try:
            events = engine.api.get("/rest/events", _timeout=refresh_s + 15, since=since,
                                    events=WATCHED_EVENTS, timeout=int(refresh_s)) or []
        except SyncthingError:
            since = 0
            sleep(5)
            continue
        if events:
            since = events[-1]["id"]
            sleep(debounce_s)
