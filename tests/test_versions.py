import json
import os
import sqlite3
import sys
import tempfile
import unittest
import zipfile
from datetime import datetime

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))

from database.db_Manager import Database_Manager
from database.glyph_db import GlyphRepository
from database.grammar_db import GrammarRepository
from database.lexicon_db import LexiconRepository
from database.overview_db import LanguageOverviewRepository
from database import version_manager as vm
from database.version_manager import VersionError, VersionManager


def make_project(root):
    """A working folder laid out like an opened .langarc, with some content."""
    for folder in ("database", "audio/glyphs", "audio/lexicon", "images/svg", "images/raster"):
        os.makedirs(os.path.join(root, folder), exist_ok=True)
    with open(os.path.join(root, "manifest.json"), "w") as f:
        json.dump({"project_name": "Test", "db_path": "database/project.db"}, f)
    db = Database_Manager(os.path.join(root, "database", "project.db"))
    overview = LanguageOverviewRepository(db)
    lang = overview.create_initial_language("Test")
    return db, lang


def add_words(db, lang, *heads):
    lex = LexiconRepository(db)
    return [lex.add_entry(lang, h, "m", english_translation=h + "-en") for h in heads]


def words(db, lang):
    return sorted(e["headword"] for e in LexiconRepository(db).get_all_entries(lang))


class Formatting(unittest.TestCase):
    def test_when(self):
        now = datetime(2026, 12, 17, 15, 0, 0)
        self.assertEqual(vm.format_when("2026-12-17 14:20:00", now), "Today 14:20")
        self.assertEqual(vm.format_when("2026-12-16 19:40:00", now), "Yesterday 19:40")
        self.assertEqual(vm.format_when("2026-12-14 09:12:00", now), "Mon 09:12")
        self.assertEqual(vm.format_when("2026-11-02 09:12:00", now), "2 Nov 2026")
        self.assertEqual(vm.format_when("nonsense", now), "nonsense")

    def test_size_and_change_text(self):
        self.assertEqual(vm.format_size(900), "900 B")
        self.assertEqual(vm.format_size(2048), "2 KB")
        self.assertEqual(vm.format_size(3 * 1024 * 1024), "3.0 MB")
        self.assertEqual(vm.describe_change({"words": 5, "glyphs": 2, "rules": 1, "exceptions": 0},
                                            {"words": 17, "glyphs": 2, "rules": 4, "exceptions": 0}), "+12 words, +3 rules")
        self.assertEqual(vm.describe_change({"words": 5, "glyphs": 2, "rules": 1, "exceptions": 0},
                                            {"words": 5, "glyphs": 0, "rules": 1, "exceptions": 0}), "-2 glyphs")
        self.assertEqual(vm.describe_change(None, {"words": 120, "glyphs": 18, "rules": 0, "exceptions": 0}), "120 words, 18 glyphs")
        self.assertEqual(vm.describe_change(None, {}), "Empty project")
        same = {"words": 1, "glyphs": 1, "rules": 1, "exceptions": 1}
        self.assertEqual(vm.describe_change(same, same), "No change in counts")


