"""What a surface may show about an object, and how it sorts.

Both the Search view and ``find --fields`` read this module, so a rule tested here is a
rule both surfaces follow. The interesting cases are the ones where "just show the value"
is wrong: a column that mixes numbers and text, a property that is a managed object, and
a selection spanning types that share nothing.
"""

from __future__ import annotations

import pytest

from zcli_vsphere import fields, inventory
from zcli_vsphere.demo import DemoSession

pytestmark = pytest.mark.unit


@pytest.fixture
def session() -> DemoSession:
    return DemoSession()


def labels(tag: str, rows: list[dict]) -> list[str]:
    return [label for _key, label in fields.available(tag, rows)]


def test_without_a_type_only_the_generic_fields_are_offered(session):
    """The rule the whole feature rests on: two objects of different types share no
    properties, so a CPU column over datastores and VMs is blank for half its rows."""
    everything = inventory.all_rows(session)

    # ENV joined them when the search view learned to span environments: it is the one
    # fact a row from another vCenter carries that a local row does not.
    assert labels("", everything) == ["ENV", "TYPE", "NAME", "PATH", "MOREF"]
    assert fields.default_keys("") == ["env", "type", "name", "path"]


def test_a_type_offers_its_columns_and_its_scalar_properties(session):
    rows = inventory.rows_for(session, "h")
    offered = labels("h", rows)

    assert "CPU" in offered, "the descriptor's own columns"
    assert "summary.hardware.model" in offered, "and the properties behind them"
    # A property that is a managed object or a list of them would render as pyVmomi's
    # repr, which is noise in a table cell.
    assert not any(label in offered for label in ("vm", "datastore", "network"))
    # TYPE goes once a type is chosen: every row would carry the same value, and the
    # datastore descriptor has its own TYPE column that would collide with it.
    assert "TYPE" not in offered
    assert offered.count("NAME") == 1, "the generic name and the column are one field"


def test_a_property_nothing_has_is_not_offered(session):
    """vSphere omits unset properties rather than returning null, so an empty column is
    one nobody can use — and the field list is long enough already."""
    rows = [{"tag": "h"}]  # a host with no properties read

    assert "summary.hardware.model" not in labels("h", rows)


def test_numbers_sort_as_numbers_even_without_a_raw_accessor(session):
    """A VMS column of "9" and "10" ordered as text puts ten before nine."""
    rows = [{"tag": "h", "name": "b", "x": 9}, {"tag": "h", "name": "a", "x": 10}]

    assert [r["x"] for r in fields.sorted_rows(rows, "prop:x")] == [9, 10]
    assert [r["x"] for r in fields.sorted_rows(rows, "prop:x", reverse=True)] == [10, 9]


def test_rows_with_no_value_sort_last_in_both_directions():
    """"The ones with nothing there" is never what you asked to see when you sorted."""
    rows = [{"name": "a"}, {"name": "b", "ip": "10.0.0.2"}, {"name": "c", "ip": "10.0.0.1"}]

    forward = [r["name"] for r in fields.sorted_rows(rows, "prop:ip")]
    backward = [r["name"] for r in fields.sorted_rows(rows, "prop:ip", reverse=True)]

    assert forward == ["c", "b", "a"]
    assert backward[-1] == "a", "still last when reversed"


def test_a_mixed_column_sorts_without_raising(session):
    """Datastore capacity is text with a unit; a host's VMS count is a number. A view the
    user can point at any field must not be able to raise a TypeError."""
    rows = inventory.all_rows(session)

    for key, _label in fields.available("", rows):
        fields.sorted_rows(rows, key)  # the assertion is that this does not raise


def test_field_names_are_parsed_the_way_they_are_displayed(session):
    """The CLI names a field the way the table heads it, not by the internal key."""
    rows = inventory.rows_for(session, "ds")

    assert fields.parse_keys("name,capacity", "ds", rows) == ["name", "col:CAPACITY"]
    assert fields.parse_keys("summary.type", "ds", rows) == ["prop:summary.type"]


def test_an_unknown_field_is_an_error_that_lists_the_real_ones(session):
    from zcli_vsphere.errors import UsageError

    rows = inventory.rows_for(session, "ds")
    with pytest.raises(UsageError) as caught:
        fields.parse_keys("name,cpu", "ds", rows)

    assert "cpu" in str(caught.value)
    assert "CAPACITY" in str(caught.value), "and says what it could have been"


def test_widths_are_measured_and_bounded(session):
    """The same rule the list views follow: measure the rows, cap at forty."""
    rows = [{"name": "x"}, {"name": "y" * 200}]

    assert fields.widths(rows, ["name"], "") == [40]
    assert fields.widths([{"name": "ab"}], ["name"], "") == [len("NAME")]


def test_a_bar_field_keeps_its_colour_and_grows_to_the_room(session):
    """Asked for: `find --fields name,ver,cpu,mem` drew ten-cell bars in plain text beside a
    `host list` drawing the same hosts in thirty-four coloured cells. The field carries the
    column's own style now, and the bars are sized to the room the fixed columns leave."""
    from zcli_vsphere import objects, theme

    rows = inventory.rows_for(session, "h")
    keys = ["name", "col:VER", "col:CPU", "col:MEM"]

    assert fields.grows("col:CPU", "h") and fields.grows("col:MEM", "h")
    assert not fields.grows("col:VER", "h") and not fields.grows("name", "h")

    coloured = fields.style(rows[0], "col:CPU", "h")
    assert coloured and coloured.startswith("#"), "the usage gradient, as the list view draws it"
    assert fields.style(rows[0], "name", "h") is None, "a generic field is ink"
    assert fields.style(rows[0], "col:VER", "h"), "a status column keeps its state colour"

    wide = fields.bar_cells_for(rows, keys, "h", room=140)
    assert wide > 10, f"a 140-column terminal gives a bar more than the default: {wide}"
    assert fields.value(rows[0], "col:CPU", "h").count(theme.BAR_FULL) \
        + fields.value(rows[0], "col:CPU", "h").count(theme.BAR_EMPTY) == wide
    narrow = fields.bar_cells_for(rows, keys, "h", room=70)
    assert 0 < narrow < wide, "a narrow terminal gets a shorter bar, never a negative one"
    assert fields.bar_cells_for(rows, ["name", "col:VER"], "h", room=140) == objects.bar_cells(), \
        "no bar column, nothing to size"
