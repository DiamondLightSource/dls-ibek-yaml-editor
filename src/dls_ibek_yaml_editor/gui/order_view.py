"""Every entity in file order, which is the IOC's startup order."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QModelIndex, Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QAbstractItemView, QListWidget, QListWidgetItem, QWidget
from ruamel.yaml.comments import CommentedMap

from .commands import DocumentModel

COMMENTED_COLOUR = Qt.GlobalColor.gray
TIP = (
    "The entities in file order, which is the IOC's startup order. Drag one "
    "to move it, even between entities of other types. Click to show it in "
    "its table."
)


class OrderList(QListWidget):
    """A list of the document's entities; dragging one moves it in the file."""

    def __init__(self, parent: QWidget, on_click: Callable[[CommentedMap], None]):
        super().__init__(parent)
        self.model_: DocumentModel | None = None
        self.current_type: str | None = None
        self.setToolTip(TIP)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.model().rowsMoved.connect(self._on_dropped)
        self.itemClicked.connect(
            lambda item: on_click(item.data(Qt.ItemDataRole.UserRole))
        )

    def set_model(self, model: DocumentModel | None) -> None:
        self.model_ = model
        if model is not None:
            model.structureChanged.connect(self.refresh)
            model.valueChanged.connect(lambda *_: self.refresh())
        self.refresh()

    def set_current_type(self, name: str | None) -> None:
        self.current_type = name
        self.refresh()

    def refresh(self) -> None:
        self.blockSignals(True)
        selected = self.currentItem()
        chosen = selected.data(Qt.ItemDataRole.UserRole) if selected else None
        self.clear()
        model = self.model_
        if model is not None:
            document = model.document
            for position, entity in enumerate(document.entities):
                item = QListWidgetItem(self._label(position, entity))
                item.setData(Qt.ItemDataRole.UserRole, entity)
                if document.is_commented(entity):
                    item.setForeground(COMMENTED_COLOUR)
                if document.entity_type(entity) == self.current_type:
                    font = QFont()
                    font.setBold(True)
                    item.setFont(font)
                self.addItem(item)
                if entity is chosen:
                    self.setCurrentItem(item)
        self.blockSignals(False)

    def _label(self, position: int, entity: CommentedMap) -> str:
        assert self.model_ is not None
        document = self.model_.document
        type_name = document.entity_type(entity)
        label = f"{position + 1}. {type_name}"
        entity_type = self.model_.catalogue.get(type_name)
        names = entity_type.id_params if entity_type else ["name"]
        for key in [*names, "name"]:
            value = entity.get(key)
            if value not in (None, ""):
                label += f"  {value}"
                break
        if document.is_commented(entity):
            label = "# " + label
        return label

    def select_entity(self, entity: CommentedMap) -> None:
        for row in range(self.count()):
            item = self.item(row)
            if item.data(Qt.ItemDataRole.UserRole) is entity:
                self.blockSignals(True)
                self.setCurrentItem(item)
                self.blockSignals(False)
                self.scrollToItem(item)
                return

    def _on_dropped(
        self, _parent: QModelIndex, start: int, _end: int, _dest: QModelIndex, row: int
    ) -> None:
        # Qt gives the row the item was dropped before, counted before the move
        dest = row - 1 if row > start else row
        # rebuilding the list mid-drop is unsafe, so apply it afterwards
        QTimer.singleShot(0, lambda: self.move_entity(start, dest))

    def move_entity(self, source: int, dest: int) -> None:
        """Move the entity at ``source`` in the file to ``dest``."""
        model = self.model_
        if model is None:
            return
        count = len(model.document.entities)
        if 0 <= source < count and 0 <= dest < count:
            entity = model.document.entities[source]
            model.move(source, dest)
            self.refresh()
            self.select_entity(entity)
