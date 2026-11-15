import os, sys, tempfile, unittest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(ROOT, "src"))

from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QColor, QDropEvent, QImage
from PySide6.QtWidgets import QApplication, QHeaderView, QTableWidget

import ui.components.glyph_audio as glyph_audio
from PySide6.QtWidgets import QWidget


class _AudioStub(QWidget):
    def __init__(self, *a, **k):
        super().__init__()

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *a, **k: None


glyph_audio.GlyphAudioWidget = _AudioStub

from database.db_Manager import Database_Manager
from database.lexicon_db import LexiconRepository
from ui.components import lexicon_image as li
from ui.components.table_utils import make_columns_resizable
from ui.pages import lexicon_page as lp

app = QApplication.instance() or QApplication([])


def make_picture(path, w=900, h=600, colour="#cc3333"):
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor(colour))
    assert img.save(path)
    return path


class ImageHelpers(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_import_shrinks_and_stays_inside_the_project(self):
        src = make_picture(os.path.join(self.dir, "big.jpg"), 2000, 1000)
        stored = li.import_image(src, self.dir)
        self.assertTrue(stored.startswith("images/raster/lex_") and stored.endswith(".png"))
        out = QImage(os.path.join(self.dir, stored))
        self.assertEqual(max(out.width(), out.height()), li.MAX_SIDE)
        self.assertEqual(out.width(), 2 * out.height())                  # same shape
        small = make_picture(os.path.join(self.dir, "small.png"), 100, 80)
        out = QImage(os.path.join(self.dir, li.import_image(small, self.dir)))
        self.assertEqual((out.width(), out.height()), (100, 80))         # small pictures are not enlarged

    def test_bad_file_is_refused(self):
        bad = os.path.join(self.dir, "x.png")
        with open(bad, "w") as f:
            f.write("not a picture")
        with self.assertRaises(ValueError):
            li.import_image(bad, self.dir)

    def test_delete_only_removes_pictures_this_feature_made(self):
        stored = li.import_image(make_picture(os.path.join(self.dir, "a.png")), self.dir)
        other = os.path.join(self.dir, "images", "raster", "mine.png")
        make_picture(other)
        outside = make_picture(os.path.join(self.dir, "outside.png"))
        self.assertTrue(li.delete_image_file(self.dir, stored))
        self.assertFalse(os.path.exists(os.path.join(self.dir, stored)))
        self.assertFalse(li.delete_image_file(self.dir, "images/raster/mine.png"))   # not made here
        self.assertFalse(li.delete_image_file(self.dir, "../outside.png"))
        self.assertFalse(li.delete_image_file(self.dir, outside))                  # absolute paths are never deleted
        self.assertFalse(li.delete_image_file(self.dir, ""))
        self.assertTrue(os.path.exists(other) and os.path.exists(outside))

    def test_thumbnail_and_resolve(self):
        stored = li.import_image(make_picture(os.path.join(self.dir, "a.png")), self.dir)
        pix = li.thumbnail(self.dir, stored, 48)
        self.assertEqual(max(pix.width(), pix.height()), 48)
        self.assertIs(li.thumbnail(self.dir, stored, 48), pix)                      # cached
        self.assertIsNone(li.thumbnail(self.dir, "images/raster/missing.png", 48))
        self.assertIsNone(li.thumbnail(self.dir, "", 48))
        self.assertEqual(li.resolve_path(self.dir, stored), os.path.join(self.dir, stored))
        self.assertEqual(li.resolve_path(self.dir, "/abs/x.png"), "/abs/x.png")

    def test_picker_choose_remove_cancel_and_drop(self):
        picker = li.ImagePicker(self.dir)
        changes = []
        picker.changed.connect(lambda: changes.append(1))
        self.assertEqual(picker.value(), "")
        self.assertFalse(picker.btn_remove.isEnabled())
        a = make_picture(os.path.join(self.dir, "a.png"))
        self.assertTrue(picker.set_file(a))
        first = picker.value()
        self.assertTrue(picker.btn_remove.isEnabled())
        self.assertFalse(picker.preview.pixmap().isNull())
        b = make_picture(os.path.join(self.dir, "b.png"), colour="#3366cc")
        self.assertTrue(picker.set_file(b))                                       # a second pick replaces the first
        self.assertEqual(picker.new_files_not_used(), [first])
        bad = os.path.join(self.dir, "bad.png")
        with open(bad, "w") as f:
            f.write("nope")
        before = picker.value()
        self.assertFalse(picker.set_file(bad))
        self.assertEqual(picker.value(), before)
        picker.clear()
        self.assertEqual(picker.value(), "")
        self.assertEqual(len(changes), 3)                                           # pick, pick, clear
        # drop a file onto the box
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(a)])
        drop = QDropEvent(QPointF(5, 5), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        picker.dropEvent(drop)
        self.assertTrue(picker.value().startswith("images/raster/lex_"))
        # cancelling removes every copy made
        files = [os.path.join(self.dir, s) for s in picker._imported]
        self.assertTrue(all(os.path.exists(f) for f in files))
        picker.discard_new_files()
        self.assertFalse(any(os.path.exists(f) for f in files))


class TableUtils(unittest.TestCase):
    def test_every_column_is_draggable(self):
        t = QTableWidget(0, 4)
        t.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        t.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        make_columns_resizable(t, widths=[100, 120, 140, 0])
        hdr = t.horizontalHeader()
        for col in range(4):
            self.assertEqual(hdr.sectionResizeMode(col), QHeaderView.ResizeMode.Interactive)
        self.assertEqual([t.columnWidth(c) for c in range(3)], [100, 120, 140])
        self.assertTrue(hdr.stretchLastSection())


class LexiconPageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database_Manager(os.path.join(self.tmp.name, "t.db"))
        with self.db.get_connection() as c:
            c.execute("INSERT INTO languages (id, name) VALUES ('L','T');")
        self.lex = LexiconRepository(self.db)
        self.page = lp.LexiconPage(self.lex, "L", session_dir=self.tmp.name)
        self.page.resize(1100, 600)
        self.page.show()

    def tearDown(self):
        self.page.close()
        self.tmp.cleanup()

    def add(self, head, meaning="m", image=""):
        return self.lex.add_entry("L", head, meaning, english_translation=head + "-en", image_path=image)

    def stored_picture(self, name="p.png"):
        return li.import_image(make_picture(os.path.join(self.tmp.name, name)), self.tmp.name)

    def test_no_dictionary_wording_and_new_columns(self):
        from PySide6.QtWidgets import QLabel
        self.assertIn("Lexicon", [l.text() for l in self.page.findChildren(QLabel)])
        self.assertFalse(any("ictionary" in l.text() for l in self.page.findChildren(QLabel)))
        headers = [self.page.table.horizontalHeaderItem(c).text() for c in range(self.page.table.columnCount())]
        self.assertEqual(headers[:3], ["Headword", "Image", "IPA"])
        self.assertTrue(self.page.table.isColumnHidden(lp.COL_ID))

    def test_every_lexicon_column_can_be_resized(self):
        hdr = self.page.table.horizontalHeader()
        for col in range(self.page.table.columnCount()):
            self.assertEqual(hdr.sectionResizeMode(col), QHeaderView.ResizeMode.Interactive)
        before = self.page.table.columnWidth(lp.COL_MEANING)
        hdr.resizeSection(lp.COL_MEANING, before + 80)
        self.assertEqual(self.page.table.columnWidth(lp.COL_MEANING), before + 80)
        hdr.resizeSection(lp.COL_HEADWORD, 200)
        self.assertEqual(self.page.table.columnWidth(lp.COL_HEADWORD), 200)

    def test_resized_widths_survive_a_refresh(self):
        self.add("kor")
        self.page.refresh_table()
        self.page.table.horizontalHeader().resizeSection(lp.COL_ENGLISH, 333)
        self.page._on_search("k")
        self.assertEqual(self.page.table.columnWidth(lp.COL_ENGLISH), 333)

    def test_thumbnail_shows_and_rows_grow_only_with_pictures(self):
        self.add("kor")
        self.page.refresh_table()
        self.assertEqual(self.page.table.rowHeight(0), 30)
        self.assertTrue(self.page.table.item(0, lp.COL_IMAGE).icon().isNull())
        self.add("mia", image=self.stored_picture())
        self.page.refresh_table()
        self.assertEqual(self.page.table.rowCount(), 2)
        rows = {self.page.table.item(r, lp.COL_HEADWORD).text(): r for r in range(2)}
        self.assertTrue(self.page.table.item(rows["kor"], lp.COL_IMAGE).icon().isNull())
        self.assertFalse(self.page.table.item(rows["mia"], lp.COL_IMAGE).icon().isNull())
        self.assertEqual(self.page.table.rowHeight(0), lp.ROW_WITH_IMAGE)
        self.assertEqual(self.page.table.rowHeight(1), lp.ROW_WITH_IMAGE)

    def test_missing_picture_file_does_not_break_the_table(self):
        self.add("kor", image="images/raster/lex_gone.png")
        self.page.refresh_table()
        self.assertTrue(self.page.table.item(0, lp.COL_IMAGE).icon().isNull())
        self.assertEqual(self.page._image_path_of_row(0), "")

    def test_selected_id_uses_the_hidden_id_column(self):
        eid = self.add("kor")
        self.page.refresh_table()
        self.page.table.selectRow(0)
        self.assertEqual(self.page._selected_id(), eid)
        self.assertEqual(self.page._selected_entry()["headword"], "kor")

    def test_double_click_opens_the_edit_dialog_for_that_row(self):
        self.add("kor")
        self.add("mia")
        self.page.refresh_table()
        opened = []
        original = lp._EntryDialog.exec
        lp._EntryDialog.exec = lambda dlg: (opened.append(dlg.input_headword.text()), 0)[1]
        try:
            row = [r for r in range(2) if self.page.table.item(r, 0).text() == "mia"][0]
            self.page._on_double_click(row, lp.COL_MEANING)
        finally:
            lp._EntryDialog.exec = original
        self.assertEqual(opened, ["mia"])

    def test_clicking_a_picture_opens_the_preview_and_double_click_there_does_not_edit(self):
        self.add("kor", image=self.stored_picture())
        self.page.refresh_table()
        shown, edited = [], []
        original_prev = lp.ImagePreviewDialog.exec
        original_dlg = lp._EntryDialog.exec
        lp.ImagePreviewDialog.exec = lambda dlg: (shown.append(dlg.windowTitle()), 0)[1]
        lp._EntryDialog.exec = lambda dlg: (edited.append(1), 0)[1]
        try:
            self.page._on_cell_clicked(0, lp.COL_IMAGE)
            self.page._on_cell_clicked(0, lp.COL_MEANING)
            self.page._on_double_click(0, lp.COL_IMAGE)
        finally:
            lp.ImagePreviewDialog.exec = original_prev
            lp._EntryDialog.exec = original_dlg
        self.assertEqual((shown, edited), (["kor"], []))

    def test_add_dialog_saves_the_picture(self):
        src = make_picture(os.path.join(self.tmp.name, "src.png"))
        original = lp._EntryDialog.exec

        def fake_exec(dlg):
            dlg.input_headword.setText("kor")
            dlg.input_meaning.setText("dog")
            dlg.image_picker.set_file(src)
            dlg.image_picker.set_file(src)                       # picked twice: the first copy must be cleaned up
            dlg.accept()
            return lp.QDialog.DialogCode.Accepted
        lp._EntryDialog.exec = fake_exec
        try:
            self.assertTrue(lp.add_entry_via_dialog(self.page, self.lex, "L", self.page.audio_dir, self.page.data_dir))
        finally:
            lp._EntryDialog.exec = original
        entry = self.lex.get_all_entries("L")[0]
        self.assertTrue(entry["image_path"].startswith("images/raster/lex_"))
        files = os.listdir(os.path.join(self.tmp.name, "images", "raster"))
        self.assertEqual([f for f in files if f.startswith("lex_")], [os.path.basename(entry["image_path"])])

    def test_cancelled_dialog_keeps_no_picture(self):
        src = make_picture(os.path.join(self.tmp.name, "src.png"))
        original = lp._EntryDialog.exec

        def fake_exec(dlg):
            dlg.image_picker.set_file(src)
            dlg.reject()
            return lp.QDialog.DialogCode.Rejected
        lp._EntryDialog.exec = fake_exec
        try:
            self.assertFalse(lp.add_entry_via_dialog(self.page, self.lex, "L", self.page.audio_dir, self.page.data_dir))
        finally:
            lp._EntryDialog.exec = original
        folder = os.path.join(self.tmp.name, "images", "raster")
        self.assertEqual([f for f in os.listdir(folder) if f.startswith("lex_")] if os.path.isdir(folder) else [], [])

    def test_edit_replaces_and_removes_pictures(self):
        old = self.stored_picture("old.png")
        eid = self.add("kor", image=old)
        self.page.refresh_table()
        self.page.table.selectRow(0)
        src = make_picture(os.path.join(self.tmp.name, "new.png"), colour="#2244aa")
        original = lp._EntryDialog.exec
        state = {}

        def fake_exec(dlg):
            self.assertEqual(dlg.image_picker.value(), old)             # the dialog starts with the current picture
            dlg.image_picker.set_file(src)
            state["new"] = dlg.image_picker.value()
            dlg.accept()
            return lp.QDialog.DialogCode.Accepted
        lp._EntryDialog.exec = fake_exec
        try:
            self.page._edit_entry()
        finally:
            lp._EntryDialog.exec = original
        self.assertEqual(self.lex.get_all_entries("L")[0]["image_path"], state["new"])
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, old)))     # the replaced picture is deleted
        self.assertTrue(os.path.exists(os.path.join(self.tmp.name, state["new"])))
        # now remove it
        self.page.refresh_table()
        self.page.table.selectRow(0)

        def remove_exec(dlg):
            dlg.image_picker.clear()
            dlg.accept()
            return lp.QDialog.DialogCode.Accepted
        lp._EntryDialog.exec = remove_exec
        try:
            self.page._edit_entry()
        finally:
            lp._EntryDialog.exec = original
        self.assertEqual(self.lex.get_all_entries("L")[0]["image_path"], "")
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, state["new"])))

    def test_delete_entry_removes_its_picture(self):
        stored = self.stored_picture()
        self.add("kor", image=stored)
        self.page.refresh_table()
        self.page.table.selectRow(0)
        original = lp.QMessageBox.question
        lp.QMessageBox.question = staticmethod(lambda *a, **k: lp.QMessageBox.StandardButton.Yes)
        try:
            self.page._delete_entry()
        finally:
            lp.QMessageBox.question = original
        self.assertEqual(self.lex.get_all_entries("L"), [])
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, stored)))

    def test_old_project_gets_the_new_column(self):
        path = os.path.join(self.tmp.name, "old.db")
        import sqlite3
        conn = sqlite3.connect(path)
        conn.executescript("""
            CREATE TABLE languages (id TEXT PRIMARY KEY, name TEXT NOT NULL, language_type TEXT);
            CREATE TABLE lexicon (id TEXT PRIMARY KEY, language_id TEXT NOT NULL, headword TEXT NOT NULL, meaning TEXT NOT NULL,
                                  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
            INSERT INTO languages (id, name) VALUES ('L','Old');
            INSERT INTO lexicon (id, language_id, headword, meaning) VALUES ('e1','L','kor','dog');
        """)
        conn.commit()
        conn.close()
        lex = LexiconRepository(Database_Manager(path))
        entry = lex.get_all_entries("L")[0]
        self.assertEqual((entry["headword"], entry.get("image_path")), ("kor", None))
        lex.update_entry("e1", image_path="images/raster/lex_x.png")
        self.assertEqual(lex.get_all_entries("L")[0]["image_path"], "images/raster/lex_x.png")


if __name__ == "__main__":
    unittest.main()
