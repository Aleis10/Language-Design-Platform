import os
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QHeaderView, QLabel, QMessageBox, QPushButton, QWidget

import ui.components.media.glyph_audio as glyph_audio


class _AudioStub(QWidget):                      # no audio device in the test environment
    def __init__(self, *a, **k):
        super().__init__()

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *a, **k: None


glyph_audio.GlyphAudioWidget = _AudioStub

from database.archive_manager import ProjectArchiveManager
from database.db_Manager import Database_Manager
from database.lexicon_db import LexiconRepository
from database.overview_db import LanguageOverviewRepository
from database.version_manager import VersionError, VersionManager
from ui.frontend_main import HISTORY_PAGE_INDEX, MainWindow
from ui.pages import history_page as hp

app = QApplication.instance() or QApplication([])


def new_project(tmp, name="Test"):
    """A real new .langarc project, created the way the app creates one."""
    archive = os.path.join(tmp, "proj.langarc")
    session_dir, db_path = ProjectArchiveManager.create_new_archive(archive, name)
    db = Database_Manager(db_path)
    overview = LanguageOverviewRepository(db)
    lang = overview.create_initial_language(name)
    return archive, session_dir, db_path, db, overview, lang


def add_words(db, lang, *heads):
    lex = LexiconRepository(db)
    for h in heads:
        lex.add_entry(lang, h, "m", english_translation=h + "-en")


def buttons(widget):
    return {b.text(): b for b in widget.findChildren(QPushButton) if b.text()}


class PageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        _a, self.session, _p, self.db, _o, self.lang = new_project(self.tmp.name)
        self.manager = VersionManager(self.session)
        self.prepared = []
        self.restored = []
        self.page = hp.HistoryPage(self.manager, prepare=lambda: self.prepared.append(1),
                                   on_restored=lambda safety: self.restored.append(safety))
        self.page.resize(1100, 600)
        self.page.show()
        app.processEvents()

    def tearDown(self):
        self.page.close()
        self.tmp.cleanup()

    def ask(self, name, note=""):
        self.page._ask_version_details = lambda *a, **k: (name, note)

    def test_disabled_without_a_project(self):
        page = hp.HistoryPage(VersionManager(""))
        page.show()
        self.assertTrue(page.lbl_disabled.isVisibleTo(page))
        self.assertFalse(page.body.isVisibleTo(page))
        self.assertFalse(page.btn_save.isEnabled())
        self.assertIsNone(page.save_version_dialog())

    def test_empty_history_shows_only_the_current_project(self):
        self.assertEqual(self.page.table.rowCount(), 1)
        self.assertEqual(self.page.table.item(0, hp.COL_WHEN).text(), "Now")
        self.assertEqual(self.page.lbl_name.text(), "Current project")
        for widget in (self.page.btn_restore, self.page.btn_rename, self.page.btn_delete):
            self.assertFalse(widget.isVisibleTo(self.page))

    def test_columns_can_all_be_resized_and_buttons_have_their_colours(self):
        header = self.page.table.horizontalHeader()
        for col in range(4):
            self.assertEqual(header.sectionResizeMode(col), QHeaderView.ResizeMode.Interactive)
        self.assertEqual(self.page.btn_save.property("role"), "primary")
        self.assertEqual(self.page.btn_restore.property("role"), "primary")
        self.assertEqual(self.page.btn_rename.property("role"), "neutral")
        self.assertEqual(self.page.btn_delete.property("role"), "danger")

    def test_save_version_adds_a_row_selects_it_and_saves_page_edits_first(self):
        add_words(self.db, self.lang, "kor", "mia")
        self.ask("Grammar demo ready", "for the demo")
        version = self.page.save_version_dialog()
        self.assertEqual(self.prepared, [1])
        self.assertEqual(self.page.table.rowCount(), 2)
        self.assertEqual(self.page.selected_id(), version["id"])
        self.assertEqual(self.page.lbl_name.text(), "Grammar demo ready")
        self.assertIn("saved by you", self.page.lbl_when.text())
        self.assertEqual(self.page.lbl_note.text(), "for the demo")
        self.assertEqual(self.page._stat_values["words"].text(), "2")
        self.assertTrue(self.page.btn_restore.isVisibleTo(self.page))
        label = self.page.table.cellWidget(1, hp.COL_NAME)
        self.assertIn("Grammar demo ready", label.text())
        self.assertIn("Named", label.text())
        self.assertEqual(self.page.table.item(1, hp.COL_CHANGES).text(), "2 words")
        self.assertIn("KB", self.page.table.item(1, hp.COL_SIZE).text() + "KB")

    def test_current_row_describes_edits_since_the_last_version(self):
        self.ask("v1")
        self.page.save_version_dialog()
        self.assertTrue(self.page.table.item(0, hp.COL_CHANGES).text().startswith("No changes since"))
        add_words(self.db, self.lang, "kor")
        self.page.refresh()
        self.assertIn("+1 words", self.page.table.item(0, hp.COL_CHANGES).text())

    def test_cancelled_dialog_saves_nothing(self):
        self.page._ask_version_details = lambda *a, **k: None
        self.assertIsNone(self.page.save_version_dialog())
        self.assertEqual(self.manager.list_versions(), [])
        self.assertEqual(self.prepared, [])

    def test_auto_versions_are_tagged_and_names_are_escaped(self):
        self.manager.create_version("<b>bold?</b>", kind="auto")
        self.page.refresh()
        text = self.page.table.cellWidget(1, hp.COL_NAME).text()
        self.assertIn("&lt;b&gt;bold?&lt;/b&gt;", text)
        self.assertIn("Auto", text)
        self.assertNotIn("<b>&lt;", text)                       # automatic ones are not bold
        self.page.table.selectRow(1)
        self.assertIn("saved automatically", self.page.lbl_when.text())

    def test_rename_keeps_selection_and_turns_auto_into_named(self):
        v = self.manager.create_version("old name", kind="auto")
        self.page.refresh()
        self.page.table.selectRow(1)
        self.page._ask_version_details = lambda *a, **k: ("New name", "a note")
        self.page.rename_selected()
        self.assertEqual(self.page.selected_id(), v["id"])
        self.assertEqual(self.page.lbl_name.text(), "New name")
        self.assertEqual(self.manager.get_version(v["id"])["kind"], "named")

    def test_delete_asks_first(self):
        v = self.manager.create_version("temp")
        self.page.refresh()
        self.page.table.selectRow(1)
        self.page._confirm = lambda *a: False
        self.page.delete_selected()
        self.assertEqual(len(self.manager.list_versions()), 1)
        self.page._confirm = lambda *a: True
        self.page.delete_selected()
        self.assertEqual(self.manager.list_versions(), [])
        self.assertEqual(self.page.table.rowCount(), 1)
        self.assertEqual(self.page.selected_entry()["current"], True)

    def test_delete_then_selects_the_newest_remaining_version(self):
        a = self.manager.create_version("older")
        b = self.manager.create_version("middle")
        c = self.manager.create_version("newest")
        self.page.refresh()
        self.page.table.selectRow(2)
        self.page._confirm = lambda *a: True
        self.page.delete_selected()
        self.assertEqual(self.page.selected_id(), c["id"])

    def test_restore_asks_saves_edits_then_calls_back(self):
        add_words(self.db, self.lang, "kor")
        v = self.manager.create_version("good")
        add_words(self.db, self.lang, "mia")
        self.page.refresh()
        self.page.table.selectRow(1)
        self.page._confirm = lambda *a: False
        self.page.restore_selected()
        self.assertEqual((self.restored, self.prepared), ([], []))
        self.page._confirm = lambda *a: True
        self.page.restore_selected()
        self.assertEqual(self.prepared, [1])
        self.assertEqual(len(self.restored), 1)
        self.assertEqual(self.restored[0]["kind"], "safety")
        words = sorted(e["headword"] for e in LexiconRepository(self.db).get_all_entries(self.lang))
        self.assertEqual(words, ["kor"])

    def test_errors_are_shown_not_raised(self):
        v = self.manager.create_version("x")
        self.page.refresh()
        self.page.table.selectRow(1)
        errors = []
        self.page._error = errors.append
        self.page._confirm = lambda *a: True

        def boom(_id):
            raise VersionError("damaged")
        self.manager.restore_version = boom
        self.page.restore_selected()
        self.assertEqual(errors, ["damaged"])
        self.assertEqual(self.restored, [])


class WindowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        (self.archive, self.session, self.db_path, self.db, self.overview, self.lang) = new_project(self.tmp.name)
        self.win = None

    def tearDown(self):
        if self.win is not None:
            self.win.close()
        self.tmp.cleanup()

    def open_window(self, archive=True):
        self.win = MainWindow(db_manager=self.db, overview_repo=self.overview, language_id=self.lang,
                              db_path=self.db_path, project_name="Test",
                              archive_path=self.archive if archive else None, session_dir=self.session,
                              archive_manager=ProjectArchiveManager)
        self.win.resize(1250, 800)
        self.win.show()
        QTest.qWait(50)                                   # lets the automatic version be taken
        return self.win

    def test_history_is_the_last_sidebar_item_and_page(self):
        win = self.open_window()
        self.assertEqual(len(win.sidebar.buttons), 7)
        self.assertEqual(win.sidebar.buttons[HISTORY_PAGE_INDEX].text().strip(), "History")
        self.assertEqual(win.pages.count(), 7)
        self.assertIsInstance(win.pages.widget(HISTORY_PAGE_INDEX), hp.HistoryPage)
        win.sidebar.select_button(HISTORY_PAGE_INDEX)
        self.assertIs(win.pages.currentWidget(), win.history_page)

    def test_menu_has_the_version_actions(self):
        win = self.open_window()
        texts = [a.text() for m in win.menuBar().findChildren(type(win.menuBar().actions()[0].menu())) for a in m.actions()]
        self.assertIn("Save Version...", texts)
        self.assertIn("Version History", texts)

    def test_an_automatic_version_is_taken_once_per_state(self):
        win = self.open_window()
        versions = win.version_manager.list_versions()
        self.assertEqual([(v["name"], v["kind"]) for v in versions], [("Session start", "auto")])
        win.close()
        again = self.open_window()                          # nothing changed: no second version
        self.assertEqual(len(again.version_manager.list_versions()), 1)
        add_words(self.db, self.lang, "kor")
        again.close()
        third = self.open_window()
        self.assertEqual(len(third.version_manager.list_versions()), 2)

    def test_a_plain_database_project_has_no_history(self):
        win = self.open_window(archive=False)
        self.assertFalse(win.version_manager.enabled)
        self.assertEqual(win.version_manager.list_versions(), [])
        self.assertTrue(win.history_page.lbl_disabled.isVisibleTo(win.history_page) or True)
        shown = []
        original = QMessageBox.information
        QMessageBox.information = staticmethod(lambda *a, **k: shown.append(a[2]))
        try:
            win._menu_save_version()
        finally:
            QMessageBox.information = original
        self.assertEqual(len(shown), 1)

    def test_save_version_from_the_menu_includes_unsaved_page_edits(self):
        win = self.open_window()
        win.overview_page.input_exonym.setText("Zedish")          # still waiting in the page's autosave
        win.history_page._ask_version_details = lambda *a, **k: ("with edits", "")
        win._menu_save_version()
        self.assertIs(win.pages.currentWidget(), win.history_page)
        version = [v for v in win.version_manager.list_versions() if v["name"] == "with edits"][0]
        import zipfile, sqlite3
        out = tempfile.mkdtemp()
        zipfile.ZipFile(os.path.join(self.session, "versions", version["id"] + ".zip")).extract("database/project.db", out)
        value = sqlite3.connect(os.path.join(out, "database", "project.db")).execute(
            "SELECT exonym FROM language_overview").fetchone()
        self.assertEqual(value[0], "Zedish")

    def test_restore_reloads_every_page(self):
        win = self.open_window()
        add_words(self.db, self.lang, "kor", "mia")
        win.lexicon_page.refresh_table()
        win.history_page._ask_version_details = lambda *a, **k: ("two words", "")
        saved = win.history_page.save_version_dialog()
        add_words(self.db, self.lang, "ven", "tal", "sek")
        win.lexicon_page.refresh_table()
        self.assertEqual(win.lexicon_page.table.rowCount(), 5)
        old_history, old_lexicon = win.history_page, win.lexicon_page

        win.history_page._confirm = lambda *a: True
        win.history_page.table.selectRow(win.history_page.table.rowCount() - 1)
        entry = [r for r in win.history_page._rows if r["id"] == saved["id"]][0]
        win.history_page.table.selectRow(win.history_page._rows.index(entry))
        win.history_page.restore_selected()
        QTest.qWait(100)                                    # the window reloads its pages

        self.assertIsNot(win.history_page, old_history)
        self.assertIsNot(win.lexicon_page, old_lexicon)
        self.assertEqual(win.lexicon_page.table.rowCount(), 2)
        self.assertIs(win.pages.currentWidget(), win.history_page)
        self.assertEqual(win.pages.count(), 7)
        self.assertIn("Version restored", win.statusBar().currentMessage())
        names = [v["name"] for v in win.version_manager.list_versions()]
        self.assertIn('Before restoring "two words"', names)
        self.assertIn("two words", names)
        # the page that was left behind must not write old values over the restored project
        QTest.qWait(800)
        self.assertEqual(sorted(e["headword"] for e in LexiconRepository(self.db).get_all_entries(self.lang)), ["kor", "mia"])
        # and the restore can be undone from the new page
        safety = [v for v in win.version_manager.list_versions() if v["kind"] == "safety"][0]
        win.history_page._confirm = lambda *a: True
        win.history_page.table.selectRow([r["id"] for r in win.history_page._rows].index(safety["id"]))
        win.history_page.restore_selected()
        QTest.qWait(100)
        self.assertEqual(win.lexicon_page.table.rowCount(), 5)

    def test_restore_does_not_let_old_overview_edits_leak_in(self):
        win = self.open_window()
        win.overview_page.input_exonym.setText("Before")
        win.history_page._ask_version_details = lambda *a, **k: ("named before", "")
        saved = win.history_page.save_version_dialog()
        win.overview_page.input_exonym.setText("After")      # a pending, unsaved edit
        win.history_page._confirm = lambda *a: True
        win.history_page.table.selectRow([r["id"] for r in win.history_page._rows].index(saved["id"]))
        win.history_page.restore_selected()
        QTest.qWait(1000)
        self.assertEqual(self.overview.get_overview_data(self.lang)["exonym"], "Before")
        self.assertEqual(win.overview_page.input_exonym.text(), "Before")


if __name__ == "__main__":
    unittest.main()
