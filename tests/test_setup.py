import unittest

from nasdrive import setup
from nasdrive.config import Config
from nasdrive.syncthing import SyncthingError

PC = "PCPCPCP-AAAAAAA-BBBBBBB-CCCCCCC-DDDDDDD-EEEEEEE-FFFFFFF-GGGGGGG"
LAPTOP = "LAPTOPX-AAAAAAA-BBBBBBB-CCCCCCC-DDDDDDD-EEEEEEE-FFFFFFF-GGGGGGG"
NAS = "NASNASN-AAAAAAA-BBBBBBB-CCCCCCC-DDDDDDD-EEEEEEE-FFFFFFF-GGGGGGG"


class FakeApi:
    """In-memory Syncthing config API."""

    def __init__(self, my_id, devices=(), folders=()):
        self.id = my_id
        self.devices = {d: {"deviceID": d, "name": ""} for d in [my_id, *devices]}
        self.folders = {f["id"]: f for f in folders}
        self.ignores = {}
        self.calls = []

    def my_id(self):
        return self.id

    def get(self, path, _timeout=None, **params):
        if path == "/rest/config/devices":
            return list(self.devices.values())
        if path == "/rest/config/folders":
            return list(self.folders.values())
        raise SyncthingError(path)

    def put(self, path, body):
        self.calls.append(("PUT", path))
        kind, key = path.split("/")[-2:]
        (self.devices if kind == "devices" else self.folders)[key] = body

    def patch(self, path, body):
        self.calls.append(("PATCH", path))
        kind, key = path.split("/")[-2:]
        (self.devices if kind == "devices" else self.folders)[key].update(body)

    def post(self, path, body=None, **params):
        self.calls.append(("POST", path))
        if path == "/rest/db/ignores":
            self.ignores[params["folder"]] = body["ignore"]


def ids(folder):
    return sorted(d["deviceID"] for d in folder["devices"])


class ConfigureTest(unittest.TestCase):
    def setUp(self):
        self.cfg = Config(local_path="/home/usuario/NAS", versions_days=30)

    def test_first_machine(self):
        local, nas = FakeApi(PC), FakeApi(NAS)
        setup.configure(self.cfg, local, nas, nas_address="nas.lan", hostname="sobremesa")

        self.assertEqual(local.devices[NAS]["addresses"], ["tcp://nas.lan:22001", "dynamic"])
        self.assertEqual(nas.devices[PC]["name"], "sobremesa")
        lf, nf = local.folders["nas-drive"], nas.folders["nas-drive"]
        self.assertEqual(lf["path"], "/home/usuario/NAS")
        self.assertEqual(nf["path"], "/var/syncthing/Drive")
        self.assertEqual(ids(lf), sorted([PC, NAS]))
        self.assertEqual(ids(nf), sorted([PC, NAS]))
        for f in (lf, nf):
            self.assertEqual(f["type"], "sendreceive")
            self.assertEqual(f["versioning"]["type"], "staggered")
            self.assertEqual(f["versioning"]["params"]["maxAge"], str(30 * 86400))
            self.assertTrue(f["fsWatcherEnabled"])
        self.assertIn(".~lock.*#", local.ignores["nas-drive"][0])

    def test_second_machine_joins_existing_nas_folder(self):
        nas = FakeApi(NAS, devices=[PC], folders=[{
            "id": "nas-drive", "path": "/var/syncthing/Drive",
            "devices": [{"deviceID": NAS}, {"deviceID": PC}]}])
        laptop = FakeApi(LAPTOP)
        setup.configure(self.cfg, laptop, nas, nas_address="nas-remoto", hostname="portatil")

        self.assertEqual(ids(nas.folders["nas-drive"]), sorted([NAS, PC, LAPTOP]))
        self.assertIn(("PATCH", "/rest/config/folders/nas-drive"), nas.calls)
        # PCs only talk to the NAS (hub), never to each other.
        self.assertEqual(ids(laptop.folders["nas-drive"]), sorted([LAPTOP, NAS]))
        self.assertNotIn(PC, laptop.devices)

    def test_is_idempotent(self):
        local, nas = FakeApi(PC), FakeApi(NAS)
        for _ in range(2):
            setup.configure(self.cfg, local, nas, nas_address="nas.lan", hostname="sobremesa")
        self.assertEqual(ids(nas.folders["nas-drive"]), sorted([PC, NAS]))
        self.assertEqual(ids(local.folders["nas-drive"]), sorted([PC, NAS]))

    def test_refuses_to_reuse_folder_id_with_other_path(self):
        local = FakeApi(PC, folders=[{"id": "nas-drive", "path": "/otra/carpeta", "devices": []}])
        with self.assertRaises(SystemExit):
            setup.configure(self.cfg, local, FakeApi(NAS), nas_address="nas.lan", hostname="x")


class SshHostnameTest(unittest.TestCase):
    def test_reads_hostname_from_ssh_config(self):
        class P:
            returncode = 0
            stdout = "user usuario\nhostname 192.168.1.126\nport 22\n"
        self.assertEqual(setup.ssh_hostname("nas", runner=lambda *a, **k: P()), "192.168.1.126")


if __name__ == "__main__":
    unittest.main()
