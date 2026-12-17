import os

# The project folder (the one that contains `assets/`). It is found by walking up from this file until a
# folder with `assets` in it is found, so it still works if files are moved to another folder again.
# (Counting folders up with os.path.dirname breaks silently as soon as a file moves one folder deeper.)


def find_project_root(start: str = "") -> str:
    here = os.path.dirname(os.path.abspath(start or __file__))
    folder = here
    for _ in range(10):
        if os.path.isdir(os.path.join(folder, "assets")):
            return folder
        parent = os.path.dirname(folder)
        if parent == folder:
            break
        folder = parent
    # not found: the layout this project had when it was written (src/ui/components/<group>/file.py)
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(here))))


PROJECT_ROOT = find_project_root()
ASSETS_DIR = os.path.join(PROJECT_ROOT, "assets")
ICON_DIR = os.path.join(ASSETS_DIR, "icons")
