"""Which fields of an object a surface may show, and how to read one.

The Search pane and ``find`` both let you choose what to display. That choice has to mean
the same thing on both, so the list of available fields, their headings and how a value is
turned into text live here rather than in either surface.

Three kinds of field, distinguished by the key:

``name`` ``type`` ``path`` ``moref``
    Generic. Every object has them, so they are the only fields available while the
    selection spans more than one type.
``col:HEADER``
    A column from the type's descriptor — already curated and already formatted, which is
    why these are the defaults once a type is chosen.
``prop:PATH``
    A property the collector fetched, shown raw. Only the scalar ones: a managed object or
    a list of them renders as pyVmomi's repr, which is noise in a table cell.
"""

from __future__ import annotations

from typing import Any

from . import theme
from .objects import TYPES

GENERIC: tuple[tuple[str, str], ...] = (
    ("env", "ENV"),
    ("type", "TYPE"),
    ("name", "NAME"),
    ("path", "PATH"),
    ("moref", "MOREF"),
)

# How many rows to look at when deciding whether a property is worth offering. A property
# unset on every object in the inventory is not a field anyone wants a column of, and
# vSphere omits unset properties rather than returning null.
SAMPLE = 40

SCALARS = (str, int, float, bool)


def _columns(tag: str) -> list[tuple[str, str]]:
    """A type's own columns, minus its NAME — the generic `name` field is the same thing,
    and two fields with the same heading in one picker is a coin toss."""
    spec = TYPES.get(tag)
    if not spec:
        return []
    return [(f"col:{c.header}", c.header) for c in spec.columns if c.header != "NAME"]


def _props(tag: str, rows: list[dict]) -> list[tuple[str, str]]:
    spec = TYPES.get(tag)
    if not spec:
        return []
    out = []
    for prop in spec.props:
        # `name` is already the generic field, under a heading that says so.
        if prop == "name":
            continue
        if any(isinstance(row.get(prop), SCALARS) for row in rows[:SAMPLE]):
            out.append((f"prop:{prop}", prop))
    return out


def available(tag: str, rows: list[dict]) -> list[tuple[str, str]]:
    """``(key, heading)`` for everything showable, in the order it should be offered.

    Without a type there is nothing but the generic four: two objects of different types
    share no properties, so a column of "CPU" over a list of datastores and VMs would be
    blank for half its rows and misleading for the rest. This is the whole reason the
    field choice is only offered once a type filter is applied.
    """
    if not tag:
        return list(GENERIC)
    # TYPE goes when a type is chosen: every row would carry the same value, and the
    # datastore descriptor has its own TYPE column (vmfs, nfs) that would collide with it.
    generic = [(key, label) for key, label in GENERIC if key != "type"]
    return [*generic, *_columns(tag), *_props(tag, rows)]


def default_keys(tag: str) -> list[str]:
    """What to show before anybody chooses: the type's own columns, or the generic set."""
    if not tag:
        return ["env", "type", "name", "path"]
    return ["name", *[key for key, _h in _columns(tag)], "path"]


def heading(tag: str, key: str) -> str:
    for candidate, label in available(tag, []):
        if candidate == key:
            return label
    # A prop field survives a type change only as its own name; a column does not survive
    # at all, so it shows the header it had rather than disappearing without explanation.
    return key.split(":", 1)[-1].upper()


def _column(tag: str, key: str):
    spec = TYPES.get(tag)
    if not spec:
        return None
    wanted = key.split(":", 1)[1]
    return next((c for c in spec.columns if c.header == wanted), None)


def value(row: dict, key: str, tag: str = "") -> str:
    """The field as text, formatted the way the rest of the tool formats it."""
    if key == "env":
        return str(row.get("_env", "") or "")
    if key == "name":
        return str(row.get("name", "") or "")
    if key == "type":
        return str(row.get("tag", "") or "")
    if key == "path":
        return str(row.get("path", "") or "")
    if key == "moref":
        return str(row.get("moref", "") or "")

    if key.startswith("col:"):
        column = _column(tag or row.get("tag", ""), key)
        return column.get(row) if column else theme.DASH

    raw = row.get(key.split(":", 1)[1])
    if raw is None:
        return theme.DASH
    if isinstance(raw, bool):
        return "yes" if raw else "no"
    return str(raw)


def style(row: dict, key: str, tag: str = "") -> str | None:
    """The field's colour, the way the list views colour it — a column's own `style`: the
    usage gradient on a bar, the state colour on a status — and nothing for the generic and
    raw fields, which the list views draw in ink.

    `value` carried the text and dropped the style, so a CPU bar that `host list` drew in
    the gradient came out of `find --fields` and the Search view as plain cells: the same
    column, two colours, which is the drift this module exists to prevent.
    """
    if key.startswith("col:"):
        column = _column(tag or row.get("tag", ""), key)
        if column is not None and column.style:
            return column.style(row)
    return None


def grows(key: str, tag: str) -> bool:
    """Whether this field is a bar — a column that takes what the fixed ones leave over."""
    column = _column(tag, key) if key.startswith("col:") else None
    return bool(column is not None and column.grow)


