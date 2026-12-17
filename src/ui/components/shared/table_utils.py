from typing import Optional, Sequence

from PySide6.QtWidgets import QHeaderView, QTableWidget


def make_columns_resizable(table: QTableWidget, widths: Optional[Sequence[int]] = None,
                           stretch_last: bool = True, min_width: int = 40) -> None:
    """Every column of the table can be dragged to any width.

    A column set to "Stretch" or "ResizeToContents" cannot be dragged, which made some columns resize
    and others not. Here every column is Interactive; `widths` are only the starting widths, and the
    last column (if `stretch_last`) takes up the space that is left over.
    """
    header = table.horizontalHeader()
    header.setSectionsMovable(False)
    header.setMinimumSectionSize(min_width)
    for col in range(table.columnCount()):
        header.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
    if widths:
        for col, width in enumerate(widths):
            if col < table.columnCount() and width:
                table.setColumnWidth(col, width)
    header.setStretchLastSection(stretch_last)
