# Architecture

The editor has a Python core and a Qt interface. The core discovers entity
definitions, loads YAML and validates it. The interface presents tables and
records edits for undo. [The README](../README.md) explains how to use it.

## Main parts

```mermaid
flowchart TD
    CLI["CLI: __main__.py"] --> Service["service.py: locate and open an IOC"]
    CLI --> Window["gui/main_window.py: window and file lifecycle"]
    CLI --> Validation["validate.py: ibek validation"]
    Window --> Service
    Window --> Validation
    Window --> View["gui/table_view.py: table actions"]
    View --> Table["gui/table_model.py and delegates.py"]
    Table --> Commands["gui/commands.py: edits and undo"]
    Commands --> Document["document.py: YAML and entity order"]
    Service --> Document
    Service --> Catalogue["catalogue.py: types and parameters"]
    Catalogue --> Image["image.py: registry and cache"]
    Validation --> Document
    Validation --> Catalogue
```

Arrows show the main dependencies, not every import. **Only `gui/` imports Qt.**
The CLI imports the GUI when starting a window; reporting commands can run
without a display or Qt system libraries.

| Module | Responsibility |
| --- | --- |
| `service.py` | Resolve a target into an `Instance`; choose definitions; open or create a `Document` |
| `catalogue.py` | Parse support files through ibek into `Catalogue`, `EntityType` and `Param` objects |
| `image.py` | Read image manifests and layers; resolve definition symlinks; manage the cache |
| `document.py` | Own the round-trip YAML, entity order and commented state |
| `yaml_format.py` | Recognise commented entities and adjust ruamel separator tokens |
| `file_io.py` | Write a complete temporary file before atomically replacing its destination |
| `image_layers.py` | Merge support files and links across image layers, applying whiteouts |
| `table_text.py` | Encode clipboard text and increment cell text without importing Qt |
| `validate.py` | Build ibek's IOC model and return `Problem` objects |
| `gui/commands.py` | Own the `DocumentModel` and its `QUndoStack`; implement undoable changes |
| `gui/table_model.py` | Present one entity type (`EntityTableModel`), or one run of it (`BlockTableModel`), as rows and parameters as columns |
| `gui/delegates.py` | Create text editors and drop-downs for cells |
| `gui/table_view.py` | Handle clipboard, fill, row actions and keyboard events |
| `gui/page_view.py` | Lay out a table per run of one type on one page; drag a handle to move a block |
| `gui/colour_scheme.py` | Apply and remember the Light, Dark or System colour scheme |
| `gui/chooser.py` | List a services repository's IOCs (`find_services`) to choose one to open |
| `gui/order_view.py` | List every entity in file order; drag to move one anywhere |
| `gui/main_window.py` | Assemble the window and switch layouts; handle files, menus and problem navigation |

## Opening a document

```mermaid
flowchart TD
    Target["Service directory, config directory or IOC file"] --> Instance["Instance: file path, service directory, image"]
    Instance --> Choice{"Definition source"}
    Choice -->|"--defs"| Folder["Local support files"]
    Choice -->|"--generic-ioc"| Checkout["Checkout files and base runtime image"]
    Choice -->|"--image or service image"| Registry["Image cache or registry"]
    Folder --> Catalogue["Catalogue"]
    Checkout --> Catalogue
    Registry --> Catalogue
    Catalogue --> Local["Overlay support files beside ioc.yaml"]
    Instance --> Document["Load YAML, or create a new document"]
    Local --> Model["DocumentModel"]
    Document --> Model
    Model --> Tables["Tables (one at a time, or on one page), entity order and undo history"]
```

`load_catalogue()` selects sources in this order: explicit definitions,
checkout, then image. Local support files replace modules with matching names.
Invalid support files and missing definition directories raise errors. Window
loading prepares the new instance, catalogue and document before replacing the
current state. Reload explicitly bypasses catalogue reuse without detaching
the current model.

Checkout discovery recognises the project's `ARG DEVELOPER`, `COPY` and
`RUN ansible.sh` conventions. It is a limited parser, not a Dockerfile build
engine. If the base image can't be fetched and isn't cached, for example on a
workstation that can't reach the registry, the checkout's own modules are still
offered and a warning names the missing base image. That catalogue is partial,
but it says so. Invalid definitions are still an error.

The registry client chooses linux/amd64 from a multi-platform index. It then
reads the definitions in one of two ways:

