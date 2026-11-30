"""Every table on one page, in file order, each with a grab handle.

Each section is one run of consecutive entities of a type. A file that keeps
each type together has one section per type, like xeb's tables stacked; an
interleaved file has a section for each run, so the page reads like the file.
Dragging a section's handle moves its entities as a block.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QMimeData, QPoint, Qt, Signal
from PySide6.QtGui import (
    QDrag,
    QDragEnterEvent,
    QDragMoveEvent,
    QDropEvent,
    QFocusEvent,
    QMouseEvent,
    QResizeEvent,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from ruamel.yaml.comments import CommentedMap

from .commands import DocumentModel
from .table_model import BlockTableModel
from .table_view import TableView

if TYPE_CHECKING:
    from .main_window import MainWindow

SECTION_MIME = "application/x-dls-ibek-yaml-editor-section"


class SectionTable(TableView):
    """A section's table: no scrolling of its own, and it tells the page
    when it has focus, so the Edit menu acts on it."""

    def __init__(self, window: MainWindow, section: Section):
        super().__init__(window)
        self.section = section
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def focusInEvent(self, event: QFocusEvent) -> None:
        super().focusInEvent(event)
        self.section.page.set_current(self.section)

    def fit(self) -> None:
        """Be exactly as tall as the rows, so the page does the scrolling."""
        frame = 2 * self.frameWidth()
        height = self.horizontalHeader().height() + frame
        height += sum(self.rowHeight(r) for r in range(self.model().rowCount()))
        wide = self.verticalHeader().width() + self.horizontalHeader().length()
        if wide + frame > self.width():  # room for the horizontal scroll bar
            height += self.horizontalScrollBar().sizeHint().height()
        if height != self.height():
            self.setFixedHeight(height)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self.fit()  # a narrower table may now need its scroll bar


class Handle(QLabel):
    """The grab handle: drag it to move the section's entities as a block."""

    def __init__(self, section: Section):
        super().__init__("⠿")
        self.section = section
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip(
            "Drag to move these entities as a block. Dropping them next to "
            "entities of the same type joins the two tables."
        )
        self._press: QPoint | None = None

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self._press = event.position().toPoint()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._press is None or not self.section.table.rows:
            return
        if (event.position().toPoint() - self._press).manhattanLength() < 4:
            return
        self._press = None
        mime = QMimeData()
        mime.setData(SECTION_MIME, str(self.section.index()).encode())
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.setPixmap(self.section.header.grab())
        drag.exec(Qt.DropAction.MoveAction)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._press = None


class Section(QFrame):
    """A header (handle, collapse, type, add, remove) over one block's table."""

    def __init__(self, page: PageView, table: BlockTableModel, collapsed: bool):
        super().__init__()
        self.page = page
        self.table = table
        self.setFrameShape(QFrame.Shape.StyledPanel)
        # as tall as its contents, so a collapsed section is just its header
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 4)
        layout.setSpacing(2)

        self.header = QWidget()
        row = QHBoxLayout(self.header)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(Handle(self))
        self.arrow = QToolButton()
        self.arrow.setAutoRaise(True)
        self.arrow.clicked.connect(lambda: self.set_collapsed(not self.collapsed))
        row.addWidget(self.arrow)
        self.title = QLabel()
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        font = self.title.font()
        font.setBold(True)
        self.title.setFont(font)
        entity_type = table.entity_type
        if entity_type is not None:
            self.title.setToolTip(entity_type.description)
        else:
            self.title.setToolTip("Unknown to this generic IOC (read-only)")
        row.addWidget(self.title)
        row.addStretch()
        add = QToolButton()
        add.setText("+")
        add.setAutoRaise(True)
        add.setToolTip("Add a row at the end of this table")
        add.setEnabled(table.editable)
        add.clicked.connect(self._add_row)
        row.addWidget(add)
        remove = QToolButton()
        remove.setText("✕")
        remove.setAutoRaise(True)
        remove.setToolTip("Remove this table and its entities")
        remove.clicked.connect(lambda: page.remove_section(self))
        row.addWidget(remove)
        layout.addWidget(self.header)

        self.view = SectionTable(page.window_, self)
        self.view.setModel(table)
        self.view.resizeColumnsToContents()
        table.modelReset.connect(self._on_rows)
        table.rowsInserted.connect(self._on_rows)
        table.rowsRemoved.connect(self._on_rows)
        layout.addWidget(self.view)
        self.collapsed = collapsed
        self._on_rows()
        self.set_collapsed(collapsed)

    def index(self) -> int:
        return self.page.sections.index(self)

    def _on_rows(self) -> None:
        count = self.table.rowCount()
        self.title.setText(f"{self.table.type_name} ({count})")
        if self.table.entity_type is None:
            self.title.setStyleSheet("color: darkred")
        self.view.fit()

    def set_collapsed(self, collapsed: bool) -> None:
        self.collapsed = collapsed
        self.view.setVisible(not collapsed)
        self.arrow.setArrowType(
            Qt.ArrowType.RightArrow if collapsed else Qt.ArrowType.DownArrow
        )

    def _add_row(self) -> None:
        self.page.set_current(self)
        self.page.window_.insert_row(at_end=True)


