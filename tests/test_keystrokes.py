"""Keystroke encoding.

The encoder is the part that must never be half-right: a partially-typed password in a
login prompt is worse than an error, so these tests are mostly about refusing cleanly.
"""

from __future__ import annotations

import pytest

from zcli_vsphere import keystrokes as ks
from zcli_vsphere.errors import UsageError

pytestmark = pytest.mark.unit


def test_usb_hid_code_encoding():
    """vSphere wants (hid << 16) | 0x0007 — the 7 selects the keyboard usage page."""
    assert ks.KeyEvent(hid=0x28).usb_hid_code == 0x00280007
    assert ks.KeyEvent(hid=0x04).usb_hid_code == 0x00040007
    assert ks.KeyEvent(hid=0x52).usb_hid_code == 0x00520007


def test_letters_digits_and_shifted_characters():
    sequence = ks.encode(["aZ9!"])
    events = sequence.events
    assert [e.hid for e in events] == [0x04, 0x1D, 0x26, 0x1E]
    assert [e.shift for e in events] == [False, True, False, True]


def test_every_printable_ascii_round_trips():
    """Anything on a US keyboard must encode; the set is asserted rather than assumed."""
    printable = (
        "abcdefghijklmnopqrstuvwxyz"
        "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        "0123456789"
        r" -=[]\;'`,./"
        '!@#$%^&*()_+{}|:"~<>?'
    )
    sequence = ks.encode([printable])
    assert len(sequence) == len(printable)


def test_item_parsing():
    assert ks.parse_items(["hi", "@enter", "@wait:2s", "@0x52", "@@"]) == [
        ("text", "hi"),
        ("key", "enter"),
        ("wait", "2s"),
        ("code", "0x52"),
        ("text", "@"),
    ]


def test_named_keys_and_modifiers():
    event = ks.encode(["@ctrl-alt-del"]).events[0]
    assert event.hid == 0x4C
    assert event.ctrl and event.alt and not event.shift
    assert event.modifier_names() == ["leftControl", "leftAlt"]

    assert ks.encode(["@f11"]).events[0].hid == 0x44
    assert ks.encode(["@up"]).events[0].hid == 0x52


def test_ctrl_letter_chord():
    event = ks.encode(["@ctrl-x"]).events[0]
    assert (event.hid, event.ctrl) == (0x1B, True)


def test_raw_hid_code_bypasses_the_layout():
    assert ks.encode(["@0x52"]).events[0].hid == 0x52


def test_wait_becomes_a_pause_not_a_keystroke():
    sequence = ks.encode(["a", "@wait:1500ms", "b"])
    assert len(sequence) == 2, "a pause must not count as a key event"
    assert [pause for _, pause in sequence.chunks] == [1.5, 0.0]


def test_wait_units():
    assert [p for _, p in ks.encode(["@wait:2s"]).chunks] == [2.0]
    assert [p for _, p in ks.encode(["@wait:250ms"]).chunks] == [0.25]
    assert [p for _, p in ks.encode(["@wait:3"]).chunks] == [3.0]


def test_ordering_is_preserved_across_items():
    sequence = ks.encode(["root", "@enter", "@wait:1s", "pw", "@enter"])
    labels = [e.label for e in sequence.events]
    assert labels == ["r", "o", "o", "t", "@enter", "p", "w", "@enter"]


def test_unmappable_character_aborts_the_whole_sequence():
    """All-or-nothing: half a password is worse than an error."""
    with pytest.raises(UsageError) as caught:
        ks.encode(["good", "@enter", "bad±"])
    assert "±" in caught.value.message
    assert "0xNN" in (caught.value.hint or "")


def test_unknown_key_lists_the_valid_names():
    with pytest.raises(UsageError) as caught:
        ks.encode(["@nosuchkey"])
    assert "enter" in (caught.value.detail or "")


def test_unknown_modifier_is_reported():
    with pytest.raises(UsageError) as caught:
        ks.encode(["@hyper-x"])
    assert "modifier" in caught.value.message


def test_bad_hex_code_is_reported():
    with pytest.raises(UsageError):
        ks.encode(["@0xZZ"])


def test_bad_wait_is_reported():
    with pytest.raises(UsageError):
        ks.encode(["@wait:soon"])


