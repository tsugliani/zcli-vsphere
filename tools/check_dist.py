#!/usr/bin/env python3
"""Check what `uv build` made before it goes to PyPI, where it stays.

A version on PyPI can be deleted but never uploaded again, and mirrors have it within
minutes, so this is the last look: the `pypi` job in `.github/workflows/release.yml` runs it
between `uv build` and `uv publish`, and the slow packaging test runs it on what it builds.

It refuses:

- an sdist carrying a file that must never leave the repository — the labs' credentials
  (`tests/lab.toml`, `tools/lab_setup.py`), local settings (`.claude/`, `*.local.toml`,
  `.env`), or the scratch and generated trees (`docs/`, `runs/`, `site/`). The first sdist
  ever built had three of them;
- a wheel whose README — the page PyPI shows — still has a relative link or picture, which
  resolves on GitHub and on PyPI is a broken image or a 404;
- anything but one wheel and one sdist of the version given, since `uv publish` uploads
  whatever the directory holds.

Standard library only, like `release_notes.py`: a release check should not wait on a
dependency tree it does not use.

    python3 tools/check_dist.py dist --version 0.3.24
"""
from __future__ import annotations

import argparse
import fnmatch
import re
import sys
import tarfile
import zipfile
from email.parser import Parser
from pathlib import Path

# Paths inside the sdist, below its `zcli_vsphere-<version>/` directory. `*` crosses `/`.
NEVER = ("tests/lab.toml", "tools/lab_setup.py", ".claude/*", "*.local.toml", "*.env",
         "docs/*", "runs/*", "site/*")

# A link or picture that is not absolute: no scheme, not an anchor, not rooted.
RELATIVE = re.compile(r'(?:src|href)="(?![a-z][a-z0-9+.-]*:|#|/)[^"]+"'
                      r'|\]\((?![a-z][a-z0-9+.-]*:|#|/)[^)\s]+\)')


def sdist_problems(path: Path) -> list[str]:
    with tarfile.open(path) as tar:
        names = [member.name.split("/", 1)[1] for member in tar.getmembers()
                 if "/" in member.name]
    return [f"{path.name} carries {name}, which must never be published" for name in names
            if any(fnmatch.fnmatch(name, pattern) for pattern in NEVER)]


# Files the package reads at run time that are not Python, so nothing imports them and a
# build that drops one still passes every test run from a checkout. `--svg` embeds the font;
# without it every export fails, and a published version cannot be replaced.
CARRIED = ("zcli_vsphere/assets/mono-nf.woff2", "zcli_vsphere/assets/FONT-LICENSE.txt")


def wheel_problems(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as wheel:
        names = set(wheel.namelist())
        meta = next((name for name in names if name.endswith(".dist-info/METADATA")), None)
        if meta is None:
            return [f"{path.name} has no METADATA"]
        readme = Parser().parsestr(wheel.read(meta).decode()).get_payload() or ""
    missing = [f"{path.name} lacks {name}, which the package reads at run time"
               for name in CARRIED if name not in names]
    if not readme.strip():
        return [*missing, f"{path.name} has no README for PyPI to show"]
    return [*missing, *(f"{path.name}: the README PyPI shows has a relative {link} — it "
                        f"resolves on GitHub only" for link in sorted(set(RELATIVE.findall(readme))))]


def check(dist: Path, version: str | None = None) -> list[str]:
    wheels, sdists = sorted(dist.glob("*.whl")), sorted(dist.glob("*.tar.gz"))
    others = sorted(p.name for p in dist.iterdir()
                    if p.is_file() and p not in (*wheels, *sdists) and p.name != ".gitignore")
    if len(wheels) != 1 or len(sdists) != 1 or others:
        held = ", ".join(p.name for p in (*wheels, *sdists)) or "nothing"
        return [f"{dist} should hold one wheel and one sdist; it holds {held}"
                + (f" and {', '.join(others)}" if others else "")]
    problems = []
    if version:
        for built, wanted in ((wheels[0], f"zcli_vsphere-{version}-py3-none-any.whl"),
                              (sdists[0], f"zcli_vsphere-{version}.tar.gz")):
            if built.name != wanted:
                problems.append(f"{built.name} is not version {version}: the tag and "
                                "zcli_vsphere/__init__.py disagree")
    return problems + sdist_problems(sdists[0]) + wheel_problems(wheels[0])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dist", type=Path, help="the directory `uv build` wrote")
    parser.add_argument("--version", help="the version being released, from the tag")
    args = parser.parse_args()
    problems = check(args.dist, args.version)
    for problem in problems:
        print(f"✗ {problem}", file=sys.stderr)
    if not problems:
        print(f"✓ {args.dist}: one wheel, one sdist, nothing that must stay home, "
              "and a README that works on PyPI")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
