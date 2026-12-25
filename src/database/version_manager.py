"""Saved versions of a project (snapshots) and restoring them.

A version is a zip of the project's working folder (database, audio, pictures, fonts ...) plus a small
JSON file that describes it. Versions live in `<working folder>/versions/`, so they are packed into the
.langarc together with the rest of the project and travel with it.

There is no Qt in here, so all of it can be tested without a window.
"""
import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
import uuid
import zipfile
from datetime import datetime
from typing import Any, Dict, List, Optional

VERSIONS_DIR = "versions"
DB_RELATIVE = os.path.join("database", "project.db")
KIND_NAMED = "named"        # saved by the user, never removed automatically
KIND_AUTO = "auto"          # taken when a project is opened
KIND_SAFETY = "safety"      # taken just before a restore (or a merge)
AUTO_KINDS = (KIND_AUTO, KIND_SAFETY)
MAX_AUTO = 10               # how many automatic versions of each kind are kept
_SKIP_SUFFIXES = ("-journal", "-wal", "-shm")
_TEMP_FOLDERS = (".restore_tmp", ".restore_old")

# what is counted for the summary of a version: label -> table
STAT_TABLES = {"words": "lexicon", "glyphs": "glyphs", "rules": "grammar_rules", "exceptions": "grammar_irregulars"}


class VersionError(Exception):
    """Something the user should be told about (a missing version, a damaged file ...)."""


def format_when(created_at: str, now: Optional[datetime] = None) -> str:
    """'Today 14:20', 'Yesterday 19:40', 'Mon 09:12' (this week) or '17 Dec 2026'."""
    now = now or datetime.now()
    try:
        moment = datetime.strptime(created_at, "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return created_at or ""
    days = (now.date() - moment.date()).days
    clock = moment.strftime("%H:%M")
    if days == 0:
        return f"Today {clock}"
    if days == 1:
        return f"Yesterday {clock}"
    if 1 < days < 7:
        return f"{moment.strftime('%a')} {clock}"
    return moment.strftime("%d %b %Y").lstrip("0")


def format_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.0f} KB"
    return f"{size / (1024 * 1024):.1f} MB"


def describe_change(previous: Optional[Dict[str, int]], stats: Dict[str, int]) -> str:
    """'+12 words, 3 rules' compared with the version before; the totals for the very first one."""
    labels = list(STAT_TABLES)
    if previous is None:
        parts = [f"{stats.get(k, 0)} {k}" for k in labels if stats.get(k, 0)]
        return ", ".join(parts) or "Empty project"
    parts = []
    for key in labels:
        delta = stats.get(key, 0) - previous.get(key, 0)
        if delta:
            parts.append(f"{delta:+d} {key}")
    return ", ".join(parts) or "No change in counts"


