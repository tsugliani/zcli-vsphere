"""The Typer groups every command hangs off, in one place.

They used to be declared at the top of `inv_cmds.py`, which meant any module wanting to
add a command to `vm` or `host` had to import that module — and `inv_cmds.py` was 3,664
lines, so importing it to reach a five-line Typer object pulled in every page builder in
the tool. Here they are eight lines with no dependencies, and the command modules import
this instead of each other.
"""

from __future__ import annotations

import typer

vm_app = typer.Typer(no_args_is_help=True)
host_app = typer.Typer(no_args_is_help=True)
cluster_app = typer.Typer(no_args_is_help=True)
net_app = typer.Typer(no_args_is_help=True)
alarm_app = typer.Typer(no_args_is_help=True)
ds_app = typer.Typer(no_args_is_help=True)
vapp_app = typer.Typer(no_args_is_help=True)
pool_app = typer.Typer(no_args_is_help=True)

# The three that hang off another group rather than off the root.
snap_app = typer.Typer(no_args_is_help=True)
index_app = typer.Typer(no_args_is_help=True)
# `datastore cluster`, not a top-level group: a datastore cluster is a set of datastores,
# it is where a datastore's page sends you, and the two nouns belong in one place. The
# `cluster` group at the root is a *compute* cluster and always has been.
ds_cluster_app = typer.Typer(no_args_is_help=True)

ds_app.add_typer(ds_cluster_app, name="cluster",
                 help="Datastore clusters: what they hold and how Storage DRS treats them.")

vm_app.add_typer(snap_app, name="snapshot",
                 help="Read a VM's snapshots: the tree, and what it is costing.")
