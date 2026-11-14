"""Turns Syncthing's state into one status for the top-bar icon."""
from __future__ import annotations

from datetime import datetime

BUSY_STATES = {"syncing", "sync-preparing", "scanning", "sync-waiting", "scan-waiting", "cleaning"}


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def summarize(*, paused: bool, folder: dict | None, folder_errors: list, nas_connected: bool,
              upload_pending: int, conflicts: list, error: str | None) -> dict:
    """Priority: pausado > error > sin_conexion > sincronizando > conflictos > sincronizado."""
    folder = folder or {}
    download_pending = int(folder.get("needTotalItems") or 0)
    base = {"upload_pending": upload_pending, "download_pending": download_pending,
            "conflicts": conflicts, "errors": folder_errors[:20], "detail": "",
            "updated": datetime.now().isoformat(timespec="seconds")}

    if paused:
        return {**base, "state": "pausado", "text": "Sincronización en pausa"}
    if error or folder.get("state") == "error":
        return {**base, "state": "error", "text": "Error de sincronización",
                "detail": error or folder.get("error", "")}
    if folder_errors:
        return {**base, "state": "error",
                "text": f"No se pudo sincronizar {_plural(len(folder_errors), 'archivo', 'archivos')}",
                "detail": "; ".join(f"{e.get('path')}: {e.get('error')}" for e in folder_errors[:3])}
    if not nas_connected:
        text = "Sin conexión con el NAS"
        if upload_pending:
            text += f" · {_plural(upload_pending, 'cambio', 'cambios')} en cola"
        return {**base, "state": "sin_conexion", "text": text}
    if folder.get("state") in BUSY_STATES or download_pending or upload_pending:
        parts = []
        if upload_pending:
            parts.append(f"↑ {upload_pending}")
        if download_pending:
            parts.append(f"↓ {download_pending}")
        return {**base, "state": "sincronizando",
                "text": "Sincronizando" + (f" ({' · '.join(parts)})" if parts else "…")}
    if conflicts:
        return {**base, "state": "conflictos", "text": _plural(len(conflicts), "conflicto", "conflictos")}
    return {**base, "state": "sincronizado", "text": "Todo sincronizado"}
