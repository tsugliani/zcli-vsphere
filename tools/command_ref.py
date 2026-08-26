"""The command tree, as HTML, for the reference pages.

Generated rather than written, for the reason the README's table is: a reference that lists
commands by hand is a reference that is wrong the week after somebody adds one. Every
option, argument, default and help string here comes out of the same Typer objects the CLI
runs — so a renamed flag changes the page, and a command with no help shows as one.

One block per command: the line an operator types, what it does, then its arguments and
options in the order Click holds them. Hidden commands are skipped, because a hidden
command is an alias — `ls` for `list`, `ds` for `datastore` — and listing an alias as a
command is how a reader ends up believing there are two.
"""

from __future__ import annotations

import html as html_mod

# Global flags belong to every command and are documented once, on the conventions page,
# rather than repeated under a hundred headings.
SKIP_OPTIONS = {"-h", "--help"}


def _tree():
    import typer.main

    from zcli_vsphere.cli import app as cli_app

    return typer.main.get_command(cli_app)


def leaves(namespace: str):
    """`(path, command)` for every visible leaf under one top-level name, in tree order.

    A namespace is a *top-level* name — `vm`, `datastore`, `env` — or one of the handful of
    commands that live at the root, like `ls` and `find`. Both are addressed the same way
    here, which is what lets a page group them without knowing which it has.
    """
    root = _tree()
    start = root.commands.get(namespace)
    if start is None:
        return []

    def walk(command, path):
        subs = getattr(command, "commands", None)
        if subs:
            for name, sub in subs.items():
                if getattr(sub, "hidden", False):
                    continue
                yield from walk(sub, (*path, name))
            return
        if not getattr(command, "hidden", False):
            yield list(path), command

    return list(walk(start, (namespace,)))


def _params(command) -> tuple[list[tuple[str, str, str]], list[tuple[str, str, str]]]:
    """`(arguments, options)`, each as `(name, meta, help)`."""
    arguments, options = [], []
    for param in getattr(command, "params", []):
        opts = [opt for opt in getattr(param, "opts", []) if opt not in SKIP_OPTIONS]
        if not opts:
            continue
        help_text = getattr(param, "help", "") or ""
        default = getattr(param, "default", None)
        if getattr(param, "param_type_name", "") == "argument":
            name = param.name.upper()
            meta = "required" if getattr(param, "required", False) else "optional"
            arguments.append((name, meta, help_text))
            continue
        name = " · ".join(opts + [opt for opt in getattr(param, "secondary_opts", [])])
        if getattr(param, "required", False):
            meta = "required"
        elif getattr(param, "is_flag", False):
            meta = "flag"
        elif default not in (None, "", False):
            meta = f"default {default}"
        else:
            meta = getattr(getattr(param, "type", None), "name", "") or ""
        options.append((name, meta, help_text))
    return arguments, options


def _rows(items) -> str:
    return "".join(
        f"<tr><td><code>{html_mod.escape(name)}</code></td>"
        f"<td class=\"meta\">{html_mod.escape(meta)}</td>"
        f"<td>{html_mod.escape(text)}</td></tr>"
        for name, meta, text in items)


def command_html(path: list[str], command) -> str:
    """One command: what you type, what it does, and what it takes."""
    line = "zcli-vsphere " + " ".join(path)
    summary = (getattr(command, "help", "") or "").strip().splitlines()
    headline = summary[0] if summary else ""
    arguments, options = _params(command)

    table = ""
    if arguments or options:
        table = ('<table class="params">'
                 + _rows(arguments) + _rows(options)
                 + "</table>")
    return (f'<div class="cmd" id="cmd-{html_mod.escape("-".join(path))}">'
            f'<h4><code>{html_mod.escape(line)}</code></h4>'
            f'<p>{html_mod.escape(headline)}</p>{table}</div>')


def namespace_html(namespace: str) -> str:
    """Every command under one namespace, with a heading naming it."""
    found = leaves(namespace)
    if not found:
        return ""
    blocks = "".join(command_html(path, command) for path, command in found)
    return (f'<section class="ns" id="ns-{html_mod.escape(namespace)}">'
            f'<h3><code>{html_mod.escape(namespace)}</code>'
            f'<span class="tally">{len(found)} command'
            f'{"" if len(found) == 1 else "s"}</span></h3>{blocks}</section>')


def commands_html(namespaces: tuple[str, ...]) -> str:
    """The generated half of a reference page: every command it documents."""
    sections = "".join(namespace_html(name) for name in namespaces)
    if not sections:
        return ""
    return ('<div class="prose commands"><h3 class="cmdhead">Every command on this page</h3>'
            '<p class="aside">Generated from the command tree, so an option renamed in the '
            'code is renamed here. Global flags — <code>-e</code>, <code>--json</code>, '
            '<code>--dry-run</code>, <code>--all-envs</code> — are on every command and are '
            'documented once, under Conventions.</p>'
            + sections + "</div>")


def top_level_names() -> list[str]:
    """Every visible name at the root of the tree — the namespaces a page can claim."""
    root = _tree()
    return [name for name, command in root.commands.items()
            if not getattr(command, "hidden", False)]


__all__ = ["commands_html", "command_html", "leaves", "namespace_html", "top_level_names"]