class PageView(QScrollArea):
    """The sections, top to bottom in file order; drop a handle to move one."""

    rebuilt = Signal()

    def __init__(self, window: MainWindow):
        super().__init__(window)
        self.window_ = window
        self.model: DocumentModel | None = None
        self.sections: list[Section] = []
        self.current: Section | None = None
        self._signature: object = None
        self.setWidgetResizable(True)
        self.container = QWidget()
        self.layout_ = QVBoxLayout(self.container)
        self.layout_.setContentsMargins(4, 4, 4, 4)
        self.layout_.setSpacing(6)
        self.layout_.addStretch()
        self.setWidget(self.container)
        # drag events reach a scroll area through its viewport
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        # where a dragged section would land
        self.marker = QFrame(self.container)
        self.marker.setFrameShape(QFrame.Shape.HLine)
        self.marker.setLineWidth(3)
        self.marker.setStyleSheet("color: palette(highlight)")
        self.marker.hide()

    # ------------------------------------------------------------- building
    def set_model(self, model: DocumentModel | None) -> None:
        self.model = model
        self.current = None
        self._signature = None
        self.rebuild()

    def blocks(self) -> list[tuple[str, list[CommentedMap]]]:
        """The runs of consecutive entities of one type, in file order, then an
        empty block for each table that has no entities yet."""
        assert self.model is not None
        document = self.model.document
        runs: list[tuple[str, list[CommentedMap]]] = []
        for entity in document.entities:
            name = document.entity_type(entity)
            if runs and runs[-1][0] == name:
                runs[-1][1].append(entity)
            else:
                runs.append((name, [entity]))
        present = {name for name, _ in runs}
        runs += [(n, []) for n in self.model.type_order if n not in present]
        return runs

    def rebuild(self) -> None:
        """Make a section per block, if the blocks have changed."""
        if self.model is None:
            self._clear()
            self.rebuilt.emit()
            return
        blocks = self.blocks()
        signature = [(n, [id(e) for e in b]) for n, b in blocks]
        if signature == self._signature:
            return
        self._signature = signature
        # keep what is collapsed, which table has focus and the scroll position
        collapsed = {
            id(e) if s.table.rows else s.table.type_name
            for s in self.sections
            if s.collapsed
            for e in (s.table.rows or [None])
        }
        focus = self._focused_cell()
        scroll = self.verticalScrollBar().value()
        self._clear()
        for name, entities in blocks:
            table = BlockTableModel(self.model, name, entities)
            keys = [id(e) for e in entities] or [name]
            section = Section(self, table, any(k in collapsed for k in keys))
            self.sections.append(section)
            self.layout_.insertWidget(self.layout_.count() - 1, section)
        self.verticalScrollBar().setValue(scroll)
        self.rebuilt.emit()
        if focus is not None:
            self.show_entity(*focus, scroll=False)
        elif self.sections:
            self.set_current(self.sections[0])

    def _clear(self) -> None:
        for section in self.sections:
            section.hide()
            self.layout_.removeWidget(section)
            section.table.deleteLater()
            section.deleteLater()
        self.sections = []
        self.current = None

    def _focused_cell(self) -> tuple[CommentedMap, str | None] | None:
        section = self.current
        if section is None or not section.table.rows:
            return None
        index = section.view.currentIndex()
        row = index.row() if index.isValid() else 0
        if row >= len(section.table.rows):
            return None
        key = section.table.columns[index.column()] if index.isValid() else None
        return section.table.rows[row], key

    # ------------------------------------------------------------ navigation
    def tables(self) -> list[BlockTableModel]:
        return [s.table for s in self.sections]

    def set_current(self, section: Section) -> None:
        if section is self.current:
            return
        for other in self.sections:
            other.setStyleSheet("")
        self.current = section
        section.setStyleSheet("Section { border: 1px solid palette(highlight); }")
        self.window_.on_current_section(section)

    def section_of(self, entity: CommentedMap) -> Section | None:
        for section in self.sections:
            if section.table.row_of(entity) is not None:
                return section
        return None

    def show_type(self, name: str) -> Section | None:
        for section in self.sections:
            if section.table.type_name == name:
                self.set_current(section)
                self.ensureWidgetVisible(section.header)
                return section
        return None

    def show_entity(
        self, entity: CommentedMap, key: str | None = None, scroll: bool = True
    ) -> None:
        section = self.section_of(entity)
        if section is None:
            return
        if section.collapsed:
            section.set_collapsed(False)
        table = section.table
        row = table.row_of(entity)
        assert row is not None
        column = table.columns.index(key) if key in table.columns else 0
        index = table.index(row, column)
        self.set_current(section)
        section.view.setCurrentIndex(index)
        if scroll:
            rect = section.view.visualRect(index)
            point = section.view.viewport().mapTo(self.container, rect.center())
            self.ensureVisible(point.x(), point.y(), 40, rect.height() * 2)

    # ------------------------------------------------------------ moving
    def move_block(self, source: int, dest: int, text: str = "Move Table") -> None:
        """Move section ``source``'s entities to just before section ``dest``."""
        if self.model is None or not (0 <= source < len(self.sections)):
            return
        blocks = [s.table.rows for s in self.sections]
        moving = blocks[source]
        if not moving or dest in (source, source + 1):
            return
        dest = max(0, min(dest, len(blocks)))
        order = [b for i, b in enumerate(blocks) if i != source]
        order.insert(dest - 1 if dest > source else dest, moving)
        entities = [e for block in order for e in block]
        self.model.set_order(entities, text, moving[0])

    def remove_section(self, section: Section) -> None:
        if self.model is None:
            return
        name = section.table.type_name
        others = [s for s in self.sections if s.table.type_name == name]
        if len(others) == 1:  # the type's only table: remove it from the list
            self.model.remove_table(name)
            return
        stack = self.model.stack
        stack.beginMacro(f"Remove Table {name}")
        for entity in list(section.table.rows):
            self.model.remove(entity)
        stack.endMacro()

    def _drop_index(self, y: int) -> int:
        """The section a drop at container height ``y`` would go before."""
        for i, section in enumerate(self.sections):
            if y < section.geometry().center().y():
                return i
        return len(self.sections)

    def _marker_at(self, index: int) -> None:
        if index < len(self.sections):
            y = self.sections[index].geometry().top() - 4
        elif self.sections:
            y = self.sections[-1].geometry().bottom() + 2
        else:
            y = 0
        self.marker.setGeometry(0, y, self.container.width(), 3)
        self.marker.show()
        self.marker.raise_()

    def _container_y(self, position: QPoint) -> int:
        return self.viewport().mapTo(self.container, position).y()

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasFormat(SECTION_MIME):
            event.acceptProposedAction()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        if not event.mimeData().hasFormat(SECTION_MIME):
            return
        event.acceptProposedAction()
        position = event.position().toPoint()
        self._marker_at(self._drop_index(self._container_y(position)))
        # scroll when dragging near the top or bottom edge
        margin, bar = 30, self.verticalScrollBar()
        if position.y() < margin:
            bar.setValue(bar.value() - 20)
        elif position.y() > self.viewport().height() - margin:
            bar.setValue(bar.value() + 20)

    def dragLeaveEvent(self, event: object) -> None:
        self.marker.hide()

    def dropEvent(self, event: QDropEvent) -> None:
        self.marker.hide()
        if not event.mimeData().hasFormat(SECTION_MIME):
            return
        source = int(bytes(event.mimeData().data(SECTION_MIME).data()).decode())
        dest = self._drop_index(self._container_y(event.position().toPoint()))
        event.acceptProposedAction()
        self.move_block(source, dest)