class VersionManager:
    def __init__(self, session_dir: str, max_auto: int = MAX_AUTO):
        self.session_dir = os.path.abspath(session_dir) if session_dir else ""
        self.max_auto = max_auto

    # ------------------------------------------------------------------ basics
    @property
    def db_path(self) -> str:
        return os.path.join(self.session_dir, DB_RELATIVE)

    @property
    def versions_path(self) -> str:
        return os.path.join(self.session_dir, VERSIONS_DIR)

    @property
    def enabled(self) -> bool:
        """Versions need a project folder with database/project.db (an .langarc project)."""
        return bool(self.session_dir) and os.path.isfile(self.db_path)

    def _zip_path(self, version_id: str) -> str:
        return os.path.join(self.versions_path, f"{version_id}.zip")

    def _json_path(self, version_id: str) -> str:
        return os.path.join(self.versions_path, f"{version_id}.json")

    def _require_enabled(self) -> None:
        if not self.enabled:
            raise VersionError("Versions need a project opened from a .langarc file.")

    # ------------------------------------------------------------------ reading the project
    def _media_files(self) -> List[str]:
        """Every file of the project except the database, other versions and temporary files."""
        found = []
        for root, dirs, files in os.walk(self.session_dir):
            rel_root = os.path.relpath(root, self.session_dir)
            top = rel_root.split(os.sep)[0]
            if top in (VERSIONS_DIR,) + _TEMP_FOLDERS:
                dirs[:] = []
                continue
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for name in files:
                if name.endswith(_SKIP_SUFFIXES):
                    continue
                rel = os.path.normpath(os.path.join(rel_root, name))
                if rel != DB_RELATIVE:
                    found.append(rel)
        return sorted(found)

    def current_stats(self) -> Dict[str, int]:
        stats = {key: 0 for key in STAT_TABLES}
        if not self.enabled:
            return stats
        conn = sqlite3.connect(self.db_path)
        try:
            for key, table in STAT_TABLES.items():
                try:
                    stats[key] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                except sqlite3.Error:
                    stats[key] = 0                        # a table an older project does not have yet
        finally:
            conn.close()
        return stats

    def fingerprint(self) -> str:
        """Changes whenever the content of the project changes (database rows, or a file added/removed)."""
        digest = hashlib.sha256()
        conn = sqlite3.connect(self.db_path)
        try:
            for line in conn.iterdump():
                digest.update(line.encode("utf-8", "replace"))
        finally:
            conn.close()
        for rel in self._media_files():
            digest.update(rel.encode("utf-8", "replace"))
            digest.update(str(os.path.getsize(os.path.join(self.session_dir, rel))).encode())
        return digest.hexdigest()

    # ------------------------------------------------------------------ listing
    def list_versions(self) -> List[Dict[str, Any]]:
        """Newest first. Each entry has id, name, note, kind, created_at, size, stats, fingerprint, and
        'change' (what differs from the version before it) and 'when' (for display)."""
        versions: List[Dict[str, Any]] = []
        if os.path.isdir(self.versions_path):
            for name in os.listdir(self.versions_path):
                if not name.endswith(".json"):
                    continue
                vid = name[:-5]
                if not os.path.isfile(self._zip_path(vid)):
                    continue                              # description without its zip
                try:
                    with open(self._json_path(vid), "r", encoding="utf-8") as f:
                        meta = json.load(f)
                except (OSError, ValueError):
                    continue
                meta["id"] = vid
                meta["size"] = os.path.getsize(self._zip_path(vid))
                versions.append(meta)
        versions.sort(key=lambda v: (v.get("created_at", ""), v["id"]), reverse=True)
        for i, version in enumerate(versions):
            older = versions[i + 1]["stats"] if i + 1 < len(versions) else None
            version["change"] = describe_change(older, version.get("stats", {}))
            version["when"] = format_when(version.get("created_at", ""))
        return versions

    def get_version(self, version_id: str) -> Dict[str, Any]:
        for version in self.list_versions():
            if version["id"] == version_id:
                return version
        raise VersionError("This version no longer exists.")

    def current_summary(self) -> Dict[str, Any]:
        """The 'Current project' row: its counts and how it differs from the newest version."""
        versions = self.list_versions()
        stats = self.current_stats()
        if not versions:
            return {"stats": stats, "change": "No versions saved yet", "edited": True}
        newest = versions[0]
        edited = self.fingerprint() != newest.get("fingerprint")
        if edited:
            change = f"Edited since {newest['when']}"
            counts = describe_change(newest["stats"], stats)
            if counts != "No change in counts":
                change += f": {counts}"
        else:
            change = f"No changes since {newest['when']}"
        return {"stats": stats, "change": change, "edited": edited}

    # ------------------------------------------------------------------ creating
    def create_version(self, name: str = "", note: str = "", kind: str = KIND_NAMED,
                       edited_by: str = "") -> Dict[str, Any]:
        self._require_enabled()
        os.makedirs(self.versions_path, exist_ok=True)
        now = datetime.now()
        vid = f"{now.strftime('%Y%m%d-%H%M%S-%f')}-{uuid.uuid4().hex[:6]}"
        stats = self.current_stats()
        fingerprint = self.fingerprint()
        zip_path = self._zip_path(vid)
        tmp_db = tempfile.mkstemp(suffix=".db", dir=self.versions_path)[1]
        try:
            self._backup_database(tmp_db)                # a consistent copy, even if the database is in use
            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.write(tmp_db, DB_RELATIVE.replace(os.sep, "/"))
                for rel in self._media_files():
                    zf.write(os.path.join(self.session_dir, rel), rel.replace(os.sep, "/"))
        except Exception as exc:
            if os.path.exists(zip_path):
                os.remove(zip_path)
            raise VersionError(f"The version could not be saved: {exc}") from exc
        finally:
            if os.path.exists(tmp_db):
                os.remove(tmp_db)
        meta = {
            "name": (name or "").strip() or f"Version {now.strftime('%d %b %H:%M')}",
            "note": (note or "").strip(),
            "edited_by": (edited_by or "").strip(),
            "kind": kind,
            "created_at": now.strftime("%Y-%m-%d %H:%M:%S"),
            "stats": stats,
            "fingerprint": fingerprint,
        }
        with open(self._json_path(vid), "w", encoding="utf-8") as f:
            json.dump(meta, f, indent=2)
        self._prune_auto()
        return self.get_version(vid)

    def auto_snapshot(self, reason: str = "Session start", kind: str = KIND_AUTO) -> Optional[Dict[str, Any]]:
        """An automatic version, unless the project is exactly as in the newest version."""
        if not self.enabled:
            return None
        versions = self.list_versions()
        if versions and versions[0].get("fingerprint") == self.fingerprint():
            return None
        return self.create_version(name=reason, kind=kind)

    def _backup_database(self, target_path: str) -> None:
        source = sqlite3.connect(self.db_path)
        dest = sqlite3.connect(target_path)
        try:
            source.backup(dest)
        finally:
            dest.close()
            source.close()

    # ------------------------------------------------------------------ changing
    def rename_version(self, version_id: str, name: Optional[str] = None, note: Optional[str] = None,
                       edited_by: Optional[str] = None) -> Dict[str, Any]:
        self.get_version(version_id)
        with open(self._json_path(version_id), "r", encoding="utf-8") as f:
            meta = json.load(f)
        if name is not None and name.strip():
            meta["name"] = name.strip()
            if meta.get("kind") in AUTO_KINDS:
                meta["kind"] = KIND_NAMED               # a version you name yourself is kept
        if note is not None:
            meta["note"] = note.strip()
        if edited_by is not None:
            meta["edited_by"] = edited_by.strip()
        with open(self._json_path(version_id), "w", encoding="utf-8") as f:
            json.dump(meta, f, indent=2)
        return self.get_version(version_id)

    def delete_version(self, version_id: str) -> None:
        self.get_version(version_id)
        for path in (self._zip_path(version_id), self._json_path(version_id)):
            if os.path.exists(path):
                os.remove(path)

    def _prune_auto(self) -> None:
        for kind in AUTO_KINDS:
            same = [v for v in self.list_versions() if v.get("kind") == kind]
            for old in same[self.max_auto:]:
                self.delete_version(old["id"])

    # ------------------------------------------------------------------ restoring
    def restore_version(self, version_id: str) -> Dict[str, Any]:
        """Make the project exactly as it was in a version. The current state is saved as a new
        version first ("Before restoring ..."), which is returned, so a restore can be undone."""
        self._require_enabled()
        version = self.get_version(version_id)
        zip_path = self._zip_path(version_id)
        if not zipfile.is_zipfile(zip_path):
            raise VersionError("The file of this version is damaged.")

        safety = self.create_version(name=f'Before restoring "{version["name"]}"', kind=KIND_SAFETY)

        tmp = os.path.join(self.session_dir, ".restore_tmp")
        old = os.path.join(self.session_dir, ".restore_old")
        for folder in (tmp, old):
            shutil.rmtree(folder, ignore_errors=True)
        os.makedirs(tmp)
        try:
            self._extract(zip_path, tmp)
            self._check_database(os.path.join(tmp, DB_RELATIVE))
        except Exception as exc:
            shutil.rmtree(tmp, ignore_errors=True)
            raise VersionError(f"This version could not be read: {exc}") from exc

        keep = {VERSIONS_DIR, ".restore_tmp", ".restore_old"}
        os.makedirs(old)
        moved_out: List[str] = []
        moved_in: List[str] = []
        try:
            for item in os.listdir(self.session_dir):
                if item in keep:
                    continue
                shutil.move(os.path.join(self.session_dir, item), os.path.join(old, item))
                moved_out.append(item)
            for item in os.listdir(tmp):
                shutil.move(os.path.join(tmp, item), os.path.join(self.session_dir, item))
                moved_in.append(item)
        except Exception as exc:
            # put everything back the way it was
            for item in moved_in:
                target = os.path.join(self.session_dir, item)
                if os.path.isdir(target):
                    shutil.rmtree(target, ignore_errors=True)
                elif os.path.exists(target):
                    os.remove(target)
            for item in moved_out:
                shutil.move(os.path.join(old, item), os.path.join(self.session_dir, item))
            raise VersionError(f"The restore failed and nothing was changed: {exc}") from exc
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
            shutil.rmtree(old, ignore_errors=True)
        return safety

    @staticmethod
    def _extract(zip_path: str, target: str) -> None:
        base = os.path.abspath(target)
        with zipfile.ZipFile(zip_path, "r") as zf:
            for member in zf.infolist():
                destination = os.path.abspath(os.path.join(target, member.filename))
                if not destination.startswith(base + os.sep):
                    raise PermissionError(f"unsafe path in version: {member.filename}")
                zf.extract(member, target)

    @staticmethod
    def _check_database(path: str) -> None:
        if not os.path.isfile(path):
            raise ValueError("it has no database")
        conn = sqlite3.connect(path)
        try:
            result = conn.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            conn.close()
        if result != "ok":
            raise ValueError("its database is damaged")