- **The `/assets` layer alone (fast path).** In an epics-containers runtime
  image, `ibek ioc extract-runtime-assets` gathers the developer stage's whole
  `/epics`, inherited modules included, and the runtime stage copies it in one
  `COPY --from=runtime_prep /assets /` step. When the image history shows that
  step, only that layer is read, and only until the definitions folder has gone
  by and every definition resolves. That is typically a small part of a large
  layer.
- **Every layer, merged (fallback).** If the history doesn't show that step,
  or the `/assets` layer's definitions are incomplete (for example a link into
  a lower layer), every layer is read oldest first, retaining support YAML and
  links in memory. Whiteouts and opaque directories remove lower-layer entries;
  newer files replace older ones. This downloads the whole image once.

The fast path relies on the convention that lower layers add no definitions
missing from `/assets`. That holds for images built from the epics-containers
templates. Relative link targets are normalised as container paths. Unresolved
definition links, link cycles, and a symlinked definitions directory produce
errors. No arbitrary archive paths are extracted to the host; only resolved
support YAML is written to the cache.

Each image/tag has immutable snapshot directories and a `.current` pointer.
After a snapshot is complete, an atomic write switches the pointer. A failed
refresh keeps the old snapshot available. Old snapshots remain so catalogues
already open in another window or process still refer to valid paths. Metadata
records the manifest digest, format version and support filenames; missing
files invalidate a cache entry.

A cache written before snapshots existed (files directly in the image folder,
no format version) is still used, both as a cache hit and as the offline
fallback for `--refresh`. Those caches were read from the `/assets` layer alone,
which is where epics-containers runtime images keep every definition.
Discarding them would make each cached image unusable on a workstation that
can't reach the registry until it is fetched again elsewhere.

## Editing and undo

```mermaid
sequenceDiagram
    participant UI as Table or cell editor
    participant Table as EntityTableModel
    participant Model as DocumentModel
    participant Stack as QUndoStack
    participant Doc as Document
    UI->>Table: setData(index, text)
    Table->>Model: set_text(entity, key, text)
    Model->>Model: Convert text using the parameter type
    Model->>Stack: Push a command if changed
    Stack->>Doc: Command.redo() applies the edit
    Stack-->>Table: Command emits valueChanged or structureChanged
    Table-->>UI: Refresh the cell or table
    UI->>Stack: Undo
    Stack->>Doc: Command.undo() restores the previous state
```

Keep these rules when adding features:

- Persistent GUI edits belong on the undo stack. Paste, fill and clear group
  their cell commands into one undo action. Adding an empty table is UI state
  and does not itself change the document.
- Find entity rows **by identity** (`is`, `index_of`, `row_of`). Two new entities
  can be equal dictionaries while representing different rows.
- `Document.entities` determines startup order. On the page, the tables are
  its runs; one table at a time, a table is every entity of a type, in the
  order of `DocumentModel.type_order`, which is recomputed from first
  appearances on every structure change and also places types that have an
  empty table. Moving a table on the page is a `SetOrder` command on the whole
  entity list; in the type list it is `set_type_order`, which groups the type.
- Both layouts live in `MainWindow`, which checks `single_page` wherever they
  differ. Only the shown layout holds table models: switching drops the other
  one's and keeps the current cell.
- Structure changes reset table models. Drag handlers defer changes until Qt
  has finished handling its own move signal.
- Commands derive from `Command`. After an undo, or a redo other than the
  first, it emits `changeShown` with the entity and key it changed, and the
  window shows that table and cell. There is one stack for the document, so
  without this an undo could change a table that isn't shown.
- The stack's clean marker tracks unsaved edits. Set it only after a successful
  write; clearing it prematurely can lose the unsaved-changes prompt.

## YAML and commented entities

`Document` holds ruamel `CommentedMap` and `CommentedSeq` objects so comments,
quotes and scalar styles can survive editing. Loading temporarily uncomments
recognised `# - type:` blocks and tracks their entities by object identity.
Serialisation dumps the YAML and comments those entities again.

Blank separators are stored in ruamel comment tokens attached to keys.
`yaml_format.normalise_separators()` adjusts those tokens after inserts and moves. This
couples the document code to ruamel's comment representation; keep it covered
with small before/after fixtures as well as the full IOC example.

The serializer writes the whole document and uses a fixed indentation style.
Exact text preservation is tested for the example fixture, not guaranteed for
all YAML layouts. The comment pass uses the emitter's indentation rather than
the original file's indentation, so disabled entities stay disabled after saving.
Malformed entity collections and non-mapping entities are rejected on load.
Missing or null `entities` means an empty IOC.

