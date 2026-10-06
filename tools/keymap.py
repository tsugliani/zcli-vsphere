"""Every key the TUI binds, derived from the running code.

The one upstream for anything that talks about keys: the contract tests, the design
guide's catalogue and the website's shortcuts page all read this module, and none of them
holds a key list of its own. `docs/shortcuts.md` was the counter-example — a hand-written
table that opened with "checked against the code" and did not mention the `Q` that quits
the app — and the lesson is the module's whole design: the *rules* live in
`design/tui.md §The keys`, hand-written, and the *bindings* live here, walked out of the classes
that own them.

Three sources, nothing else binds a key:

* every `Screen` (and the `App` itself) in `zcli_vsphere.tui`, via `BINDINGS`;
* the actions pane's tables — `ACTIONS` in `actions.py`, plus the `OPERATIONS` each
  catalog screen feeds into the same pane;
* nothing hand-written. A key that does not come out of this walk is a key the app does
  not have.
"""

from __future__ import annotations

import importlib
import pkgutil

# One idea, spelled differently per screen. Grouped by the gesture rather than by the
# verb, because the verb is each pane's own business and the gesture is what a reader
# carries between panes. `test_no_key_means_two_different_things` reads this to know two
# actions are the same meaning; the shortcuts page reads it to print one row instead of
# nineteen.
SAME = {
    # Forward: `enter`, `→`, `>` and Tab all go *into* the thing under the cursor —
    # into the object, into a setting's values, into the next step of a wizard, into
    # the next section of a page, into a tree node. Nineteen verbs, one direction.
    "open_object": "forward", "connect": "forward", "select_cursor": "forward",
    "run": "forward", "yes": "forward", "submit": "forward", "pick": "forward",
    "choose": "forward", "open": "forward", "edit": "forward", "zoom": "forward",
    "advance": "forward", "confirm": "forward", "go": "forward", "migrate": "forward",
    # `remove` sits here for the same reason `mount` does: on both panes `enter`
    # commits the operation the pane was opened for. It is guarded by a confirmation
    # rather than by being hard to press, which is the pane's business and not the
    # keymap's.
    "mount": "forward", "remove": "forward", "open_browser": "forward",
    "expand": "forward",
    "next_section": "forward", "next_tab": "forward", "next_view": "forward",
    # Back: `esc`, `q`, `←` and `<` come back out — out of the pane, out of the step,
    # out of the section, out of the tree node.
    "leave": "back", "close": "back", "cancel": "back", "no": "back",
    "previous_section": "back", "previous_tab": "back", "previous_view": "back",
    # Up one directory in the guest file browser: `←` leaves the node you are in, which
    # is what it does in the inspector's tree, and the pane itself is left with `esc`.
    "parent": "back",
    # Moving the cursor without committing to anything.
    "next": "move", "prev": "move", "up": "move", "down": "move",
    # The rest: same idea, different pane vocabulary.
    "reload": "refresh", "refresh_view": "refresh", "preflight": "refresh",
    "toggle_select": "select", "toggle_value": "select", "toggle": "select",
    "operations": "actions",
    "copy_menu": "identifiers", "copy_web": "identifiers", "copy": "identifiers",
    "yank_path": "identifiers",
    "select_all": "all",
}

# Keys that genuinely differ by pane, each because the pane has no other reading for
# them. `design/tui.md §Context keys` names every pair here with its reason, and a test
# fails if either list gains an entry the other does not have — the doc cannot fall
# behind the code, and an exception cannot arrive without a written reason.
#
# * `left` / `right` adjust the value under the cursor in the settings pane. Everywhere
#   else `left` is back — but a control drawn `‹ 200 ›` is asking for the arrows, and
#   the pane has Tab for its sections and `esc` for leaving.
# * `v` opens the events pane from a detail page and the VMRC link from the console
#   pane, which has no events and says `vmrc url` on its own footer.
# * `c` connect and `d` disconnect in the NIC pane: the pane's whole subject is one
#   VM's legs, and its footer names both.
# * `M` in the guest process pane orders by memory, as it does in `top`; the inspector
#   uses the same letter to switch to a type's methods, and neither pane opens from the
#   other.
EXCEPTIONS = {("left", "settings"), ("right", "settings"), ("v", "detail"),
              ("c", "nics"), ("d", "nics"), ("M", "guest")}


def gesture(action: str) -> str:
    """The shared meaning of a binding's action, or the action itself if it has none."""
    return SAME.get(action, action)


def screen_bindings() -> list[dict]:
    """One row per key per class that binds it, walked from every module in the TUI.

    Discovered rather than listed, for the reason the key-conflict guard's docstring
    records: the hand-written scope it replaced named nine modules of twenty-two, and
    every conflict it missed was in one it did not walk.
    """
    from textual.app import App
    from textual.screen import Screen

    import zcli_vsphere.tui as tui_package

    modules = [importlib.import_module(f"zcli_vsphere.tui.{found.name}")
               for found in pkgutil.iter_modules(tui_package.__path__)]

    rows = []
    seen: set[type] = set()
    for module in modules:
        for name in dir(module):
            obj = getattr(module, name)
            if not isinstance(obj, type) or obj in seen:
                continue
            if not issubclass(obj, Screen | App):
                continue
            # Textual's own classes are imported into these modules; their bindings are
            # the framework's business, not ours.
            if not obj.__module__.startswith("zcli_vsphere"):
                continue
            seen.add(obj)
            surface = obj.__module__.rsplit(".", 1)[-1]
            for binding in obj.__dict__.get("BINDINGS", []):
                for key in str(binding.key).split(","):
                    action = binding.action.split("(")[0].replace("app.", "")
                    rows.append(dict(
                        surface=surface,
                        screen=obj.__name__,
                        key=key.strip(),
                        action=action,
                        gesture=gesture(action),
                        description=binding.description or action,
                        shown=bool(binding.show),
                        priority=bool(getattr(binding, "priority", False)),
                    ))
    return rows


def operation_entries() -> list[dict]:
    """Every entry reachable through the actions pane — the `x` door.

    The object actions from `ACTIONS`, one row per type that offers the verb, plus the
    `OPERATIONS` tables the catalog screens feed into the same pane.
    """
    from zcli_vsphere.tui.actions import ACTIONS

    rows = []
    for tag, actions in ACTIONS.items():
        for action in actions:
            rows.append(dict(
                surface="actions", subject=tag, key=action.key,
                key_label=action.key_label or action.key, label=action.label,
                destructive=bool(action.destructive),
                confirmed=action.confirm is not None,
                opens=action.opens,
            ))
    for module_name, screen_name in (("services", "ServiceScreen"),
                                     ("templates", "TemplateScreen")):
        module = importlib.import_module(f"zcli_vsphere.tui.{module_name}")
        screen = getattr(module, screen_name, None)
        for op in getattr(screen, "OPERATIONS", ()):  # (key, label, method, ...)
            rows.append(dict(
                surface=module_name, subject=module_name, key=op[0],
                key_label=op[0], label=op[1],
                destructive=False, confirmed=False, opens=None,
            ))
    return rows


def global_keys() -> list[dict]:
    """The keys that work from anywhere: bound on the App itself."""
    return [row for row in screen_bindings() if row["surface"] == "app"
            and row["screen"] == "ZcliApp"]


__all__ = ["EXCEPTIONS", "SAME", "gesture", "global_keys", "operation_entries",
           "screen_bindings"]
