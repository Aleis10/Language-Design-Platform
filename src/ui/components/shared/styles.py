import os


def apply_page_style(widget, module_file: str, qss_name: str) -> bool:
    """Give a page its stylesheet: <folder of the page>/style/<qss_name>.

    Call it as apply_page_style(self, __file__, "history_page.qss") from the page's own file.
    Returns False (and changes nothing) if the stylesheet file is missing."""
    path = os.path.join(os.path.dirname(os.path.abspath(module_file)), "style", qss_name)
    if not os.path.exists(path):
        return False
    with open(path, "r", encoding="utf-8") as handle:
        widget.setStyleSheet(handle.read())
    return True