def test_literal_at_sign():
    assert ks.encode(["@@"]).events[0].label == "@"
    # An email address is ordinary text, not a key reference.
    assert len(ks.encode(["user@host"])) == 9


def test_script_parsing_keeps_quoted_spaces():
    text = """
    # nested ESXi · restart management network
    @f2
    @wait:1s
    root
    @tab
    "VMware1! with space"
    @enter
    """
    items = ks.parse_script(text)
    assert items == ["@f2", "@wait:1s", "root", "@tab", "VMware1! with space", "@enter"]


def test_script_ignores_comments_and_blank_lines():
    assert ks.parse_script("# only a comment\n\n") == []


def test_describe_table_shape():
    rows = ks.describe(ks.encode(["A", "@wait:1s"]))
    assert rows[0]["usbhidcode"] == "0x00040007"
    assert rows[0]["modifiers"] == "leftShift"
    assert rows[-1]["modifiers"] == "pause"


# ── macros, which are keystrokes saved in the config ─────────────────────────


def test_a_macro_is_saved_listed_and_removed(monkeypatch, tmp_path):
    """The three commands nothing ran. They need no vCenter — the suite redirects the
    config directory — so they were uncovered for no reason other than that nobody wrote
    them, which is exactly the kind of gap a coverage sweep is for.

    What is worth asserting is that the round trip keeps the *items*: a macro is typed into
    a console with no undo, and one that comes back different from what was saved is the
    fault the validation on save exists to prevent.
    """
    import json

    from tests.clirun import OK, invoke
    from zcli_vsphere import config

    result, out = invoke(monkeypatch, ["config", "macro", "add", "dcui-login",
                                       "root", "@tab", "VMware1!", "@enter",
                                       "--description", "log into the DCUI"])
    assert result.exit_code == OK, out
    saved = config.load().macros["dcui-login"]
    assert saved.items == ["root", "@tab", "VMware1!", "@enter"]
    assert saved.description == "log into the DCUI"

    result, out = invoke(monkeypatch, ["--json", "config", "macro", "list"])
    assert result.exit_code == OK, out
    listed = json.loads(out)
    assert [item["name"] for item in listed] == ["dcui-login"]
    assert listed[0]["items"] == saved.items, "the payload carries what would be typed"

    result, out = invoke(monkeypatch, ["config", "macro", "list"])
    assert "dcui-login" in out and "DCUI" in out

    result, out = invoke(monkeypatch, ["config", "macro", "rm", "dcui-login"])
    assert result.exit_code == OK, out
    assert "dcui-login" not in config.load().macros

    result, out = invoke(monkeypatch, ["config", "macro", "rm", "dcui-login"])
    assert result.exit_code != OK, "removing what is not there says so"


def test_a_macro_that_cannot_be_typed_is_refused_when_it_is_saved(monkeypatch, tmp_path):
    """Validated on the way in rather than on the way out — the docstring's own promise,
    and the reason is that the way out is a console at 3am with no undo."""
    from tests.clirun import OK, invoke
    from zcli_vsphere import config

    result, out = invoke(monkeypatch, ["config", "macro", "add", "broken", "@nosuchkey"])
    assert result.exit_code != OK, out
    assert "broken" not in config.load().macros, "a refused macro must not be half-saved"

    result, out = invoke(monkeypatch, ["config", "macro", "add", "empty"])
    assert result.exit_code != OK, "nothing to save is a usage error, not an empty macro"


def test_a_macro_can_be_saved_from_a_script_file(monkeypatch, tmp_path):
    """`--script` is the half a runbook uses: the sequence lives in a file next to the
    playbook that sends it, and the file is parsed with the same parser `vm keys --script`
    uses rather than a second one."""
    from tests.clirun import OK, invoke
    from zcli_vsphere import config

    script = tmp_path / "boot.keys"
    script.write_text('root\n@tab\n"VMware1!"\n@enter\n')

    result, out = invoke(monkeypatch, ["config", "macro", "add", "first-boot",
                                       "--script", str(script)])
    assert result.exit_code == OK, out
    saved = config.load().macros["first-boot"]
    assert saved.items[0] == "root" and saved.items[-1] == "@enter"

    result, out = invoke(monkeypatch, ["config", "macro", "add", "missing",
                                       "--script", str(tmp_path / "nope.keys")])
    assert result.exit_code != OK, "a script that is not there is a usage error"
