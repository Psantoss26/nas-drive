"""«nasdrive configurar»: NAS container + devices + shared folder, idempotent.

Topology: a hub. Every PC shares the folder only with the NAS, which is always on,
so machines never need to be online at the same time.
"""
from __future__ import annotations

import socket
import subprocess
import tempfile
import time
from pathlib import Path

from .config import Config
from .syncthing import Api, SshTransport, SyncthingError, read_gui

NAS_FOLDER_PATH = "/var/syncthing/Drive"
COMPOSE_FILE = Path(__file__).resolve().parent.parent / "nas" / "docker-compose.yml"
IGNORES = [
    "(?d).~lock.*#",          # LibreOffice locks
    "(?d)~$*",                # MS Office locks
    "(?d).Trash-*",
    "(?d)*.part",
    "(?d)*.crdownload",
    "(?d).goutputstream-*",   # GLib temporary saves
]


def ssh_hostname(host: str, runner=subprocess.run) -> str:
    """Real host name/IP behind an SSH alias, for Syncthing's device address."""
    proc = runner(["ssh", "-G", host], capture_output=True, text=True, timeout=10)
    for line in proc.stdout.splitlines():
        key, _, value = line.partition(" ")
        if key == "hostname":
            return value.strip()
    return host


def _ssh(host: str, command: str, stdin: str | None = None, timeout: float = 120) -> str:
    proc = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", host, command],
                          input=stdin, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        msg = (proc.stderr or proc.stdout).strip()
        if "Connection refused" in msg:
            msg += "\n  (¿Está activado el SSH del NAS? En UGOS: Panel de control → Terminal)"
        raise SystemExit(f"Error en el NAS ({command.split()[0]}): {msg[-400:]}")
    return proc.stdout


def deploy_nas(cfg: Config) -> Api:
    """Creates/updates the NAS Syncthing container and returns an API client for it."""
    d = cfg.nas_compose_dir
    env = (f"DATA_PATH={cfg.nas_path}\nGUI_PORT={cfg.nas_gui_port}\nSYNC_PORT={cfg.nas_sync_port}\n"
           "NAS_UID=$(id -u)\nNAS_GID=$(id -g)\n")
    _ssh(cfg.nas_host, f"mkdir -p '{d}/config' '{cfg.nas_path}' && cat > '{d}/docker-compose.yml'",
         stdin=COMPOSE_FILE.read_text())
    # .env is expanded by the NAS shell so UID/GID are the SSH user's.
    _ssh(cfg.nas_host, f"cat > '{d}/.env' <<EOF\n{env}EOF")
    _ssh(cfg.nas_host, f"cd '{d}' && docker compose up -d --quiet-pull 2>&1", timeout=600)

    for _ in range(60):
        try:
            api = nas_api(cfg)
            api.my_id()
            return api
        except SyncthingError:
            time.sleep(2)
    raise SystemExit("El Syncthing del NAS no arrancó en 2 minutos: mira «docker logs nas-drive-syncthing».")


def nas_api(cfg: Config, timeout: float = 30) -> Api:
    """API client for the NAS Syncthing (key read over SSH from its config.xml)."""
    xml = _ssh(cfg.nas_host, f"cat '{cfg.nas_compose_dir}/config/config.xml' 2>/dev/null || true", timeout=timeout)
    if "<apikey>" not in xml:
        raise SyncthingError("El Syncthing del NAS todavía no tiene configuración")
    with tempfile.NamedTemporaryFile("w", suffix=".xml") as f:
        f.write(xml)
        f.flush()
        _, key = read_gui(f.name)
    return Api(SshTransport(cfg.nas_host, f"http://127.0.0.1:{cfg.nas_gui_port}", key, timeout=timeout))


def _ensure_device(api, device_id: str, name: str, addresses: list[str]) -> None:
    existing = {d["deviceID"]: d for d in api.get("/rest/config/devices") or []}
    if device_id in existing:
        changes = {}
        if not existing[device_id].get("name"):
            changes["name"] = name
        if addresses != ["dynamic"] and existing[device_id].get("addresses") != addresses:
            changes["addresses"] = addresses
        if changes:
            api.patch(f"/rest/config/devices/{device_id}", changes)
        return
    api.put(f"/rest/config/devices/{device_id}",
            {"deviceID": device_id, "name": name, "addresses": addresses, "autoAcceptFolders": False})


def _versioning(days: int) -> dict:
    return {"type": "staggered", "params": {"maxAge": str(days * 86400), "cleanInterval": "3600"},
            "cleanupIntervalS": 3600, "fsPath": "", "fsType": "basic"}


def _ensure_folder(api, cfg: Config, path: str, device_ids: list[str]) -> None:
    existing = {f["id"]: f for f in api.get("/rest/config/folders") or []}
    folder = existing.get(cfg.folder_id)
    if folder is None:
        api.put(f"/rest/config/folders/{cfg.folder_id}", {
            "id": cfg.folder_id, "label": cfg.folder_label, "path": path, "type": "sendreceive",
            "devices": [{"deviceID": d} for d in device_ids],
            "fsWatcherEnabled": True, "fsWatcherDelayS": 2, "rescanIntervalS": 600,
            "versioning": _versioning(cfg.versions_days), "maxConflicts": -1,
        })
        return
    if folder.get("path", "").rstrip("/") != path.rstrip("/"):
        raise SystemExit(f"Ya existe una carpeta de Syncthing «{cfg.folder_id}» en {folder.get('path')}, "
                         f"no en {path}. Cambia folder_id o local_path en la configuración.")
    have = [d["deviceID"] for d in folder.get("devices", [])]
    missing = [d for d in device_ids if d not in have]
    changes = {}
    if missing:
        changes["devices"] = folder.get("devices", []) + [{"deviceID": d} for d in missing]
    if (folder.get("versioning") or {}).get("type") != "staggered":
        changes["versioning"] = _versioning(cfg.versions_days)
    if changes:
        api.patch(f"/rest/config/folders/{cfg.folder_id}", changes)


def configure(cfg: Config, local, nas, *, nas_address: str, hostname: str | None = None) -> None:
    hostname = hostname or socket.gethostname()
    me, nas_id = local.my_id(), nas.my_id()
    _ensure_device(local, nas_id, "NAS",
                   [f"tcp://{nas_address}:{cfg.nas_sync_port}", "dynamic"])
    _ensure_device(nas, me, hostname, ["dynamic"])
    _ensure_folder(nas, cfg, NAS_FOLDER_PATH, [nas_id, me])
    _ensure_folder(local, cfg, str(cfg.local_dir), [me, nas_id])
    local.post("/rest/db/ignores", {"ignore": IGNORES}, folder=cfg.folder_id)