def bar_cells_for(rows: list[dict], keys: list[str], tag: str, *, room: int,
                  settings: object | None = None) -> int:
    """Size the bars for a fielded table, and set them: the arithmetic `render.table` does
    for a whole descriptor, done for the columns somebody chose.

    A bar reads its cell count from a module global before the row exists, so this runs
    before `widths` and `value`. Without it `find --fields` drew every bar at the default
    ten cells however wide the terminal was, beside a `host list` that drew thirty-four.
    """
    from . import objects

    growers = [key for key in keys if grows(key, tag)]
    if not growers:
        return objects.bar_cells()
    fixed = sum(widths(rows, [key for key in keys if key not in growers], tag))
    spare = room - fixed - 2 * len(keys)
    cells = theme.bar_cells(spare // len(growers) - objects.USAGE_SUFFIX, settings)
    objects.set_bar_cells(cells)
    return cells


def sort_value(row: dict, key: str, tag: str = "") -> tuple:
    """A comparable value for one field.

    Returned as a tuple so a column holding both numbers and text — or holding nothing for
    some rows — still sorts without raising. Empty sorts last in either direction, because
    "the rows with no value" is never what you asked to see when you sorted by a field.
    """
    if key.startswith("col:"):
        column = _column(tag or row.get("tag", ""), key)
        if column is not None and column.raw is not None:
            raw = column.raw(row)
            if isinstance(raw, (int, float)) and not isinstance(raw, bool):
                return (0, float(raw), "")
    elif key.startswith("prop:"):
        raw = row.get(key.split(":", 1)[1])
        if isinstance(raw, (int, float)) and not isinstance(raw, bool):
            return (0, float(raw), "")

    text = value(row, key, tag)
    if text in ("", theme.DASH):
        return (2, 0.0, "")
    # A cell that is purely a number sorts numerically even without a raw accessor: a VMS
    # column of "9" and "10" ordered as text puts ten before nine.
    stripped = text.replace(",", "")
    try:
        return (0, float(stripped), "")
    except ValueError:
        return (1, 0.0, text.lower())


EMPTY = 2  # the first element of sort_value for a row with nothing in this field


def sorted_rows(rows: list[dict], key: str, tag: str = "", *, reverse: bool = False):
    """Sorted by one field, with the empty rows always at the end.

    Not simply ``sorted(reverse=True)``: that puts every row with no value at the top,
    and "the ones with nothing there" is not what anybody asked to see when they sorted a
    table by IP address. They keep their incoming order, which is by name.
    """
    def key_of(row: dict) -> tuple:
        return sort_value(row, key, tag)

    filled = [r for r in rows if key_of(r)[0] != EMPTY]
    empty = [r for r in rows if key_of(r)[0] == EMPTY]
    return sorted(filled, key=key_of, reverse=reverse) + empty


def parse_keys(text: str, tag: str, rows: list[dict]) -> list[str]:
    """Turn ``--fields name,CPU,guest.ipAddress`` into field keys.

    Written for the CLI, where a field is named the way it is displayed rather than by the
    key this module uses internally. An unknown name is an error the caller reports, not a
    column silently missing from the output.
    """
    known = available(tag, rows)
    by_label = {label.lower(): key for key, label in known}
    by_key = {key.lower(): key for key, _label in known}

    out: list[str] = []
    unknown: list[str] = []
    for part in (p.strip() for p in text.split(",") if p.strip()):
        low = part.lower()
        key = (by_key.get(low) or by_label.get(low)
               or by_key.get(f"col:{low}") or by_key.get(f"prop:{low}"))
        if key is None:
            unknown.append(part)
        else:
            out.append(key)
    if unknown:
        from .errors import UsageError

        offer = ", ".join(label for _key, label in known)
        raise UsageError(f"unknown field{'s' if len(unknown) > 1 else ''}: "
                         f"{', '.join(unknown)}\n  available: {offer}")
    return out


def widths(rows: list[dict], keys: list[str], tag: str, cap: int | None = 40) -> list[int]:
    """Measured column widths, with a floor for the terminal and none for the pane.

    On the command line the bound is a *floor* — `render.grid` grows a column past it when
    the terminal has room and hands the widest back when it does not — so one long value
    cannot set the layout for every row. The Search pane passes ``cap=None``: a `DataTable`
    scrolls sideways where a terminal would truncate, and design/tui.md §zcli_list says a
    list column is never cut. A path is exempt either way, because a truncated inventory
    path is the one thing that column exists to give you: it goes into ``-e ENV vm info
    /dc/vm/…`` and half of it is no use at all.
    """
    out = []
    for key in keys:
        widest = max((len(value(r, key, tag)) for r in rows), default=0)
        limit = widest if (key == "path" or cap is None) else cap
        out.append(min(limit, max(len(heading(tag, key)), widest)))
    return out


def machine_value(row: dict, key: str, tag: str = "") -> Any:
    """The field as a value rather than as text, for `--json`.

    `find --fields name,capacity,free --json` answered `"capacity": "1006.9 GB"`, which is
    the same fault the list and info payloads were fixed for: a number formatted for a
    column, quoted, in a document a program is going to read. A column that declares a
    machine value gives it here; a raw property is already one; and the identity fields are
    strings because that is what they are.
    """
    if key.startswith("col:"):
        column = _column(tag or row.get("tag", ""), key)
        if column is not None and column.raw is not None:
            return column.raw(row)
        return column.get(row) if column is not None else None
    if key in ("env", "name", "type", "path", "moref"):
        text = value(row, key, tag)
        return text or None
    raw = row.get(key.split(":", 1)[1])
    # An em dash is this tool's way of writing "nothing here" on a screen; in a payload
    # that is `null`.
    return None if raw is None else raw


def _json_key(tag: str, key: str) -> str:
    """The payload key for a field. A column may declare a `json_key` that tracks the vSphere
    property and its unit (`capacity_bytes`) while its header stays the short word on screen;
    everything else is the field's name, lowercased. See design/cli.md §zcli_json."""
    if key.startswith("col:"):
        column = _column(tag or "", key)
        if column is not None and column.json_key:
            return column.json_key
    return heading(tag, key).lower()


def as_json(row: dict, keys: list[str], tag: str = "") -> dict[str, Any]:
    return {_json_key(tag, key): machine_value(row, key, tag) for key in keys}
