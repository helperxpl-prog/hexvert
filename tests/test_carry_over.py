"""Settings, keys, memory and history from before the rename arrive intact."""
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import carry_over, paths


@unittest.skipIf(os.name == "nt", "uses the Linux folder layout")
class CarryOverTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.old_cfg, self.old_data = root / "cfg/bt-7274", root / "data/bt-7274"
        (self.old_cfg / "memory").mkdir(parents=True)
        (self.old_cfg / "logs").mkdir()
        (self.old_data / "data").mkdir(parents=True)
        (self.old_data / "undo/blobs").mkdir(parents=True)
        env = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(root / "cfg"), "XDG_DATA_HOME": str(root / "data")})
        env.start()
        self.addCleanup(env.stop)
        plat = mock.patch("sys.platform", "linux")
        plat.start()
        self.addCleanup(plat.stop)
        carry_over._checked.clear()
        self.addCleanup(carry_over._checked.clear)

        self.write(self.old_cfg / "api_keys.json", {
            "gemini_api_key": "k", "active_titan": "northstar", "assistant_name": "BT-7274", "user_name": "Pilot",
            "pilot_lock_enabled": False, "bt_suite": {"titan_override_sec": 30, "vault_dir": "/v"}})
        self.write(self.old_cfg / "memory/long_term.json", {
            "identity": {"name": {"value": "Asha"}},
            "relationships": {"pilot": {"value": "User is the Pilot. Mutual trust and tactical synergy."}},
            "notes": {"game": {"value": "Likes Titanfall 2"}}})
        (self.old_cfg / ".keystore").write_bytes(b"secret-key")
        os.chmod(self.old_cfg / ".keystore", 0o600)
        (self.old_cfg / "secrets.enc").write_text('{"scheme": "fernet"}')
        (self.old_cfg / ".env").write_text("# note\nBT_HA_TOKEN=abc\nGEMINI_API_KEY=x\n")
        (self.old_cfg / "logs/bt7274.log").write_text("old")
        blob = self.old_data / "undo/blobs/a.bin"
        blob.write_bytes(b"\0\1")
        self.write(self.old_data / "undo/index.json", [{"blob": str(blob)}])
        self.write(self.old_data / "data/routines.json", [{"name": "Work", "steps": ["open code", "titan tone"]}])
        with sqlite3.connect(self.old_data / "data/bt_tasks.db") as db:
            db.execute("CREATE TABLE tasks (id INTEGER, title TEXT, linked_titan TEXT NOT NULL DEFAULT '')")
            db.execute("INSERT INTO tasks VALUES (1, 'Call Ion support', 'legion')")
        db.close()

    @staticmethod
    def write(path, data):
        path.write_text(json.dumps(data), encoding="utf-8")

    def test_old_chats_read_like_the_new_app(self):
        with sqlite3.connect(self.old_data / "data/bt_chats.db") as db:
            db.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, session TEXT, role TEXT, name TEXT, text TEXT, at TEXT)")
            db.executemany("INSERT INTO messages (role, name, text) VALUES (?, ?, ?)", [
                ("ai", "SCORCH", "Pilot, BT-7274 is ready."), ("ai", "BT-7274", "BT here."),
                ("you", "You", "tell Pilot Joe about BT")])
        db.close()
        data = paths.get_user_data_dir()
        with sqlite3.connect(data / "data/hexvert_chats.db") as db:
            rows = db.execute("SELECT name, text FROM messages ORDER BY id").fetchall()
        db.close()
        self.assertEqual(rows, [("KILN", "Operator, Hexvert is ready."), ("HEXVERT", "Hexvert here."),
                                ("You", "tell Pilot Joe about BT")])

    def test_everything_arrives_under_the_new_names(self):
        before = {p: p.read_bytes() for p in self.old_cfg.parent.parent.rglob("*") if p.is_file()}
        cfg, data = paths.get_user_config_dir(), paths.get_user_data_dir()

        keys = json.loads((cfg / "api_keys.json").read_text())
        self.assertEqual(keys, {"gemini_api_key": "k", "active_unit": "quill", "assistant_name": "Hexvert",
                                "user_name": "Operator", "owner_lock_enabled": False,
                                "suite": {"unit_override_sec": 30, "vault_dir": "/v"}})
        memory = json.loads((cfg / "memory/long_term.json").read_text())
        self.assertEqual(memory["identity"]["name"]["value"], "Asha")
        self.assertEqual(memory["notes"]["game"]["value"], "Likes Titanfall 2")     # the user's own words
        self.assertNotIn("Pilot", json.dumps(memory["relationships"]))
        self.assertEqual((cfg / ".keystore").read_bytes(), b"secret-key")
        self.assertEqual((cfg / ".keystore").stat().st_mode & 0o777, 0o600)
        self.assertIn("\nHEXVERT_HA_TOKEN=abc\nGEMINI_API_KEY=x", (cfg / ".env").read_text())
        self.assertFalse((cfg / "logs/bt7274.log").exists())
        self.assertEqual(json.loads((data / "undo/index.json").read_text())[0]["blob"], str(data / "undo/blobs/a.bin"))
        self.assertEqual(json.loads((data / "data/routines.json").read_text())[0]["steps"], ["open code", "unit tempo"])
        db = sqlite3.connect(data / "data/hexvert_tasks.db")
        self.addCleanup(db.close)
        self.assertEqual(db.execute("SELECT title, linked_unit FROM tasks").fetchall(), [("Call Ion support", "anvil")])
        self.assertEqual({p: p.read_bytes() for p in before}, before, "the old folders were changed")

    def test_runs_once_and_never_replaces_newer_files(self):
        cfg = self.old_cfg.with_name("hexvert")
        cfg.mkdir()
        self.write(cfg / "api_keys.json", {"gemini_api_key": "newer"})
        self.assertEqual(paths.get_user_config_dir(), cfg)
        self.assertIn("newer", (cfg / "api_keys.json").read_text())
        self.assertTrue((cfg / "secrets.enc").exists())
        (cfg / "secrets.enc").unlink()
        carry_over._checked.clear()
        paths.get_user_config_dir()
        self.assertFalse((cfg / "secrets.enc").exists(), "a deleted file came back")

    def test_a_fresh_install_copies_nothing(self):
        import shutil
        shutil.rmtree(self.old_cfg)
        self.assertEqual(list(paths.get_user_config_dir().iterdir()), [])


if __name__ == "__main__":
    unittest.main()
