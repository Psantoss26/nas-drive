// NAS Drive: top-bar status for the folder synced with the NAS.
// The «nasdrive servicio» user service writes $XDG_RUNTIME_DIR/nas-drive/status.json;
// this extension only reads it and runs «nasdrive <acción>» for the menu entries.
import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import Gio from 'gi://Gio';
import Pango from 'gi://Pango';
import St from 'gi://St';

import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as ModalDialog from 'resource:///org/gnome/shell/ui/modalDialog.js';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';

const STATUS_DIR = GLib.build_filenamev([GLib.get_user_runtime_dir(), 'nas-drive']);
const STATUS_FILE = 'status.json';
const NASDRIVE = GLib.build_filenamev([GLib.get_home_dir(), '.local', 'bin', 'nasdrive']);

const ICONS = {
    sincronizado: 'folder-remote-symbolic',
    sincronizando: 'emblem-synchronizing-symbolic',
    conflictos: 'dialog-warning-symbolic',
    error: 'dialog-error-symbolic',
    sin_conexion: 'network-offline-symbolic',
    pausado: 'media-playback-pause-symbolic',
};

function label(text, styleClass) {
    const l = new St.Label({text, style_class: styleClass, x_expand: true});
    l.clutter_text.line_wrap = true;
    l.clutter_text.line_wrap_mode = Pango.WrapMode.WORD_CHAR;
    l.clutter_text.ellipsize = Pango.EllipsizeMode.NONE;
    return l;
}

function fecha(iso) {
    const d = GLib.DateTime.new_from_iso8601(iso, GLib.TimeZone.new_local());
    return d ? d.format('%d/%m %H:%M') : iso;
}

function showInFolder(path) {
    const uri = Gio.File.new_for_path(path).get_uri();
    Gio.DBus.session.call('org.freedesktop.FileManager1', '/org/freedesktop/FileManager1',
        'org.freedesktop.FileManager1', 'ShowItems', new GLib.Variant('(ass)', [[uri], '']),
        null, Gio.DBusCallFlags.NONE, -1, null, (conn, res) => {
            try {
                conn.call_finish(res);
            } catch {
                Gio.AppInfo.launch_default_for_uri(Gio.File.new_for_path(path).get_parent().get_uri(), null);
            }
        });
}

class Indicator {
    constructor() {
        this._status = null;
        this._knownConflicts = null;
        this._busy = false;

        this.button = new PanelMenu.Button(0.0, 'NAS Drive', false);
        this._icon = new St.Icon({icon_name: ICONS.sincronizado, style_class: 'system-status-icon'});
        this.button.add_child(this._icon);

        const menu = this.button.menu;
        this._header = new PopupMenu.PopupMenuItem('NAS Drive', {reactive: false});
        this._header.label.add_style_class_name('nasdrive-titulo');
        menu.addMenuItem(this._header);
        this._detail = new PopupMenu.PopupMenuItem('', {reactive: false});
        this._detail.label.add_style_class_name('nasdrive-detalle');
        this._detail.label.clutter_text.line_wrap = true;
        menu.addMenuItem(this._detail);
        menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());

        this._syncItem = menu.addAction('Sincronizar ahora', () => this._run(['sincronizar']));
        menu.addAction('Abrir carpeta', () => this._openFolder());
        this._pauseItem = menu.addAction('Pausar sincronización', () =>
            this._run([this._status?.state === 'pausado' ? 'reanudar' : 'pausar']));

        this._conflictsSep = new PopupMenu.PopupSeparatorMenuItem();
        menu.addMenuItem(this._conflictsSep);
        this._conflictsMenu = new PopupMenu.PopupSubMenuMenuItem('Conflictos');
        menu.addMenuItem(this._conflictsMenu);

