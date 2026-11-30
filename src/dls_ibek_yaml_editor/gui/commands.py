"""The undoable edits, and the Qt-facing owner of a Document."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QUndoCommand, QUndoStack
from ruamel.yaml.comments import CommentedMap

from ..catalogue import Catalogue
from ..document import (
    COMMENTED,
    MISSING,
    Document,
    new_entity,
    text_to_value,
)


class DocumentModel(QObject):
    """A Document plus its catalogue and undo stack; all edits go through here."""

    valueChanged = Signal(object, str)  # entity, key
    structureChanged = Signal()  # entities added, removed or moved
    # after an undo or redo: the entity and key it changed, to show them
    changeShown = Signal(object, str)

    def __init__(self, document: Document, catalogue: Catalogue):
        super().__init__()
        self.document = document
        self.catalogue = catalogue
        self.stack = QUndoStack(self)
        # The tables, in order of each type's first entity in the file. A
        # type's entities may be interleaved with others; grouping is a command.
        self.type_order: list[str] = document.types_in_order()
        self.structureChanged.connect(self._sync_types)

    def _sync_types(self) -> None:
        """Follow the file's order; an empty table keeps its place in the list."""
        order = self.document.types_in_order()
        present = set(order)
        for i, name in enumerate(self.type_order):
            if name in present:
                continue
            earlier = [n for n in self.type_order[:i] if n in order]
            order.insert(order.index(earlier[-1]) + 1 if earlier else 0, name)
        self.type_order[:] = order

    def is_grouped(self) -> bool:
        return list(self.document.entities) == self.document.grouped(self.type_order)

    def insert_position(self, type_name: str) -> int:
        """Where a first entity of ``type_name`` goes: after the earlier tables."""
        before = set(self.type_order[: self.type_order.index(type_name)])
        types = [self.document.entity_type(e) for e in self.document.entities]
        positions = [i for i, name in enumerate(types) if name in before]
        return positions[-1] + 1 if positions else 0

    # ---------------------------------------------------------------- edits
    def set_text(self, entity: CommentedMap, key: str, text: str) -> bool:
        entity_type = self.catalogue.get(self.document.entity_type(entity))
        param = entity_type.params.get(key) if entity_type else None
        if key == COMMENTED:
            commented = bool(text.strip())
            if commented == self.document.is_commented(entity):
                return False
            self.stack.push(SetCommented(self, entity, commented))
            return True
        value = text_to_value(text, param)
        current = self.document.get(entity, key)
        if (current is MISSING and value is MISSING) or (
            current is not MISSING
            and value is not MISSING
            and current == value
            and (isinstance(current, str) == isinstance(value, str))
        ):
            return False  # unchanged: keep the original quoting
        self.stack.push(SetValue(self, entity, key, value))
        return True

    def insert(self, index: int, type_name: str) -> CommentedMap:
        entity = new_entity(type_name)
        self.stack.push(InsertEntity(self, index, entity))
        return entity

    def remove(self, entity: CommentedMap) -> None:
        self.stack.push(RemoveEntity(self, entity))

    def move(self, source: int, dest: int) -> None:
        if source != dest:
            self.stack.push(MoveEntity(self, source, dest))

    def set_description(self, text: str) -> None:
        self.stack.push(SetDescription(self, text))

    def add_table(self, type_name: str) -> None:
        """Show an (empty) table for a type, as xeb's Components menu does."""
        if type_name not in self.type_order:
            self.type_order.append(type_name)
            self.structureChanged.emit()

    def set_type_order(self, order: list[str], text: str = "Move Table") -> None:
        """Reorder the tables, grouping the entities by type to match."""
        if order != self.type_order or not self.is_grouped():
            if not self.is_grouped():
                text += " and group by type"
            self.stack.push(Reorder(self, order, text))

    def set_order(
        self, entities: list[CommentedMap], text: str, shown: CommentedMap | None
    ) -> None:
        """Put the same entities in a new order, e.g. to move a block of them."""
        if any(
            a is not b for a, b in zip(entities, self.document.entities, strict=True)
        ):
            self.stack.push(SetOrder(self, entities, text, shown))

    def group_by_type(self) -> None:
        """Keep each type's entities together, as xeb does."""
        if not self.is_grouped():
            self.stack.push(Reorder(self, self.type_order, "Group entities by type"))

    def remove_table(self, type_name: str) -> None:
        entities = self.document.of_type(type_name)
        self.stack.beginMacro(f"Remove Table {type_name}")
        for entity in entities:
            self.remove(entity)
        order = [name for name in self.type_order if name != type_name]
        self.stack.push(Reorder(self, order, "Remove Table", regroup=False))
        self.stack.endMacro()


class Command(QUndoCommand):
    """An undoable edit that, when undone or redone, shows what it changed.

    The first redo is the edit itself, made where the user is looking, so only
    later ones move the view; otherwise an undo could change a table that
    isn't shown, and look as if nothing happened.
    """

    model: DocumentModel
    _done = False

    def redo(self) -> None:
        self._redo()
        if self._done:
            self._show()
        self._done = True

    def undo(self) -> None:
        self._undo()
        self._show()

    def _show(self) -> None:
        # the entity and key a command changed, if it keeps them
        entity: CommentedMap | None = getattr(self, "entity", None)
        self.model.changeShown.emit(entity, getattr(self, "key", ""))

    def _redo(self) -> None:
        raise NotImplementedError

    def _undo(self) -> None:
        raise NotImplementedError


