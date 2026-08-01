"""Registry consistency.

The descriptor table is what makes six surfaces agree, so an inconsistency in it is a
bug in all six at once. These are the cheap checks that catch the class of mistake this
design is actually vulnerable to.
"""

from __future__ import annotations

import pytest

from zcli_vsphere import theme
from zcli_vsphere.objects import (
    HIERARCHIES,
    HIERARCHY_LABELS,
    PALETTE_ORDER,
    ROOT_FOR,
    TYPES,
)

pytestmark = pytest.mark.unit


def test_tags_are_unique_and_match_their_key():
    for tag, spec in TYPES.items():
        assert spec.tag == tag


def test_every_descriptor_is_complete():
    for spec in TYPES.values():
        assert spec.props, f"{spec.tag} declares no properties to fetch"
        assert spec.columns, f"{spec.tag} declares no columns"
        assert spec.plural.isupper(), f"{spec.tag} plural should be a group heading"
        assert "name" in spec.props, f"{spec.tag} must fetch name"


def test_search_fields_are_fetched():
    """A search field that is never collected silently matches nothing."""
    for spec in TYPES.values():
        for field in spec.search_fields:
            assert field in spec.props, f"{spec.tag} searches {field} but does not fetch it"


def test_palette_order_references_real_tags():
    for tag in PALETTE_ORDER:
        assert tag in TYPES


def test_hierarchies_reference_real_tags():
    for lens, table in HIERARCHIES.items():
        assert lens in HIERARCHY_LABELS
        for parent, children in table.items():
            assert parent in TYPES, f"{lens}: unknown parent tag {parent}"
            for child in children:
                assert child in TYPES, f"{lens}: unknown child tag {child}"


def test_root_mapping_references_real_tags():
    for tag, root in ROOT_FOR.items():
        assert tag in TYPES
        assert root in ("vm", "host", "datastore", "network")


def test_columns_render_from_an_empty_row():
    """Every getter must tolerate a missing property. vSphere omits unset properties, so
    a powered-off VM has no guest.ipAddress and a getter that assumes one crashes the
    whole list view."""
    for spec in TYPES.values():
        for column in spec.columns:
            value = column.get({})
            assert isinstance(value, str), f"{spec.tag}.{column.header} returned {type(value)}"
            if column.style:
                assert isinstance(column.style({}), str)
            if column.raw:
                column.raw({})


def test_alignment_values_are_valid():
    for spec in TYPES.values():
        for column in spec.columns:
            assert column.align in ("left", "right")
            assert column.width >= len(column.header), (
                f"{spec.tag}.{column.header} is narrower than its own heading"
            )


def test_a_column_is_measured_against_its_rows_and_bounded():
    """A name may pass its declared width — that number was chosen against one environment
    — up to the cap, because the name is the first column and an unbounded one pushes every
    column after it off the row. Everything else may only shrink."""
    from zcli_vsphere.objects import FIT_MAX, column_width

    name = next(c for c in TYPES["ds"].columns if c.header == "NAME")
    kind = next(c for c in TYPES["ds"].columns if c.header == "TYPE")
    used = next(c for c in TYPES["ds"].columns if c.grow)

    assert column_width(name, [{"name": "NFS-01"}]) == len("NFS-01")
    assert column_width(name, []) == len("NAME"), "an empty table still shows its heading"
    assert column_width(name, [{"name": "x"}]) == len("NAME"), "and never sizes below it"
    assert column_width(name, [{"name": "a" * 200}]) == FIT_MAX
    # The longest wins, not the first or the last.
    assert column_width(name, [{"name": "short"}, {"name": "a" * 30}]) == 30

    # A plain column shrinks to its content and stops at what it declared.
    assert column_width(kind, [{"summary.type": "nfs"}]) == len("TYPE")
    assert column_width(kind, [{"summary.type": "x" * 40}]) == kind.width

    # A bar is not measured at all: the cells were decided before the row was rendered.
    assert column_width(used, [{"name": "anything"}]) == used.width


def test_bar_never_shows_a_block_at_zero():
    assert theme.bar(0) == theme.BAR_EMPTY * 10
    assert theme.bar(0.4).startswith(theme.BAR_FULL), "a non-zero value must show something"
    assert theme.bar(100) == theme.BAR_FULL * 10


def test_usage_thresholds():
    assert theme.usage_style(50) == "ok"
    assert theme.usage_style(80) == "warn"
    assert theme.usage_style(95) == "crit"


def test_style_names_all_resolve_to_hex():
    """The TUI has no Rich theme, so any style name a descriptor can return must map."""
    for name in ("ok", "warn", "crit", "muted", "info", "head", "accent", "ink"):
        assert theme.hexed(name).startswith("#")