## Validation

`Document.plain()` produces ordinary Python data without commented entities.
Validation builds models using ibek's `EntityFactory` and `IocFactory`, then
maps errors to `Problem(entity, field, message)`. Entity positions are mapped
back to the full document, including commented rows.

The validation adapter serialises calls with a lock, clears ibek's ID registry
before and after model construction/validation, and restores the prior IOC name
even after failures. It captures stdout and suppresses deprecation warnings
while invoking ibek. Stdout and warning handling still affect the process; use
a separate process if validation must run alongside unrelated ibek operations.

Each problem in the Problems panel is tied to the entity object it was found
on, not to a position, so it follows that entity through moves and inserts.
Editing a field drops that field's problems, commenting an entity out or
removing it drops all of its problems, and the rest stay visible. The panel
title then says the results predate the edit; F5 validates again.

## Design decisions

These choices aren't visible from the code alone. Keep them unless the reason
behind them has changed.

- **Entities come from the image, not the checkout.** A generic IOC inherits
  support modules from its base image. For example, ioc-dlsmotorplc never
  installs iocStats, which comes from `ioc-asyn-developer`. Only the runtime
  image's `/epics/ibek-defs` lists everything the IOC can instantiate. That is
  why the Components menu can offer `devIocStats.devIocStatsHelper` even though
  the checkout's newer ibek-support has dropped it. `--generic-ioc` handles
  this by pulling the base image for the inherited modules.
- **A cached tag doesn't contact the registry.** Release tags aren't rebuilt.
  Some workstations, ws606 for one, can't reach `gitlab.diamond.ac.uk:5050`,
  and every request there waits out the timeout. `--refresh` asks anyway, and
  a `latest` tag is always checked. For the same reason, caches from older
  versions stay usable, and `--generic-ioc` still offers the checkout's
  modules, with a warning, when its base image can't be fetched.
- **One page of tables, a table per run.** The page shows every table at
  once, in file order, with a grab handle each, so moving a table and seeing
  the startup order are the same thing. A table is one run of consecutive
  entities of a type (`BlockTableModel`), found again after each structure
  change from any entity it held, so an insert next to it, or a move that
  makes two runs touch, joins it up. The page rebuilds its sections only when
  the runs change. It sits beside the original xeb layout, a type list and a
  single table, rather than replacing it: the type list is the smaller step
  from xeb, the page shows the order. The page is the default; `--one-table`
  picks the type list at start-up and View > Single Page switches while running.
- **The file order is free.** The order of
  `entities` is the IOC's startup order, and some IOCs need types interleaved,
  for example a device's port, then the device, then the next port. xeb kept
  each type together, and so did this editor at first; it regrouped
  interleaved files on opening. Now a file keeps its order, the Entity order
  dock moves an entity anywhere, and grouping is an explicit command. ibek
  needs an entity to come before anything that refers to its id, and
  validation reports an `object` reference that comes too early. String links
  such as `port:` aren't checked, by ibek or here.
- **Commented-out rows are YAML comments, not `entity_enabled: false`.** ibek
  has a per-entity switch, but a disabled entity is still validated and its
  ids still exist. A comment matches xeb, and matches how people disable
  entities by hand with VS Code's Ctrl+/.
- **Only `gui/` imports Qt.** `--list-entities`, `--validate` and most tests
  run without a display or libGL, and the CLI reports when Qt can't load
  instead of crashing.
- **PySide6 is pinned below 6.10.** Wheels from 6.10 on need glibc 2.34, and
  RHEL 8 workstations have 2.28. ibek ≥ 4.7 needs Python 3.13, which sets
  `requires-python`.

## Where to make a change

| Change | Start here | Tests to extend |
| --- | --- | --- |
| File discovery or definition precedence | `service.py` | `test_service.py` |
| A new definition source | `catalogue.py`, then `service.py` | `test_catalogue.py` |
| Authentication, layers or cache | `image.py` | `test_image.py` |
| YAML preservation or value conversion | `document.py` | `test_document.py` |
| A new undoable operation | `gui/commands.py` | `test_gui.py` |
| Cell editing or presentation | Table model and delegates | `test_gui.py` |
| Validation mapping | `validate.py` | `test_validate.py` |

See [development and testing](development.md) for commands.
