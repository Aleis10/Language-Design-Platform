from PySide6.QtGui import QColor, QPalette

PAPER, WHITE, INK, NAVY, INDIGO = "#dfe1e3", "#eceded", "#1f2328", "#1e2a44", "#3f51b5"


def light_palette():    # ignores system theme
    role = QPalette.ColorRole
    palette = QPalette()
    colors = {
        role.Window: PAPER, role.WindowText: INK, role.Base: WHITE, role.AlternateBase: PAPER,
        role.Text: INK, role.Button: WHITE, role.ButtonText: INK, role.BrightText: "#ffffff",
        role.Highlight: INDIGO, role.HighlightedText: "#ffffff", role.ToolTipBase: WHITE,
        role.ToolTipText: INK, role.PlaceholderText: "#888888", role.Link: INDIGO,
    }
    for key, value in colors.items():
        palette.setColor(key, QColor(value))
    for key in (role.WindowText, role.Text, role.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, key, QColor("#8a9099"))
    return palette
