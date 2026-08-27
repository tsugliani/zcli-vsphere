"""Every `zcli-vsphere …` line the documentation prints, harvested from the sources.

The README and the two generated pages, because all three are read as instructions and all
three were written by hand. Scanned token by token rather than to the end of the line:
these files also *mention* the tool in prose — "zcli-vsphere reads these files" is a
sentence, not a command — and the scanner cannot tell that apart from a typo.

Two tests read this. One checks that every line is a command line the CLI accepts; the
other runs them. The second is why the scanner learned to join `\\` continuations and to
keep quoted arguments: both used to end a line early, and a line cut in half runs as a
usage error that says nothing about the documentation it came from.
"""

from __future__ import annotations

import html as html_mod
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SOURCES = ("README.md", "tools/spec.py", "tools/spec_content.py", "tools/site_data.py")

# The CLI's own help is documentation too, and the newest of it: each top-level namespace
# ends with examples, and those are the first lines anybody runs. Read from the table
# rather than scraped back out of the rendered help — same lines, no parser in between.
def _help_examples() -> list[tuple[str, str]]:
    import sys

    sys.path.insert(0, str(ROOT))
    from zcli_vsphere.cli.examples import EXAMPLES

    return [(f"cli/examples.py:{name}", command)
            for name, pairs in EXAMPLES.items() for _comment, command in pairs]

# A bare word, or a quoted string. Anything else ends the command: a pipe, a comment, a
# sentence carrying on past it.
TOKEN = re.compile(r'''^(?:"[^"]*"|'[^']*'|(?:[A-Za-z0-9$_.,@:/*+=%{}-]|\[|\])+)$''')
ENDS = ("|", ">", ">>", "#", "&&", ";")


def _joined(text: str) -> list[str]:
    """Lines, with `\\` continuations folded into the line they continue.

    `datastore add` is documented over three lines with a backslash on each, which the
    scanner used to read as three commands — the first of them missing every option that
    made it valid.
    """
    out: list[str] = []
    for line in text.splitlines():
        if out and out[-1].rstrip().endswith("\\"):
            out[-1] = out[-1].rstrip()[:-1].rstrip() + " " + line.strip()
            continue
        out.append(line)
    return out


def _words(text: str) -> list[str]:
    """Whitespace-separated words, except that a quoted argument is one word.

    `vm keys zbox-01 "systemctl restart sshd" @enter` is four arguments, and splitting it
    on spaces made the third one `"systemctl` — which is not a token, so the scanner
    stopped there and the documented line ran as `vm keys zbox-01`, exiting 2 with
    "nothing to send".
    """
    import shlex

    try:
        lexer = shlex.shlex(text, posix=False)
        lexer.whitespace_split = True
        lexer.commenters = ""
        return list(lexer)
    except ValueError:      # an apostrophe in prose leaves a quote open
        return text.split()


def docstring_examples() -> list[tuple[str, str]]:
    """`(source, command line)` for every example indented inside a command's own help.

    The namespace tables are read from `EXAMPLES`; these are the ones written into a
    command's docstring — `vm keys` shows four, because typing at a console is a thing
    nobody guesses the shape of. They are checked against the command tree rather than run:
    one of them writes a screenshot to a path, and a sweep that runs it leaves a file
    behind on somebody's machine.
    """
    import sys

    sys.path.insert(0, str(ROOT))
    import typer.main

    from zcli_vsphere.cli import app as cli_app

    def walk(command, path=()):
        subs = getattr(command, "commands", None)
        if subs:
            for name, sub in subs.items():
                yield from walk(sub, (*path, name))
            return
        yield path, command

    out: list[tuple[str, str]] = []
    for path, command in walk(typer.main.get_command(cli_app)):
        for line in (command.help or "").splitlines():
            if not (line.startswith("    ") and line.strip().startswith("zcli-vsphere ")):
                continue
            # Up to the shell, not past it: several of these end in a `jq` filter, and
            # `-r` is an option of `jq` rather than of the command in front of it.
            command = line.strip()
            for ender in (" | ", " > ", " >> ", " && ", "; ", "  # "):
                command = command.split(ender, 1)[0]
            out.append((f"help:{' '.join(path)}", command.rstrip("\\").strip()))
    return out


def documented_commands() -> list[tuple[str, str]]:
    """`(source, command line)` for every example in the documentation."""
    found: list[tuple[str, str]] = list(_help_examples())
    for name in SOURCES:
        text = html_mod.unescape((ROOT / name).read_text())
        for line in _joined(text):
            if "zcli-vsphere " not in line:
                continue
            words = _words(line[line.index("zcli-vsphere "):])
            command = ["zcli-vsphere"]
            for word in words[1:]:
                if word in ENDS or word.startswith("#"):
                    break
                # The last argument of a command written inside a Python string ends the
                # string: `... NFS-05:/ISOS",`. Closing punctuation is source, not command
                # — and dropping the whole word instead cut the argument that made the line
                # valid, so the sweep ran `upload pyproject.toml` with nowhere to put it.
                trimmed = word.rstrip('",\')')
                closes = trimmed != word and TOKEN.match(trimmed)
                if closes:
                    command.append(trimmed)
                    break
                if not TOKEN.match(word):
                    break
                command.append(word)
            if len(command) > 1:
                found.append((name, " ".join(command)))
    return found


__all__ = ["docstring_examples", "documented_commands"]
