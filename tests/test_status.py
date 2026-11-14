import unittest

from nasdrive.status import summarize

IDLE = {"state": "idle", "needTotalItems": 0, "pullErrors": 0, "errors": 0}


def s(**kw):
    args = dict(paused=False, folder=IDLE, folder_errors=[], nas_connected=True,
                upload_pending=0, conflicts=[], error=None)
    args.update(kw)
    return summarize(**args)


class SummarizeTest(unittest.TestCase):
    def test_synced(self):
        r = s()
        self.assertEqual(r["state"], "sincronizado")
        self.assertEqual(r["text"], "Todo sincronizado")

    def test_paused_wins(self):
        self.assertEqual(s(paused=True, nas_connected=False)["state"], "pausado")

    def test_engine_error(self):
        r = s(error="Syncthing no responde", folder=None)
        self.assertEqual(r["state"], "error")
        self.assertIn("Syncthing no responde", r["detail"])

    def test_folder_errors(self):
        r = s(folder_errors=[{"path": "a.txt", "error": "permission denied"}])
        self.assertEqual(r["state"], "error")
        self.assertIn("1 archivo", r["text"])

    def test_syncing_with_counts(self):
        r = s(folder={**IDLE, "state": "syncing", "needTotalItems": 3}, upload_pending=2)
        self.assertEqual(r["state"], "sincronizando")
        self.assertEqual(r["download_pending"], 3)
        self.assertEqual(r["upload_pending"], 2)

    def test_upload_pending_counts_as_syncing(self):
        self.assertEqual(s(upload_pending=4)["state"], "sincronizando")

    def test_offline_queues_changes(self):
        r = s(nas_connected=False, upload_pending=5)
        self.assertEqual(r["state"], "sin_conexion")
        self.assertIn("5 cambios", r["text"])

    def test_offline_beats_conflicts(self):
        self.assertEqual(s(nas_connected=False, conflicts=[{"label": "x"}])["state"], "sin_conexion")

    def test_conflicts(self):
        r = s(conflicts=[{"label": "a"}, {"label": "b"}])
        self.assertEqual(r["state"], "conflictos")
        self.assertEqual(r["text"], "2 conflictos")
        self.assertEqual(len(r["conflicts"]), 2)


if __name__ == "__main__":
    unittest.main()