class SetValue(Command):
    def __init__(
        self, model: DocumentModel, entity: CommentedMap, key: str, value: Any
    ):
        name = entity.get("name") or entity.get("type", "")
        verb = "Clear" if value is MISSING else "Set"
        super().__init__(f"{verb} {key} of {name}")
        self.model = model
        self.entity = entity
        self.key = key
        self.value = value
        self.old: Any = entity.get(key, MISSING)
        self.position = list(entity).index(key) if key in entity else None

    def _redo(self) -> None:
        document = self.model.document
        entity_type = self.model.catalogue.get(document.entity_type(self.entity))
        document.set(self.entity, self.key, self.value, entity_type)
        self.model.valueChanged.emit(self.entity, self.key)

    def _undo(self) -> None:
        if self.old is MISSING:
            self.entity.pop(self.key, None)
        elif self.key in self.entity:
            self.entity[self.key] = self.old
        else:
            position = self.position if self.position is not None else len(self.entity)
            self.entity.insert(position, self.key, self.old)
        self.model.valueChanged.emit(self.entity, self.key)


class SetCommented(Command):
    def __init__(self, model: DocumentModel, entity: CommentedMap, commented: bool):
        name = entity.get("name") or entity.get("type", "")
        super().__init__(f"{'Comment out' if commented else 'Uncomment'} {name}")
        self.model = model
        self.entity = entity
        self.commented = commented

    def _apply(self, commented: bool) -> None:
        self.model.document.set_commented(self.entity, commented)
        self.model.valueChanged.emit(self.entity, COMMENTED)

    def _redo(self) -> None:
        self._apply(self.commented)

    def _undo(self) -> None:
        self._apply(not self.commented)


class InsertEntity(Command):
    def __init__(self, model: DocumentModel, index: int, entity: CommentedMap):
        super().__init__(f"Insert {entity.get('type')}")
        self.model = model
        self.index = index
        self.entity = entity

    def _redo(self) -> None:
        self.model.document.insert(self.index, self.entity)
        self.model.structureChanged.emit()

    def _undo(self) -> None:
        document = self.model.document
        document.remove(document.index_of(self.entity))
        self.model.structureChanged.emit()


class RemoveEntity(Command):
    def __init__(self, model: DocumentModel, entity: CommentedMap):
        super().__init__(f"Remove {entity.get('name') or entity.get('type')}")
        self.model = model
        self.entity = entity
        self.index = model.document.index_of(entity)

    def _redo(self) -> None:
        self.model.document.remove(self.index)
        self.model.structureChanged.emit()

    def _undo(self) -> None:
        self.model.document.insert(self.index, self.entity)
        self.model.structureChanged.emit()


class MoveEntity(Command):
    def __init__(self, model: DocumentModel, source: int, dest: int):
        entity = model.document.entities[source]
        super().__init__(f"Move {entity.get('name') or entity.get('type')}")
        self.model = model
        self.entity = entity
        self.source = source
        self.dest = dest

    def _redo(self) -> None:
        self.model.document.move(self.source, self.dest)
        self.model.structureChanged.emit()

    def _undo(self) -> None:
        self.model.document.move(self.dest, self.source)
        self.model.structureChanged.emit()


class SetDescription(Command):
    def __init__(self, model: DocumentModel, text: str):
        super().__init__("Set description")
        self.model = model
        self.new_text = text
        self.old = model.document.data.get("description", "")

    def _redo(self) -> None:
        self.model.document.data["description"] = self.new_text
        self.model.valueChanged.emit(None, "description")

    def _undo(self) -> None:
        self.model.document.data["description"] = self.old
        self.model.valueChanged.emit(None, "description")


class Reorder(Command):
    """Set the table order and, with ``regroup``, group the entities by it."""

    def __init__(
        self, model: DocumentModel, order: list[str], text: str, regroup: bool = True
    ):
        super().__init__(text)
        self.model = model
        self.order = list(order)
        self.regroup = regroup
        self.old_order = list(model.type_order)
        self.old_entities = list(model.document.entities)

    def _redo(self) -> None:
        self.model.type_order[:] = self.order
        document = self.model.document
        if self.regroup:
            document.reorder(document.grouped(self.order))
        self.model.structureChanged.emit()

    def _undo(self) -> None:
        self.model.type_order[:] = self.old_order
        self.model.document.reorder(self.old_entities)
        self.model.structureChanged.emit()


class SetOrder(Command):
    """Put the entities in a new order; ``entity`` is the one to show."""

    def __init__(
        self,
        model: DocumentModel,
        entities: list[CommentedMap],
        text: str,
        entity: CommentedMap | None,
    ):
        super().__init__(text)
        self.model = model
        self.entity = entity
        self.order = list(entities)
        self.old = list(model.document.entities)

    def _redo(self) -> None:
        self.model.document.reorder(self.order)
        self.model.structureChanged.emit()

    def _undo(self) -> None:
        self.model.document.reorder(self.old)
        self.model.structureChanged.emit()
