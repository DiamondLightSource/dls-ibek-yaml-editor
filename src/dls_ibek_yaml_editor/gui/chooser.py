"""Choose an IOC from a services repository."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..service import Service

COLUMNS = ["IOC", "Generic IOC", "Version", "ioc.yaml"]


def split_image(image: str | None) -> tuple[str, str]:
    """The generic IOC's name and tag from an image reference."""
    if not image:
        return "", ""
    name, _, tag = image.rpartition(":")
    if "/" in tag or not name:  # a registry port, not a tag
        name, tag = image, ""
    return name.rsplit("/", 1)[-1].removesuffix("-runtime"), tag


class ServiceChooser(QDialog):
    """A filterable list of a repository's services; double-click to open."""

    def __init__(self, parent: QWidget | None, root: Path, services: list[Service]):
        super().__init__(parent)
        self.setWindowTitle(f"Choose an IOC: {root}")
        self.services = services
        self.chosen: Service | None = None

        self.filter = QLineEdit(self)
        self.filter.setPlaceholderText("Filter by name or generic IOC")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._apply_filter)
        self.show_all = QCheckBox("Show services without an IOC image", self)
        self.show_all.toggled.connect(self._apply_filter)
        top = QHBoxLayout()
        top.addWidget(self.filter, 1)
        top.addWidget(self.show_all)

        self.table = QTableWidget(len(services), len(COLUMNS), self)
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.doubleClicked.connect(self.accept)
        for row, service in enumerate(services):
            generic, tag = split_image(service.image)
            exists = service.has_ioc_yaml()
            cells = [service.name, generic, tag, "yes" if exists else "new"]
            for column, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setToolTip(service.image or str(service.path))
                if not exists:
                    item.setForeground(Qt.GlobalColor.gray)
                self.table.setItem(row, column, item)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(True)

        self.count = QLabel(self)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Open
            | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.open_button = buttons.button(QDialogButtonBox.StandardButton.Open)
        bottom = QHBoxLayout()
        bottom.addWidget(self.count, 1)
        bottom.addWidget(buttons)

        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.table)
        layout.addLayout(bottom)
        self.table.itemSelectionChanged.connect(self._update_button)
        self.filter.returnPressed.connect(self._open_only_match)
        self._apply_filter()
        self.resize(QSize(800, 600))
        self.filter.setFocus()

    def visible_rows(self) -> list[int]:
        return [
            r for r in range(self.table.rowCount()) if not self.table.isRowHidden(r)
        ]

    def _apply_filter(self) -> None:
        words = self.filter.text().lower().split()
        for row, service in enumerate(self.services):
            text = f"{service.name} {service.image or ''}".lower()
            shown = all(w in text for w in words) and (
                self.show_all.isChecked() or service.image is not None
            )
            self.table.setRowHidden(row, not shown)
        rows = self.visible_rows()
        self.count.setText(f"{len(rows)} of {len(self.services)} services")
        selected = self.table.selectionModel().selectedRows()
        if rows and (not selected or self.table.isRowHidden(selected[0].row())):
            self.table.selectRow(rows[0])
        self._update_button()

    def _selected(self) -> Service | None:
        selected = self.table.selectionModel().selectedRows()
        if not selected or self.table.isRowHidden(selected[0].row()):
            return None
        return self.services[selected[0].row()]

    def _update_button(self) -> None:
        self.open_button.setEnabled(self._selected() is not None)

    def _open_only_match(self) -> None:
        if self._selected() is not None:
            self.accept()

    def accept(self) -> None:
        self.chosen = self._selected()
        if self.chosen is not None:
            super().accept()
