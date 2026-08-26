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

# Two switch groups under `network`, and two rather than one on purpose: a distributed
# switch is one object across every host that joins it, has a version and can be upgraded;
# a standard vSwitch is one host's own and has neither. Their pages answer different
# questions, so a single `switch info` would be a page with half its rows blank depending
# on what you named.
switch_app = typer.Typer(no_args_is_help=True)
std_switch_app = typer.Typer(no_args_is_help=True)
net_app.add_typer(switch_app, name="switch",
                  help="Distributed switches: version, uplinks, policies, portgroups.")
net_app.add_typer(std_switch_app, name="vswitch",
                  help="Standard switches, per host: uplinks, security, teaming.")

vm_app.add_typer(snap_app, name="snapshot",
                 help="Read a VM's snapshots: the tree, and what it is costing.")
