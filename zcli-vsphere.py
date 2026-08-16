#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.13"
# dependencies = [
#   "typer>=0.15",
#   "rich>=13.9",
#   "textual>=1.0",
#   "pyvmomi>=8.0.3",
#   "pydantic>=2.9",
#   "loguru>=0.7",
#   "cryptography>=43.0",
#   "httpx>=0.27",
#   "platformdirs>=4.3",
#   "pyyaml>=6.0",
# ]
# ///
"""zcli-vsphere — zero-install entry point.

Runs straight from a clone with no packaging step: ``./zcli-vsphere.py vm list``.
uv reads the inline dependency block above and builds a cached environment.

This file stays a shim on purpose: all logic lives in the ``zcli_vsphere`` package
next to it, so the ``uvx``/``pip`` install path and this one cannot behave differently.
The dependency list is duplicated from pyproject.toml out of necessity;
tests/test_packaging.py fails if the two drift apart.
"""

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from zcli_vsphere.cli import main  # noqa: E402

if __name__ == "__main__":
    main()
