"""nasdrive: keeps a NAS folder and a local folder in sync on every machine (Syncthing engine)."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys

from . import config, conflicts, setup
from .engine import Engine, serve, write_status
from .syncthing import SyncthingError, local_api


def _engine(cfg) -> Engine:
    return Engine(local_api(), cfg)


def _refresh(eng: Engine) -> dict:
    snap = eng.snapshot()
    write_status(config.status_file(), snap)
    return snap


def cmd_configurar(cfg, args):
    print(f"· NAS: {cfg.nas_host} → {cfg.nas_path}")
    nas = setup.deploy_nas(cfg)
    print("✓ Syncthing del NAS en marcha (contenedor nas-drive-syncthing)")
    setup.configure(cfg, local_api(), nas, nas_address=setup.ssh_hostname(cfg.nas_host))
    print(f"✓ carpeta {cfg.local_dir} enlazada con el NAS (versiones: {cfg.versions_days} días)")


def cmd_estado(cfg, args):
    snap = _refresh(_engine(cfg))
    if args.json:
        print(json.dumps(snap, ensure_ascii=False, indent=1))
        return
    print(f"{snap['text']}  [{snap['state']}]")
    if snap["detail"]:
        print(f"  {snap['detail']}")
    for c in snap["conflicts"]:
        print(f"  ⚠ {c['label']}")


def cmd_sincronizar(cfg, args):
    eng = _engine(cfg)
    eng.set_paused(False)
    eng.scan()
    # Best effort: also ask the NAS to rescan, for files dropped there by other means (SMB…).
    try:
        setup.nas_api(cfg).post("/rest/db/scan", folder=cfg.folder_id)
    except (SyncthingError, SystemExit, OSError, subprocess.TimeoutExpired):
        pass
    print("✓ sincronización pedida")
    _refresh(eng)


def cmd_pausar(cfg, args):
    eng = _engine(cfg)
    eng.set_paused(True)
    _refresh(eng)
    print("⏸ sincronización en pausa")


def cmd_reanudar(cfg, args):
    eng = _engine(cfg)
    eng.set_paused(False)
    _refresh(eng)
    print("▶ sincronización reanudada")


def cmd_conflictos(cfg, args):
    found = conflicts.find(cfg.local_dir, _engine(cfg).device_names())
    if args.json:
        print(json.dumps(found, ensure_ascii=False, indent=1))
        return
    if not found:
        print("Sin conflictos.")
    for c in found:
        print(f"{c['label']}\n    copia: {c['path']}")


def cmd_resolver(cfg, args):
    backup = conflicts.resolve(cfg.local_dir, args.copia, args.conservar)
    kept = "la copia en conflicto" if args.conservar == "copia" else "la versión original"
    print(f"✓ conservada {kept}" + (f"; la otra queda en {backup}" if backup else ""))
    try:
        _refresh(_engine(cfg))
    except SyncthingError:
        pass


def cmd_servicio(cfg, args):
    serve(_engine(cfg), config.status_file())


def cmd_abrir(cfg, args):
    subprocess.Popen(["xdg-open", str(cfg.local_dir)])


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="nasdrive", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("configurar", help="crea el Syncthing del NAS y enlaza la carpeta de este equipo")
    e = sub.add_parser("estado", help="estado de la sincronización")
    e.add_argument("--json", action="store_true")
    sub.add_parser("sincronizar", help="sincroniza ahora (y quita la pausa)")
    sub.add_parser("pausar", help="pausa la sincronización en este equipo")
    sub.add_parser("reanudar", help="reanuda la sincronización")
    c = sub.add_parser("conflictos", help="lista las copias en conflicto")
    c.add_argument("--json", action="store_true")
    r = sub.add_parser("resolver", help="resuelve un conflicto sin perder la otra versión")
    r.add_argument("copia", help="ruta de la copia en conflicto, relativa a la carpeta")
    r.add_argument("--conservar", choices=["copia", "original"], required=True)
    sub.add_parser("servicio", help="vigila Syncthing y publica el estado (lo usa systemd)")
    sub.add_parser("abrir", help="abre la carpeta sincronizada")
    args = p.parse_args(argv)
    try:
        cfg = config.load()
        globals()[f"cmd_{args.cmd}"](cfg, args)
    except (SyncthingError, ValueError, FileNotFoundError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    return 0
