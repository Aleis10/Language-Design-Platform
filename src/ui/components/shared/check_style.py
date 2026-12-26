import os

_TICK = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../../assets/icons/tick.svg")).replace("\\", "/")


def check_style(text_color):    # white box, black tick
    return (f"QCheckBox {{ color: {text_color}; background: transparent; spacing: 6px; }}"
            "QCheckBox::indicator { width: 14px; height: 14px; background: #ffffff;"
            " border: 1px solid #777777; border-radius: 3px; }"
            f'QCheckBox::indicator:checked {{ image: url("{_TICK}"); }}')
