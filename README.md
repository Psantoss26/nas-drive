# NAS Drive

Keeps one folder on the NAS (UGREEN DXP4800, `/volume4/PC-Linux/Drive`) and a local
folder on every Linux machine (`~/NAS`) in sync both ways, like OneDrive: changes
upload and download on their own, work offline and catch up later, and nothing is
lost on a conflict or deletion.

## How it works

- **Engine: [Syncthing](https://syncthing.net).** One instance runs on the NAS as a
  Docker container (`nas-drive-syncthing`), and one runs on each PC as a user service.
- **Hub topology.** Each PC shares the folder only with the NAS, which is always on,
  so the PCs never need to be online at the same time.
- **Safe deletes.** Replaced and deleted files go to `.stversions/` (staggered
  versioning, 30 days by default) on every device.
- **Conflicts.** When the same file changes on two machines, Syncthing keeps both:
  the original name gets one version and `name.sync-conflict-…` the other.
  `nasdrive resolver` (or the GNOME menu) lets you pick one; the other goes to
  `.stversions/`.
- **Status.** `nasdrive servicio` (systemd user unit `nas-drive.service`) watches the
  local Syncthing and writes `$XDG_RUNTIME_DIR/nas-drive/status.json`. The GNOME
  Shell extension reads that file and shows an icon and menu in the top bar: synced,
  syncing, offline, paused, conflicts, error.

## Install

Requirements: Python 3.11+, Syncthing (`sudo apt install syncthing`), GNOME Shell 45+,
and passwordless SSH to the NAS (`ssh-copy-id <host>`) with Docker on the NAS.

```bash
./install.sh            # desktop: NAS SSH host «nas»
./install.sh nas-remoto   # laptop
```

The script links the `nasdrive` command into `~/.local/bin`, writes
`~/.config/nas-drive/config.toml`, runs `nasdrive configurar` (creates or updates the
NAS container and links this machine's folder), starts the service and enables the
extension. It is safe to run again.

## Commands

| Command | What it does |
|---|---|
| `nasdrive configurar` | Deploys the NAS container and links this machine |
| `nasdrive estado` | Sync status |
| `nasdrive sincronizar` | Rescans now (and resumes if paused) |
| `nasdrive pausar` / `reanudar` | Pauses or resumes sync on this machine |
| `nasdrive conflictos` | Lists conflict copies |
| `nasdrive resolver <copy> --conservar copia\|original` | Resolves a conflict |
| `nasdrive abrir` | Opens the synced folder |

## Configuration

`~/.config/nas-drive/config.toml` (see `config.example.toml`): `nas_host`,
`nas_path`, `local_path`, `versions_days`.

## Tests

```bash
python3 -m unittest discover -s tests
```

## License

[MIT](LICENSE)
