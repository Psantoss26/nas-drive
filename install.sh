#!/usr/bin/env bash
# Instala NAS Drive en este equipo.
#   ./install.sh [host-ssh-del-nas]     (por defecto «nas»; en el portátil «nas-remoto»)
# Variable opcional: NASDRIVE_SIN_CONFIGURAR=1 para no tocar Syncthing todavía.
set -euo pipefail

ORIGEN="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HOST="${1:-nas}"
CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/nas-drive"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
EXT_DIR="$HOME/.local/share/gnome-shell/extensions"
UUID="nas-drive@psantoss26"

python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' \
    || { echo "Hace falta Python 3.11 o superior." >&2; exit 1; }
command -v ssh >/dev/null || { echo "Falta ssh." >&2; exit 1; }
if ! command -v syncthing >/dev/null; then
    echo "Falta Syncthing. Instálalo con:  sudo apt install syncthing   y vuelve a ejecutar este script." >&2
    exit 1
fi

systemctl --user enable --now syncthing.service >/dev/null 2>&1 || true
for _ in $(seq 30); do [[ -f "$HOME/.local/state/syncthing/config.xml" ]] && break; sleep 1; done
echo "✓ Syncthing activo en este equipo"

chmod +x "$ORIGEN/bin/nasdrive"
mkdir -p "$HOME/.local/bin"
ln -sfn "$ORIGEN/bin/nasdrive" "$HOME/.local/bin/nasdrive"
echo "✓ comando: ~/.local/bin/nasdrive → $ORIGEN/bin/nasdrive"

mkdir -p "$CONFIG_DIR"
if [[ ! -f "$CONFIG_DIR/config.toml" ]]; then
    sed -e "s|^nas_host = .*|nas_host = \"$HOST\"|" "$ORIGEN/config.example.toml" > "$CONFIG_DIR/config.toml"
    echo "✓ configuración: $CONFIG_DIR/config.toml (NAS $HOST)"
else
    echo "· configuración existente conservada: $CONFIG_DIR/config.toml"
fi

if ! ssh -o BatchMode=yes -o ConnectTimeout=8 "$HOST" true 2>/dev/null; then
    cat >&2 <<MSG
! No hay acceso SSH sin contraseña a «$HOST». Hazlo una vez:
    ssh-copy-id $HOST
  (si sale «Connection refused», activa el SSH en UGOS) y vuelve a ejecutar este script.
MSG
    exit 1
fi

if [[ "${NASDRIVE_SIN_CONFIGURAR:-}" != 1 ]]; then
    "$ORIGEN/bin/nasdrive" configurar
fi

mkdir -p "$UNIT_DIR"
cp "$ORIGEN/systemd/nas-drive.service" "$UNIT_DIR/"
systemctl --user daemon-reload
systemctl --user enable nas-drive.service >/dev/null
systemctl --user restart nas-drive.service
echo "✓ servicio systemd nas-drive activo"

mkdir -p "$EXT_DIR"
ln -sfn "$ORIGEN/extension/$UUID" "$EXT_DIR/$UUID"
actuales="$(gsettings get org.gnome.shell enabled-extensions)"
nuevas="$(python3 -c "import ast,sys;l=ast.literal_eval(sys.argv[1].replace('@as ',''));l+=[sys.argv[2]] if sys.argv[2] not in l else [];print(l)" "$actuales" "$UUID")"
gsettings set org.gnome.shell enabled-extensions "$nuevas"
if gnome-extensions enable "$UUID" 2>/dev/null; then
    echo "✓ extensión NAS Drive activada"
else
    echo "· extensión instalada: cierra sesión y vuelve a entrar para verla"
fi