        GLib.mkdir_with_parents(STATUS_DIR, 0o700);
        this._monitor = Gio.File.new_for_path(STATUS_DIR).monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES, null);
        this._monitorId = this._monitor.connect('changed', (_m, f, other) => {
            if (f.get_basename() === STATUS_FILE || other?.get_basename() === STATUS_FILE)
                this._read();
        });
        this._read();
    }

    destroy() {
        this._monitor?.disconnect(this._monitorId);
        this._monitor?.cancel();
        this.button.destroy();
    }

    _read() {
        let data = null;
        try {
            const [, bytes] = GLib.file_get_contents(GLib.build_filenamev([STATUS_DIR, STATUS_FILE]));
            data = JSON.parse(new TextDecoder().decode(bytes));
        } catch {
            data = {state: 'error', text: 'Servicio sin datos', detail: 'Comprueba «systemctl --user status nas-drive».', conflicts: []};
        }
        this._status = data;
        this._paint();
        this._notifyNewConflicts(data.conflicts ?? []);
    }

    _paint() {
        const s = this._status;
        this._icon.icon_name = ICONS[s.state] ?? ICONS.error;
        this._header.label.text = s.text ?? 'NAS Drive';
        const detail = [s.detail, s.folder].filter(Boolean).join('\n');
        this._detail.label.text = detail;
        this._detail.visible = Boolean(detail);
        this._pauseItem.label.text = s.state === 'pausado' ? 'Reanudar sincronización' : 'Pausar sincronización';
        this._syncItem.setSensitive(!this._busy);
        this._pauseItem.setSensitive(!this._busy);

        const list = s.conflicts ?? [];
        this._conflictsMenu.menu.removeAll();
        this._conflictsMenu.visible = this._conflictsSep.visible = list.length > 0;
        this._conflictsMenu.label.text = `Conflictos (${list.length})`;
        for (const c of list.slice(0, 30)) {
            this._conflictsMenu.menu.addAction(`${c.label} · ${fecha(c.date)}`, () => this._conflictDialog(c));
        }
    }

    _notifyNewConflicts(list) {
        const now = new Set(list.map(c => c.path));
        if (this._knownConflicts) {
            const fresh = list.filter(c => !this._knownConflicts.has(c.path));
            if (fresh.length === 1)
                Main.notify('NAS Drive: conflicto', fresh[0].label);
            else if (fresh.length > 1)
                Main.notify('NAS Drive', `${fresh.length} conflictos nuevos`);
        }
        this._knownConflicts = now;
    }

    _openFolder() {
        const folder = this._status?.folder;
        if (folder)
            Gio.AppInfo.launch_default_for_uri(Gio.File.new_for_path(folder).get_uri(), null);
        else
            this._run(['abrir']);
    }

    _conflictDialog(c) {
        const dialog = new ModalDialog.ModalDialog({styleClass: 'nasdrive-dialogo', destroyOnClose: true});
        const box = dialog.contentLayout;
        box.add_child(label(`Conflicto en ${c.original}`, 'nasdrive-dialogo-titulo'));
        box.add_child(label(
            `Se cambió a la vez en dos equipos (${fecha(c.date)}). «${c.original.split('/').pop()}» tiene ` +
            `ahora la versión de ${c.device_name}; la copia «${c.path.split('/').pop()}» guarda la otra. ` +
            'Elige cuál conservar: la que descartes se guarda en .stversions, no se pierde nada.',
            'nasdrive-dialogo-texto'));
        const full = rel => GLib.build_filenamev([this._status.folder, rel]);
        const resolve = keep => this._run(['resolver', c.path, '--conservar', keep]);
        dialog.setButtons([
            {label: 'Cancelar', key: Clutter.KEY_Escape, action: () => dialog.close()},
            {label: 'Mostrar en carpeta', action: () => { dialog.close(); showInFolder(full(c.path)); }},
            {label: 'Conservar la copia', action: () => { dialog.close(); resolve('copia'); }},
            {label: `Conservar la de ${c.device_name}`, default: true, action: () => { dialog.close(); resolve('original'); }},
        ]);
        dialog.open();
    }

    _run(args) {
        if (this._busy)
            return;
        this._busy = true;
        this._paint();
        try {
            const proc = Gio.Subprocess.new([NASDRIVE, ...args],
                Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_MERGE);
            proc.communicate_utf8_async(null, null, (p, res) => {
                let out = '';
                try {
                    [, out] = p.communicate_utf8_finish(res);
                } catch (e) {
                    out = e.message;
                }
                this._busy = false;
                if (!p.get_successful())
                    Main.notifyError('NAS Drive', (out || 'Error').trim().split('\n').pop());
                this._read();
            });
        } catch (e) {
            this._busy = false;
            Main.notifyError('NAS Drive', e.message);
            this._paint();
        }
    }
}

export default class NasDriveExtension extends Extension {
    enable() {
        this._indicator = new Indicator();
        Main.panel.addToStatusArea(this.uuid, this._indicator.button);
    }

    disable() {
        this._indicator?.destroy();
        this._indicator = null;
    }
}
