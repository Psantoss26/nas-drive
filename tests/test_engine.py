import json
import tempfile
import unittest
from pathlib import Path

from nasdrive.config import Config
from nasdrive.engine import Engine, serve
from nasdrive.syncthing import SyncthingError

ME, NAS = "MEMEMEM-X", "NASNASN-X"


class Api:
    def __init__(self, root, connected=True, need=0, paused=False, down=False):
        self.root, self.connected, self.need, self.paused, self.down = root, connected, need, paused, down
        self.patched = []

    def my_id(self):
        return ME

    def get(self, path, _timeout=None, **p):
        if self.down:
            raise SyncthingError("Syncthing no responde en http://127.0.0.1:8384")
        return {
            "/rest/config/folders/nas-drive": {"paused": self.paused, "devices": [{"deviceID": ME}, {"deviceID": NAS}]},
            "/rest/db/status": {"state": "idle", "needTotalItems": 0},
            "/rest/folder/errors": {"errors": None},
            "/rest/system/connections": {"connections": {NAS: {"connected": self.connected}}},
            "/rest/db/completion": {"needItems": self.need, "needDeletes": 0},
            "/rest/config/devices": [{"deviceID": ME, "name": "sobremesa"}, {"deviceID": NAS, "name": "NAS"}],
            "/rest/events": [],
        }[path]

    def patch(self, path, body):
        self.patched.append((path, body))


class EngineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "NAS"
        (self.root / ".stfolder").mkdir(parents=True)
        self.cfg = Config(local_path=str(self.root))

    def tearDown(self):
        self.tmp.cleanup()

    def test_synced(self):
        snap = Engine(Api(self.root), self.cfg).snapshot()
        self.assertEqual(snap["state"], "sincronizado")
        self.assertEqual(snap["folder"], str(self.root))

    def test_offline_with_queue(self):
        snap = Engine(Api(self.root, connected=False, need=3), self.cfg).snapshot()
        self.assertEqual(snap["state"], "sin_conexion")
        self.assertEqual(snap["upload_pending"], 3)

    def test_conflict_named_after_published_device(self):
        (self.root / "a.sync-conflict-20261114-101530-LAPTOPX.txt").write_text("x")
        (self.root / ".nas-drive/equipos").mkdir(parents=True)
        (self.root / ".nas-drive/equipos/LAPTOPX").write_text("portatil\n")
        snap = Engine(Api(self.root), self.cfg).snapshot()
        self.assertEqual(snap["state"], "conflictos")
        self.assertEqual(snap["conflicts"][0]["label"], "a.txt (conflicto con portatil)")

    def test_syncthing_down_is_an_error_state(self):
        snap = Engine(Api(self.root, down=True), self.cfg).snapshot()
        self.assertEqual(snap["state"], "error")

    def test_pause(self):
        api = Api(self.root)
        Engine(api, self.cfg).set_paused(True)
        self.assertEqual(api.patched, [("/rest/config/folders/nas-drive", {"paused": True})])

    def test_serve_writes_status_and_publishes_name(self):
        out = Path(self.tmp.name) / "run/status.json"
        serve(Engine(Api(self.root), self.cfg), out, sleep=lambda s: None, max_loops=1)
        self.assertEqual(json.loads(out.read_text())["state"], "sincronizado")
        self.assertTrue((self.root / ".nas-drive/equipos/MEMEMEM").is_file())


if __name__ == "__main__":
    unittest.main()
