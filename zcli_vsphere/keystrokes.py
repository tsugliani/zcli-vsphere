"""Typing into a VM's virtual keyboard via ``PutUsbScanCodes``.

No console session, and no VNC — which is the point: your terminal, your browser and your
keymap are all out of the path, so what you write is what the guest receives.

The item sequence is the primitive. One invocation is one login, so a whole interaction
(``"root" @enter @wait:1s "password" @enter``) is a single command rather than three.
Encoding is all-or-nothing: an unmappable character aborts before anything is sent,
because half a password typed into a login prompt is worse than an error.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from pyVmomi import vim

from .errors import UsageError
from .log import mod

log = mod("keys")

# HID usage IDs (USB HID Usage Tables, keyboard page 0x07). These are *physical key
# positions*, not characters — the guest's own keymap decides what a position produces.
# The standard US mapping is assumed; @0xNN bypasses it when that is wrong.
_UNSHIFTED = {
    **{chr(ord("a") + i): 0x04 + i for i in range(26)},
    "1": 0x1E, "2": 0x1F, "3": 0x20, "4": 0x21, "5": 0x22,
    "6": 0x23, "7": 0x24, "8": 0x25, "9": 0x26, "0": 0x27,
    "\n": 0x28, "\t": 0x2B, " ": 0x2C,
    "-": 0x2D, "=": 0x2E, "[": 0x2F, "]": 0x30, "\\": 0x31,
    ";": 0x33, "'": 0x34, "`": 0x35, ",": 0x36, ".": 0x37, "/": 0x38,
}

# Characters produced by holding shift over another position.
_SHIFTED = {
    **{chr(ord("A") + i): 0x04 + i for i in range(26)},
    "!": 0x1E, "@": 0x1F, "#": 0x20, "$": 0x21, "%": 0x22,
    "^": 0x23, "&": 0x24, "*": 0x25, "(": 0x26, ")": 0x27,
    "_": 0x2D, "+": 0x2E, "{": 0x2F, "}": 0x30, "|": 0x31,
    ":": 0x33, '"': 0x34, "~": 0x35, "<": 0x36, ">": 0x37, "?": 0x38,
}

NAMED_KEYS = {
    "enter": 0x28, "return": 0x28, "esc": 0x29, "escape": 0x29,
    "backspace": 0x2A, "tab": 0x2B, "space": 0x2C,
    "caps": 0x39,
    **{f"f{n}": 0x3A + n - 1 for n in range(1, 13)},
    "print": 0x46, "scroll": 0x47, "pause": 0x48,
    "insert": 0x49, "home": 0x4A, "pgup": 0x4B, "del": 0x4C, "delete": 0x4C,
    "end": 0x4D, "pgdn": 0x4E,
    "right": 0x4F, "left": 0x50, "down": 0x51, "up": 0x52,
    "kpenter": 0x58,
}

MODIFIERS = {"ctrl": "Control", "alt": "Alt", "shift": "Shift", "gui": "Gui", "win": "Gui",
             "cmd": "Gui", "meta": "Gui"}


@dataclass
class KeyEvent:
    """One key press: a HID position plus which modifiers are held."""

    hid: int
    shift: bool = False
    ctrl: bool = False
    alt: bool = False
    gui: bool = False
    label: str = ""

    @property
    def usb_hid_code(self) -> int:
        """vSphere wants ``(hid << 16) | 0x0007`` — the 7 identifies the keyboard page."""
        return (self.hid << 16) | 0x0007

    def modifier_names(self) -> list[str]:
        out = []
        if self.shift:
            out.append("leftShift")
        if self.ctrl:
            out.append("leftControl")
        if self.alt:
            out.append("leftAlt")
        if self.gui:
            out.append("leftGui")
        return out


@dataclass
class Sequence:
    """An encoded run of key events, with pauses preserved in order."""

    # (events, pause_seconds_after) — a pause is a gap, not a keystroke.
    chunks: list[tuple[list[KeyEvent], float]] = field(default_factory=list)

    @property
    def events(self) -> list[KeyEvent]:
        return [event for events, _ in self.chunks for event in events]

    def __len__(self) -> int:
        return len(self.events)


def parse_items(items: list[str]) -> list[tuple[str, str]]:
    """Turn raw arguments into (kind, value) pairs.

    Kinds: ``text``, ``key``, ``wait``, ``code``. ``@@`` is a literal ``@`` so a string
    containing one is still expressible.
    """
    out: list[tuple[str, str]] = []
    for item in items:
        if item == "@@":
            out.append(("text", "@"))
        elif item.startswith("@wait:"):
            out.append(("wait", item[6:]))
        elif item.startswith("@0x") or item.startswith("@0X"):
            out.append(("code", item[1:]))
        elif item.startswith("@"):
            out.append(("key", item[1:].lower()))
        else:
            out.append(("text", item))
    return out


def encode_char(char: str) -> KeyEvent:
    if char in _UNSHIFTED:
        return KeyEvent(hid=_UNSHIFTED[char], label=char)
    if char in _SHIFTED:
        return KeyEvent(hid=_SHIFTED[char], shift=True, label=char)
    raise UsageError(
        f"cannot type {char!r}",
        detail="no key position produces this character in the US layout",
        hint="use @0xNN to send an exact HID code",
    )


def encode_key(name: str) -> KeyEvent:
    """``enter``, ``f2``, ``ctrl-alt-del``, ``ctrl-x`` …"""
    parts = name.split("-")
    base = parts[-1]
    event = KeyEvent(hid=0, label=f"@{name}")

    if base in NAMED_KEYS:
        event.hid = NAMED_KEYS[base]
    elif len(base) == 1 and base in _UNSHIFTED:
        event.hid = _UNSHIFTED[base]
    elif len(base) == 1 and base in _SHIFTED:
        event.hid = _SHIFTED[base]
        event.shift = True
    else:
        raise UsageError(
            f"unknown key: @{name}",
            detail="named keys: " + " ".join(sorted(NAMED_KEYS)),
        )

    for modifier in parts[:-1]:
        key = MODIFIERS.get(modifier)
        if key is None:
            raise UsageError(
                f"unknown modifier: {modifier}",
                detail="modifiers: " + ", ".join(sorted(set(MODIFIERS))),
            )
        setattr(event, {"Control": "ctrl", "Alt": "alt", "Shift": "shift", "Gui": "gui"}[key], True)
    return event


def encode(items: list[str]) -> Sequence:
    """Encode every item, or raise before sending anything.

    All-or-nothing on purpose: a partially-typed password is a worse outcome than a clear
    error, so validation happens up front rather than per keystroke.
    """
    sequence = Sequence()
    pending: list[KeyEvent] = []

    for kind, value in parse_items(items):
        if kind == "text":
            pending.extend(encode_char(char) for char in value)
        elif kind == "key":
            pending.append(encode_key(value))
        elif kind == "code":
            try:
                hid = int(value, 16)
            except ValueError as exc:
                raise UsageError(f"not a hex HID code: @{value}") from exc
            pending.append(KeyEvent(hid=hid, label=f"@{value}"))
        elif kind == "wait":
            seconds = _parse_wait(value)
            sequence.chunks.append((pending, seconds))
            pending = []

    if pending or not sequence.chunks:
        sequence.chunks.append((pending, 0.0))
    return sequence


def _parse_wait(text: str) -> float:
    raw = text.strip().lower()
    try:
        if raw.endswith("ms"):
            return float(raw[:-2]) / 1000
        if raw.endswith("s"):
            return float(raw[:-1])
        return float(raw)
    except ValueError as exc:
        raise UsageError(f"cannot read wait: @wait:{text}", hint="e.g. @wait:2s, @wait:500ms") from exc


def send(vm, sequence: Sequence, *, delay_ms: int = 40) -> int:
    """Send the encoded sequence. Returns the number of key events delivered.

    Requires vSphere 6.5+, the VM powered on, and
    ``VirtualMachine.Interact.PutUsbScanCodes``.
    """
    if vm.runtime.powerState != "poweredOn":
        raise UsageError(
            f"{vm.name} is powered off — there is no keyboard to type into",
            hint=f"zcli-vsphere vm on {vm.name}",
        )

    sent = 0
    for events, pause in sequence.chunks:
        for event in events:
            spec = vim.vm.UsbScanCodeSpec(
                keyEvents=[
                    vim.vm.UsbScanCodeSpec.KeyEvent(
                        usbHidCode=event.usb_hid_code,
                        modifiers=vim.vm.UsbScanCodeSpec.ModifierType(
                            leftShift=event.shift,
                            leftControl=event.ctrl,
                            leftAlt=event.alt,
                            leftGui=event.gui,
                        ),
                    )
                ]
            )
            try:
                vm.PutUsbScanCodes(spec)
            except vim.fault.NotSupported as exc:
                raise UsageError(
                    "this vCenter does not support keystroke injection",
                    detail="PutUsbScanCodes needs vSphere 6.5 or newer",
                ) from exc
            except vim.fault.NoPermission as exc:
                raise UsageError(
                    "missing privilege VirtualMachine.Interact.PutUsbScanCodes",
                    detail=getattr(exc, "msg", str(exc)),
                ) from exc
            sent += 1
            # BIOS, GRUB and DCUI screens drop input sent at full speed.
            if delay_ms:
                time.sleep(delay_ms / 1000)
        if pause:
            time.sleep(pause)

    log.info(f"sent {sent} key events to {vm.name} at {delay_ms} ms")
    return sent


def parse_script(text: str) -> list[str]:
    """Read a ``.keys`` file: one or more items per line, ``#`` comments.

    Quoted strings keep their spaces, which is what makes a shell command typable as one
    item rather than word-by-word.
    """
    import shlex

    items: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        items.extend(shlex.split(stripped, comments=True))
    return items


def describe(sequence: Sequence) -> list[dict]:
    """Rows for the ``--dry-run`` encoding table."""
    out: list[dict] = []
    for events, pause in sequence.chunks:
        for event in events:
            out.append(
                {
                    "item": event.label,
                    "hid": f"0x{event.hid:02x}",
                    "usbhidcode": f"0x{event.usb_hid_code:08x}",
                    "modifiers": ", ".join(event.modifier_names()) or "—",
                }
            )
        if pause:
            out.append({"item": f"@wait:{pause:g}s", "hid": "—", "usbhidcode": "—",
                        "modifiers": "pause"})
    return out