class Manager(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.db, self.lang = make_project(self.root)
        self.vm = VersionManager(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_enabled_only_for_a_real_project_folder(self):
        self.assertTrue(self.vm.enabled)
        self.assertFalse(VersionManager("").enabled)
        with tempfile.TemporaryDirectory() as empty:
            manager = VersionManager(empty)
            self.assertFalse(manager.enabled)
            with self.assertRaises(VersionError):
                manager.create_version("x")
            self.assertIsNone(manager.auto_snapshot())
            self.assertEqual(manager.list_versions(), [])

    def test_create_list_and_summary(self):
        add_words(self.db, self.lang, "kor", "mia")
        v1 = self.vm.create_version("First draft", "my note")
        add_words(self.db, self.lang, "ven", "tal", "sek")
        v2 = self.vm.create_version("More words")
        listed = self.vm.list_versions()
        self.assertEqual([v["name"] for v in listed], ["More words", "First draft"])      # newest first
        self.assertEqual((listed[0]["change"], listed[1]["change"]), ("+3 words", "2 words"))
        self.assertEqual(listed[1]["note"], "my note")
        self.assertEqual((v1["kind"], v2["stats"]["words"]), ("named", 5))
        self.assertTrue(listed[0]["when"].startswith("Today"))
        self.assertGreater(listed[0]["size"], 0)
        self.assertTrue(os.path.isfile(os.path.join(self.root, "versions", v1["id"] + ".zip")))

    def test_default_name_and_blank_names(self):
        v = self.vm.create_version("   ")
        self.assertTrue(v["name"].startswith("Version "))

    def test_version_contains_database_media_and_not_other_versions(self):
        add_words(self.db, self.lang, "kor")
        with open(os.path.join(self.root, "images", "raster", "lex_a.png"), "wb") as f:
            f.write(b"PNGDATA")
        self.vm.create_version("one")
        v2 = self.vm.create_version("two")
        names = zipfile.ZipFile(os.path.join(self.root, "versions", v2["id"] + ".zip")).namelist()
        self.assertIn("database/project.db", names)
        self.assertIn("images/raster/lex_a.png", names)
        self.assertIn("manifest.json", names)
        self.assertFalse(any(n.startswith("versions/") or ".restore" in n for n in names))
        self.assertFalse(any(n.endswith(("-wal", "-shm", "-journal")) for n in names))

    def test_snapshot_database_is_a_valid_copy_of_that_moment(self):
        add_words(self.db, self.lang, "kor")
        v = self.vm.create_version("one")
        add_words(self.db, self.lang, "mia")
        with tempfile.TemporaryDirectory() as out:
            zipfile.ZipFile(os.path.join(self.root, "versions", v["id"] + ".zip")).extract("database/project.db", out)
            rows = sqlite3.connect(os.path.join(out, "database", "project.db")).execute("SELECT headword FROM lexicon").fetchall()
        self.assertEqual(rows, [("kor",)])

    def test_current_summary(self):
        self.assertEqual(self.vm.current_summary()["change"], "No versions saved yet")
        add_words(self.db, self.lang, "kor")
        self.vm.create_version("a")
        info = self.vm.current_summary()
        self.assertFalse(info["edited"])
        self.assertTrue(info["change"].startswith("No changes since Today"))
        add_words(self.db, self.lang, "mia", "ven")
        info = self.vm.current_summary()
        self.assertTrue(info["edited"])
        self.assertIn("Edited since Today", info["change"])
        self.assertIn("+2 words", info["change"])
        self.assertEqual(info["stats"]["words"], 3)

    def test_editing_a_word_without_changing_counts_is_noticed(self):
        (eid,) = add_words(self.db, self.lang, "kor")
        self.vm.create_version("a")
        LexiconRepository(self.db).update_entry(eid, meaning="changed")
        info = self.vm.current_summary()
        self.assertTrue(info["edited"])
        self.assertNotIn("+", info["change"])

    def test_a_new_picture_counts_as_a_change(self):
        self.vm.create_version("a")
        with open(os.path.join(self.root, "images", "raster", "lex_x.png"), "wb") as f:
            f.write(b"x")
        self.assertTrue(self.vm.current_summary()["edited"])

    def test_auto_snapshot_only_when_something_changed(self):
        first = self.vm.auto_snapshot("Session start")
        self.assertEqual((first["kind"], first["name"]), ("auto", "Session start"))
        self.assertIsNone(self.vm.auto_snapshot("Session start"))            # nothing changed since
        add_words(self.db, self.lang, "kor")
        self.assertIsNotNone(self.vm.auto_snapshot("Session start"))
        self.assertEqual(len(self.vm.list_versions()), 2)

    def test_automatic_versions_are_pruned_but_named_ones_are_kept(self):
        manager = VersionManager(self.root, max_auto=3)
        named = manager.create_version("keep me")
        for i in range(6):
            add_words(self.db, self.lang, f"w{i}")
            manager.auto_snapshot(f"auto {i}")
        versions = manager.list_versions()
        self.assertEqual(len([v for v in versions if v["kind"] == "auto"]), 3)
        self.assertEqual([v["name"] for v in versions if v["kind"] == "auto"], ["auto 5", "auto 4", "auto 3"])
        self.assertIn(named["id"], [v["id"] for v in versions])
        for i in range(5):
            add_words(self.db, self.lang, f"x{i}")
            manager.create_version(f"before {i}", kind="safety")
        self.assertEqual(len([v for v in manager.list_versions() if v["kind"] == "safety"]), 3)
        self.assertEqual(len([v for v in manager.list_versions() if v["kind"] == "auto"]), 3)

    def test_rename_and_note_and_keep(self):
        v = self.vm.auto_snapshot("Session start")
        renamed = self.vm.rename_version(v["id"], name="Milestone", note="before the demo")
        self.assertEqual((renamed["name"], renamed["note"], renamed["kind"]), ("Milestone", "before the demo", "named"))
        again = self.vm.rename_version(v["id"], name="   ")                     # blank names are ignored
        self.assertEqual(again["name"], "Milestone")
        self.assertEqual(self.vm.rename_version(v["id"], note="")["note"], "")
        with self.assertRaises(VersionError):
            self.vm.rename_version("missing", name="x")

    def test_delete(self):
        v = self.vm.create_version("gone")
        self.vm.delete_version(v["id"])
        self.assertEqual(self.vm.list_versions(), [])
        self.assertFalse(os.path.exists(os.path.join(self.root, "versions", v["id"] + ".zip")))
        with self.assertRaises(VersionError):
            self.vm.delete_version(v["id"])

    def test_damaged_or_half_deleted_versions_are_skipped(self):
        v = self.vm.create_version("ok")
        folder = os.path.join(self.root, "versions")
        with open(os.path.join(folder, "bad.json"), "w") as f:
            f.write("{not json")
        with open(os.path.join(folder, "orphan.json"), "w") as f:
            json.dump({"name": "no zip"}, f)
        self.assertEqual([x["id"] for x in self.vm.list_versions()], [v["id"]])

    def test_restore_brings_back_the_project_and_saves_the_current_state_first(self):
        add_words(self.db, self.lang, "kor", "mia")
        with open(os.path.join(self.root, "images", "raster", "lex_old.png"), "wb") as f:
            f.write(b"OLD")
        v1 = self.vm.create_version("Good state")
        add_words(self.db, self.lang, "ven")
        os.remove(os.path.join(self.root, "images", "raster", "lex_old.png"))
        with open(os.path.join(self.root, "images", "raster", "lex_new.png"), "wb") as f:
            f.write(b"NEW")
        self.assertEqual(words(self.db, self.lang), ["kor", "mia", "ven"])

        safety = self.vm.restore_version(v1["id"])

        self.assertEqual(words(self.db, self.lang), ["kor", "mia"])
        self.assertTrue(os.path.exists(os.path.join(self.root, "images", "raster", "lex_old.png")))
        self.assertFalse(os.path.exists(os.path.join(self.root, "images", "raster", "lex_new.png")))
        self.assertEqual((safety["kind"], safety["name"]), ("safety", 'Before restoring "Good state"'))
        self.assertEqual(safety["stats"]["words"], 3)
        names = [v["name"] for v in self.vm.list_versions()]
        self.assertEqual(names, ['Before restoring "Good state"', "Good state"])     # the versions survive the restore
        self.assertFalse(os.path.exists(os.path.join(self.root, ".restore_tmp")))
        self.assertFalse(os.path.exists(os.path.join(self.root, ".restore_old")))

        # and the restore can be undone
        self.vm.restore_version(safety["id"])
        self.assertEqual(words(self.db, self.lang), ["kor", "mia", "ven"])
        self.assertTrue(os.path.exists(os.path.join(self.root, "images", "raster", "lex_new.png")))
        self.assertFalse(os.path.exists(os.path.join(self.root, "images", "raster", "lex_old.png")))

    def test_restore_removes_files_that_were_not_in_the_version(self):
        v = self.vm.create_version("empty")
        with open(os.path.join(self.root, "audio", "lexicon", "later.wav"), "wb") as f:
            f.write(b"x")
        self.vm.restore_version(v["id"])
        self.assertFalse(os.path.exists(os.path.join(self.root, "audio", "lexicon", "later.wav")))

    def test_old_database_is_upgraded_by_the_repositories_after_a_restore(self):
        v = self.vm.create_version("a")
        self.vm.restore_version(v["id"])
        LexiconRepository(Database_Manager(self.vm.db_path)).add_entry(self.lang, "k", "m")      # still usable

    def test_damaged_version_is_refused_and_nothing_changes(self):
        add_words(self.db, self.lang, "kor")
        v = self.vm.create_version("a")
        with open(os.path.join(self.root, "versions", v["id"] + ".zip"), "wb") as f:
            f.write(b"this is not a zip")
        add_words(self.db, self.lang, "mia")
        with self.assertRaises(VersionError):
            self.vm.restore_version(v["id"])
        self.assertEqual(words(self.db, self.lang), ["kor", "mia"])

    def test_version_without_a_database_is_refused_and_nothing_changes(self):
        add_words(self.db, self.lang, "kor")
        v = self.vm.create_version("a")
        path = os.path.join(self.root, "versions", v["id"] + ".zip")
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("manifest.json", "{}")
        with self.assertRaises(VersionError):
            self.vm.restore_version(v["id"])
        self.assertEqual(words(self.db, self.lang), ["kor"])
        self.assertTrue(os.path.exists(self.vm.db_path))

    def test_version_with_unsafe_paths_is_refused(self):
        v = self.vm.create_version("a")
        path = os.path.join(self.root, "versions", v["id"] + ".zip")
        with zipfile.ZipFile(path, "a") as zf:
            zf.writestr("../escape.txt", "no")
        with self.assertRaises(VersionError):
            self.vm.restore_version(v["id"])
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(self.root), "escape.txt")))

    def test_versions_travel_inside_the_archive(self):
        from database.archive_manager import ProjectArchiveManager
        add_words(self.db, self.lang, "kor")
        v = self.vm.create_version("travels")
        archive = os.path.join(self.root, "..", "copy.langarc")
        ProjectArchiveManager.save_archive(self.root, archive, "Test")
        try:
            names = zipfile.ZipFile(archive).namelist()
            self.assertIn(f"versions/{v['id']}.zip", names)
            self.assertIn(f"versions/{v['id']}.json", names)
        finally:
            os.remove(archive)


if __name__ == "__main__":
    unittest.main()
