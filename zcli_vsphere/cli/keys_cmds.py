"""``vm keys`` and ``vm screenshot`` — typing into a console, and reading it back."""

from __future__ import annotations

from pathlib import Path

import typer
from rich.padding import Padding
from rich.table import Table
from rich.text import Text

from .. import clipboard, config, inventory, keystrokes, ops, render, theme
from ..errors import UsageError


def register(vm_app: typer.Typer, config_app: typer.Typer) -> None:
    @vm_app.command("keys")
    def vm_keys(
        ctx: typer.Context,
        ref: str = typer.Argument(..., help="VM name, path, moref or glob."),
        items: list[str] = typer.Argument(
            None, help='Literal text and @keys, e.g. "root" @enter @wait:1s "pw" @enter'
        ),
        delay: int = typer.Option(40, "--delay", help="ms between keystrokes."),
        repeat: int = typer.Option(1, "--repeat", help="Repeat the whole sequence."),
        script: Path = typer.Option(None, "--script", help="Read items from a file."),
        macro: str = typer.Option(None, "--macro", help="A saved sequence."),
        filter_: list[str] = typer.Option(None, "--filter", help="Send to every match."),
        yes: bool = typer.Option(False, "-y", "--yes"),
    ) -> None:
        """Type into a VM's virtual keyboard via PutUsbScanCodes.

        Items are positional and ordered, so one command is one connection:

            vm keys web01 "root" @enter @wait:1s "secret" @enter

        @wait:2s pauses, @0x52 sends a raw HID code, @@ is a literal @.
        """
        from . import state_of

        state = state_of(ctx)
        sequence_items: list[str] = []

        if macro:
            saved = state.cfg.macros.get(macro)
            if saved is None:
                raise UsageError(
                    f"no macro named {macro}",
                    detail="available: " + ", ".join(sorted(state.cfg.macros)) or None,
                    hint="zcli-vsphere config macro list",
                )
            sequence_items.extend(saved.items)
        if script:
            if not script.exists():
                raise UsageError(f"no such file: {script}")
            sequence_items.extend(keystrokes.parse_script(script.read_text()))
        sequence_items.extend(items or [])

        if not sequence_items:
            raise UsageError(
                "nothing to send",
                hint='vm keys web01 "root" @enter   ·   --script f.keys   ·   --macro name',
            )

        # Encode before touching the VM: an unmappable character must abort the whole
        # send, not leave half a password in a login prompt.
        sequence = keystrokes.encode(sequence_items * repeat)

        if state.dry_run:
            rows = keystrokes.describe(sequence)
            if state.as_json:
                render.print_json(rows)
                return
            grid = Table(box=None, show_edge=False, pad_edge=False, padding=(0, 1),
                         header_style="table.header")
            for header, width in (("ITEM", 22), ("HID", 6), ("USBHIDCODE", 12), ("MODIFIERS", 20)):
                grid.add_column(header, width=width)
            for row in rows:
                grid.add_row(row["item"], row["hid"], row["usbhidcode"], row["modifiers"])
            out = render.console()
            out.print()
            out.print(Padding(grid, (0, 0, 0, 2)))
            out.print(
                Padding(Text(f"{len(sequence)} key events · nothing sent", style="muted"),
                        (1, 0, 1, 2))
            )
            return

        from .ops_cmds import _report, _targets

        rows = _targets(state, [ref] if ref else [], filter_)
        if not yes and not state.yes:
            out = render.console()
            out.print()
            out.print(
                Padding(
                    Text(f"{theme.WARN} keystrokes land wherever focus already is in the guest",
                         style="warn"),
                    (0, 0, 1, 2),
                )
            )
            names = ", ".join(r.get("name", "?") for r in rows)
            if not typer.confirm(f"  Send {len(sequence)} keystrokes to {names}?", default=False):
                raise typer.Exit(6)

        def send(row: dict) -> str:
            count = keystrokes.send(row["obj"], sequence, delay_ms=delay)
            return f"{count} key events at {delay} ms"

        _report(state, ops.apply_to_many(rows, send), "keys")

    @vm_app.command("screenshot")
    def vm_screenshot(
        ctx: typer.Context,
        ref: str,
        output: Path = typer.Option(None, "-o", "--output", help="Where to write the PNG."),
    ) -> None:
        """Capture the console — the read-back half of `vm keys`."""
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        row = inventory.resolve_one(session, ref, "vm")

        ds_path, png = ops.screenshot(session, row["obj"])
        target = (output or Path(f"{row['name']}.png")).resolve()
        target.write_bytes(png)
        # The path is what you want next: it goes into a ticket, a chat or an image
        # viewer, and selecting it out of a terminal by hand is the friction that stops a
        # feature being used. Absolute, because a bare `vcsa.png` pasted elsewhere means
        # nothing. Never with `--json`: that output is being read by a program, and a
        # program does not paste.
        copied = not state.as_json and clipboard.copy(str(target))

        if state.as_json:
            render.print_json({"vm": row["name"], "datastore_path": str(ds_path),
                              "file": str(target), "bytes": len(png)})
            return

        out = render.console()
        out.print()
        _step(out, "capture", str(ds_path), "CreateScreenshot_Task")
        _step(out, "download", str(target), f"{len(png) / 1024:.0f} KB")
        _step(out, "cleanup", "datastore copy removed", "")
        if copied:
            _step(out, "clipboard", "path copied — ready to paste", "")
        out.print()

    # ── macros live in the encrypted config alongside environments ────────────
    macro_app = typer.Typer(no_args_is_help=True)
    config_app.add_typer(macro_app, name="macro", help="Saved key sequences.")

    @macro_app.command("add")
    def macro_add(
        ctx: typer.Context,
        name: str,
        items: list[str] = typer.Argument(None),
        script: Path = typer.Option(None, "--script"),
        description: str = typer.Option("", "--description"),
    ) -> None:
        """Save a key sequence under a name."""
        from . import state_of

        state = state_of(ctx)
        collected = list(items or [])
        if script:
            if not script.exists():
                raise UsageError(f"no such file: {script}")
            collected = keystrokes.parse_script(script.read_text()) + collected
        if not collected:
            raise UsageError("nothing to save", hint="give items or --script")

        keystrokes.encode(collected)  # validate now, not at 3am
        state.cfg.macros[name] = config.Macro(
            name=name, items=collected, description=description
        )
        config.save(state.cfg)
        render.console().print(
            Padding(Text(f"{theme.OK} saved macro {name} ({len(collected)} items)", style="ok"),
                    (1, 0, 1, 2))
        )

    @macro_app.command("list")
    def macro_list(ctx: typer.Context) -> None:
        """List saved key sequences."""
        from . import state_of

        state = state_of(ctx)
        macros = state.cfg.macros
        if state.as_json:
            render.print_json([m.model_dump() for m in macros.values()])
            return

        out = render.console()
        out.print()
        if not macros:
            out.print(Padding(Text("no macros saved", style="muted"), (0, 0, 1, 2)))
            return
        grid = Table(box=None, show_edge=False, pad_edge=False, padding=(0, 1),
                     header_style="table.header")
        grid.add_column("NAME", width=16)
        grid.add_column("ITEMS", width=6, justify="right")
        grid.add_column("DESCRIPTION", width=34)
        grid.add_column("SEQUENCE", width=40)
        for macro in macros.values():
            grid.add_row(
                Text(macro.name, style="bold"),
                str(len(macro.items)),
                macro.description[:33],
                Text(" ".join(macro.items)[:39], style="muted"),
            )
        out.print(Padding(grid, (0, 0, 1, 2)))

    @macro_app.command("rm")
    def macro_rm(ctx: typer.Context, name: str) -> None:
        """Remove a saved sequence."""
        from . import state_of

        state = state_of(ctx)
        if name not in state.cfg.macros:
            raise UsageError(f"no macro named {name}")
        del state.cfg.macros[name]
        config.save(state.cfg)
        render.console().print(
            Padding(Text(f"{theme.OK} removed macro {name}", style="ok"), (1, 0, 1, 2))
        )


def _step(out, label: str, text: str, note: str = "") -> None:
    """One line of a multi-step operation: what was done, to what, and an aside.

    The middle column is padded to line the asides up, but padding is a minimum and not a
    maximum: `{text:<44}` alone put a 90-character path straight against its own size and
    printed `…/vcsa.png7 KB`. A path is exactly the value most likely to be long, and the
    aside beside it is the one worth reading.
    """
    line = Text("   ")
    line.append(theme.OK, style="ok")
    line.append(" ")
    line.append(f"{label:<10}", style="head")
    line.append(f"{text:<44}" if len(text) < 44 else f"{text}  ", style="ink")
    line.append(note, style="muted")
    out.print(line)
