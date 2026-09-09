"""``policy storage`` — storage policies (SPBM): list, inspect, and CRUD for vSAN policies.

Under `policy storage` rather than `policy`, so `policy compute` (VM-host affinity and the
other compute policies vCenter keeps) has a home if it is ever added.

The read verbs (`list`, `get`) join what SPBM knows to the names on this vCenter; the write
verbs (`create`, `update`, `rm`) are the counterpart the tool did not have — a zPod's FTT=0
policy made from the command line rather than the client. Two guards are the point of it:

* a **system-created** policy (vCenter's own — `systemCreatedProfileType` is set) is read but
  never written, so `update`/`rm` refuse it by name rather than failing mid-call;
* a policy **in use** is never deleted. `rm` refuses while any VM home or disk references it
  and lists them, and `update` — which makes vCenter reapply the policy to everything on it —
  says how many that is and asks for the name typed back first.

Only the vSAN capability namespace is exposed: it is the one a zPod's storage answers to.
`--vsan-ftt` is the headline; `--rule KEY=VALUE` reaches any other vSAN capability, validated
and typed against what vCenter declares rather than a hard-coded list.
"""

from __future__ import annotations

import typer
from rich.padding import Padding
from rich.text import Text

from .. import policies, render, theme
from ..errors import UsageError
from ..vapps import confirm_by_name

# vSAN capability ids given the vSphere client's own wording, trimmed, for the summary line.
# Anything not here shows by its raw id, so a capability added by a newer vCenter still reads.
_FRIENDLY = {
    "hostFailuresToTolerate": "FTT",
    "subFailuresToTolerate": "sub-FTT",
    "stripeWidth": "stripes",
    "proportionalCapacity": "object reservation %",
    "cacheReservation": "cache reservation %",
    "iopsLimit": "IOPS limit",
    "checksumDisabled": "checksum disabled",
    "forceProvisioning": "force provisioning",
    "compressionDisabled": "compression disabled",
    "replicaPreference": "FTT method",
    "storageType": "storage type",
    "locality": "locality",
}


def _rule_label(rule_id: str, value) -> str:
    """`FTT=0`, `stripes=2`, `force provisioning=yes` — one capability, read as a person would."""
    name = _FRIENDLY.get(rule_id, rule_id)
    if isinstance(value, bool):
        value = "yes" if value else "no"
    return f"{name}={value}"


def _summary(rules: list[dict]) -> str:
    """The one-line rule set for the `list` table — every capability, in the order stored.

    Not filtered by subprofile name: vCenter labels its own subprofile ``VSAN sub-profile``
    and a created one ``VSAN``, and both are the single vSAN subprofile this tool deals in.
    """
    return " · ".join(_rule_label(r["id"], r["value"]) for r in rules) or "—"


def register(policy_app: typer.Typer) -> None:
    # `policy storage`, not `policy`: vCenter has compute policies too (VM-host affinity and
    # the like), and leaving `policy compute` free for them keeps the storage verbs from
    # having to move once they land. Everything here hangs off the `storage` sub-group.
    storage = typer.Typer(no_args_is_help=True)

    def _collect_rules(session, vsan_ftt, rule_opts) -> list[tuple[str, object]]:
        """The `(id, value)` rules for a create/update, from `--vsan-ftt` and each `--rule`.

        Every key is checked against the vSAN capabilities vCenter declares and its value
        coerced to that capability's type, so a typo or a wrong type is refused here rather
        than accepted into a broken profile. Later `--rule` for the same key wins.
        """
        caps = policies.vsan_capabilities(session)
        rules: dict[str, object] = {}
        if vsan_ftt is not None:
            rules["hostFailuresToTolerate"] = int(vsan_ftt)
        for spec in rule_opts or []:
            if "=" not in spec:
                raise UsageError(f"--rule takes KEY=VALUE, got {spec!r}")
            key, raw = spec.split("=", 1)
            key = key.strip()
            if key.upper().startswith("VSAN."):
                key = key.split(".", 1)[1]
            if key not in caps:
                near = ", ".join(sorted(caps)[:8])
                raise UsageError(f"{key!r} is not a vSAN capability — one of: {near}, …")
            type_name, _label = caps[key]
            rules[key] = policies.coerce(type_name, raw.strip())
        if not rules:
            raise UsageError("a policy needs at least one rule — e.g. --vsan-ftt 0")
        return list(rules.items())

    # What references a policy is reported by its parent VMs, not by disk: a VM with three
    # disks on the policy is one thing to reassign, and a comma list of them all is what the
    # `(a, b, c)` form became unreadable at. The VMs are a bulleted list; the count is VMs.
    _IN_USE_CAP = 12   # bullets before "… and N more"; --json still carries every one

    def _in_use_headline(used: dict) -> str:
        """`3 VMs`, or `2 objects` when a reference would not resolve to a name."""
        count = len(used["vms"]) or used["count"]
        noun = "VM" if used["vms"] else "object"
        return f"{count} {noun}" + ("" if count == 1 else "s")

    def _vm_bullets(used: dict) -> str:
        """The VMs as a newline-joined bulleted block, for an error's ``detail`` field."""
        lines = [f"• {name}" for name in used["vms"][:_IN_USE_CAP]]
        if len(used["vms"]) > _IN_USE_CAP:
            lines.append(f"… and {len(used['vms']) - _IN_USE_CAP} more (see --json)")
        return "\n".join(lines)

    def _print_in_use(out, used: dict) -> None:
        """The same bulleted VMs, for a console rather than an error — `get` and `update`."""
        for name in used["vms"][:_IN_USE_CAP]:
            out.print(Padding(Text(f"• {name}", style="muted"), (0, 0, 0, 4)))
        if len(used["vms"]) > _IN_USE_CAP:
            out.print(Padding(Text(f"… and {len(used['vms']) - _IN_USE_CAP} more (see --json)",
                                   style="muted"), (0, 0, 0, 4)))

    # ── read ─────────────────────────────────────────────────────────────────
    @storage.command("list")
    def policy_list(ctx: typer.Context) -> None:
        """Every storage policy on this vCenter, with its rules and which are vCenter's own."""
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        rows = policies.catalog(session)

        if state.as_json:
            render.print_json([
                {"name": p["name"], "id": p["id"], "builtin": p["builtin"],
                 "description": p["description"],
                 "rules": [{"id": r["id"], "value": r["value"]} for r in p["rules"]]}
                for p in rows])
            return

        out = render.console()
        out.print()
        if not rows:
            out.print(Padding(Text("no storage policies on this vCenter", style="muted"),
                              (0, 0, 1, 2)))
            return
        grid = render.grid(padding=(0, 1))
        grid.add_column("NAME", width=40, no_wrap=False, overflow="fold")
        grid.add_column("KIND", width=7)
        grid.add_column("RULES", no_wrap=False, overflow="fold")
        for policy in rows:
            grid.add_row(
                Text(policy["name"], style="ink"),
                Text("system" if policy["builtin"] else "user",
                     style="muted" if policy["builtin"] else "accent"),
                Text(_summary(policy["rules"]), style="muted"))
        out.print(Padding(grid, (0, 0, 1, 2)))
        users = sum(1 for p in rows if not p["builtin"])
        out.print(Padding(
            Text(f"{len(rows)} policies · {users} user-defined · "
                 "system policies are vCenter's own and are not editable here", style="muted"),
            (0, 0, 1, 2)))

    @storage.command("get")
    def policy_get(ctx: typer.Context, name: str) -> None:
        """One policy in full — its rules, and everything that uses it."""
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        _pm, content = policies.find(session, name)
        described = policies._describe(content)
        used = policies.entities_using(session, content)

        if state.as_json:
            render.print_json({
                "name": described["name"], "id": described["id"],
                "builtin": described["builtin"], "description": described["description"],
                "rules": [{"id": r["id"], "value": r["value"]} for r in described["rules"]],
                "in_use": {"homes": used["homes"], "disks": used["disks"],
                           "count": used["count"], "vms": used["vms"]}})
            return

        out = render.console()
        out.print()
        head = Text("  ")
        head.append(described["name"], style="bold")
        head.append("  ")
        head.append("system policy" if described["builtin"] else "user policy",
                    style="muted" if described["builtin"] else "accent")
        out.print(head)
        if described["description"]:
            out.print(Padding(Text(described["description"], style="muted"), (0, 0, 0, 2)))
        out.print()
        grid = render.grid(padding=(0, 1))
        grid.add_column("CAPABILITY", width=28)
        grid.add_column("VALUE", no_wrap=False, overflow="fold")
        for rule in described["rules"]:
            grid.add_row(Text(_FRIENDLY.get(rule["id"], rule["id"]), style="ink"),
                         Text(str(rule["value"]), style="accent"))
        out.print(Padding(grid, (0, 0, 1, 2)))
        if used["vms"] or used["count"]:
            out.print(Padding(Text(f"in use by {_in_use_headline(used)}", style="muted"),
                              (0, 0, 0, 2)))
            _print_in_use(out, used)
            out.print()
        else:
            out.print(Padding(Text("in use by nothing", style="muted"), (0, 0, 1, 2)))

    @storage.command("vms")
    def policy_vms(
        ctx: typer.Context,
        name: str,
        tree: bool = typer.Option(False, "--tree",
                                  help="Expand each VM to the home and disks on the policy."),
    ) -> None:
        """The VMs a policy is on — a flat list, or a policy → VM → disk tree with --tree."""
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        _pm, content = policies.find(session, name)
        used = policies.entities_using(session, content)

        if state.as_json:
            render.print_json({"policy": content.name, "count": len(used["vms"]),
                               "vms": used["by_vm"]})
            return

        out = render.console()
        out.print()
        if not used["by_vm"]:
            out.print(Padding(Text(f"no VM uses {content.name}", style="muted"), (0, 0, 1, 2)))
            return

        if tree:
            # policy (header) → VM (depth 0) → the home and disks on it (depth 1). The disk
            # is named by its file, which is the identifier that tells two disks of one VM
            # apart — the detail the flat list drops on purpose and the tree exists to show.
            head = Text("  ")
            head.append(content.name, style="bold")
            head.append(f"  {_summary(policies._rules_of(content))}", style="muted")
            out.print(head)
            # (depth, label, datastore) — the datastore is where the object sits now, shown
            # for each disk and home so the tree is a full reference, not only a name.
            rows: list[tuple[int, str, str]] = []
            for vm in used["by_vm"]:
                rows.append((0, vm["name"], ""))
                for disk in vm["disks"]:
                    rows.append((1, disk["file"] or f"disk {disk['key']}", disk["datastore"]))
                if vm["home"]:
                    rows.append((1, "home (VM directory)", vm["home_datastore"]))
            stems = render.tree_prefixes([depth for depth, *_rest in rows], indent="  ")
            labels = [label for _depth, label, _ds in rows]
            column = render.tree_column(stems, labels) + 3
            for (depth, label, datastore), stem in zip(rows, stems, strict=True):
                line = Text(stem, style=theme.LINE)
                if datastore:
                    line.append(f"{label:<{column - len(stem)}}", style="muted")
                    line.append(f"· {datastore}", style="accent")
                else:
                    line.append(label, style="ink" if depth == 0 else "muted")
                out.print(line)
        else:
            out.print(Padding(Text(f"{_in_use_headline(used)} on {content.name}",
                                   style="muted"), (0, 0, 0, 2)))
            _print_in_use(out, used)
        out.print()

    # ── write ────────────────────────────────────────────────────────────────
    def _plan_lines(out, verb: str, name: str, rules, description: str) -> None:
        out.print()
        out.print(Padding(Text(f"{verb} {name}", style="bold"), (0, 0, 1, 2)))
        if description:
            out.print(Padding(Text(description, style="muted"), (0, 0, 1, 4)))
        for rule_id, value in rules:
            render.step(out, "rule", _rule_label(rule_id, value), "")
        out.print()

    @storage.command("create")
    def policy_create(
        ctx: typer.Context,
        name: str,
        vsan_ftt: int = typer.Option(None, "--vsan-ftt",
                                     help="Primary failures to tolerate. 0 is no redundancy."),
        rule: list[str] = typer.Option(None, "--rule",
                                       help="Any vSAN capability, KEY=VALUE. Repeatable."),
        description: str = typer.Option("", "--description", "-d"),
    ) -> None:
        """Create a vSAN storage policy — e.g. an FTT=0 policy for a zPod's single-node vSAN."""
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        if any(p["name"] == name for p in policies.catalog(session)):
            raise UsageError(
                f"a policy named {name!r} already exists — `policy update` it, or choose "
                "another name")
        rules = _collect_rules(session, vsan_ftt, rule)

        if state.dry_run:
            if state.as_json:
                render.print_json({"dry_run": True, "action": "create", "name": name,
                                   "description": description,
                                   "rules": [{"id": k, "value": v} for k, v in rules]})
                return
            _plan_lines(render.console(), "would create", name, rules, description)
            return

        profile_id = policies.create_vsan(session, name, description, rules)
        if state.as_json:
            render.print_json({"action": "create", "name": name, "id": profile_id,
                               "rules": [{"id": k, "value": v} for k, v in rules]})
            return
        out = render.console()
        out.print()
        render.step(out, "created", name, "vSAN storage policy")
        for rule_id, value in rules:
            render.step(out, "rule", _rule_label(rule_id, value), "")
        out.print()

    @storage.command("update")
    def policy_update(
        ctx: typer.Context,
        name: str,
        vsan_ftt: int = typer.Option(None, "--vsan-ftt"),
        rule: list[str] = typer.Option(None, "--rule",
                                       help="Any vSAN capability, KEY=VALUE. Repeatable."),
        confirm: str = typer.Option(None, "--confirm", help="Type the policy name."),
        yes: bool = typer.Option(False, "-y", "--yes", help="Skip the name confirmation."),
    ) -> None:
        """Replace a policy's rules. vCenter reapplies it to everything using it."""
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        _pm, content = policies.find(session, name)
        if policies._builtin(content):
            raise UsageError(
                f"{name!r} is a system policy — vCenter owns it and it cannot be changed here")
        rules = _collect_rules(session, vsan_ftt, rule)
        used = policies.entities_using(session, content)

        out = render.console()
        if state.dry_run:
            if state.as_json:
                render.print_json({"dry_run": True, "action": "update", "name": content.name,
                                   "rules": [{"id": k, "value": v} for k, v in rules],
                                   "reapplies_to": {"homes": used["homes"],
                                                    "disks": used["disks"]}})
                return
            _plan_lines(out, "would update", content.name, rules, "")
            if used["count"]:
                out.print(Padding(Text(f"{theme.WARN} reapplies to {_in_use_headline(used)}",
                                       style="warn"), (0, 0, 0, 2)))
                _print_in_use(out, used)
                out.print()
            else:
                out.print(Padding(Text("reapplies to nothing — used by no VM",
                                       style="muted"), (0, 0, 1, 2)))
            return

        if used["count"]:
            out.print()
            out.print(Padding(Text(f"{theme.WARN} this reapplies the policy to "
                                   f"{_in_use_headline(used)}", style="warn"), (0, 0, 0, 2)))
            _print_in_use(out, used)
            out.print()
            if not (state.yes or yes):
                confirm_by_name(content.name,
                                confirm or typer.prompt(f"  Type the policy name ({content.name})"))

        policies.update_vsan(session, content, rules)
        if state.as_json:
            render.print_json({"action": "update", "name": content.name,
                               "rules": [{"id": k, "value": v} for k, v in rules]})
            return
        out.print()
        render.step(out, "updated", content.name, "")
        for rule_id, value in rules:
            render.step(out, "rule", _rule_label(rule_id, value), "")
        out.print()

    @storage.command("rm")
    def policy_rm(
        ctx: typer.Context,
        name: str,
        confirm: str = typer.Option(None, "--confirm", help="Type the policy name."),
        yes: bool = typer.Option(False, "-y", "--yes", help="Skip the name confirmation."),
    ) -> None:
        """Delete a storage policy. Refused while anything still uses it."""
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        _pm, content = policies.find(session, name)
        if policies._builtin(content):
            raise UsageError(
                f"{name!r} is a system policy — vCenter owns it, it cannot be removed")
        used = policies.entities_using(session, content)
        if used["count"]:
            raise UsageError(
                f"{name!r} is in use by {_in_use_headline(used)} — reassign them onto "
                "another policy first; a policy is never deleted while something depends "
                "on it",
                detail=_vm_bullets(used))

        if state.dry_run:
            if state.as_json:
                render.print_json({"dry_run": True, "action": "delete", "name": content.name})
                return
            out = render.console()
            out.print()
            out.print(Padding(Text(f"would delete {content.name} · used by nothing",
                                   style="bold"), (0, 0, 1, 2)))
            return

        if not (state.yes or yes):
            confirm_by_name(content.name,
                            confirm or typer.prompt(f"  Type the policy name to confirm "
                                                    f"({content.name})"))
        policies.delete(session, content)
        if state.as_json:
            render.print_json({"action": "delete", "name": content.name})
            return
        out = render.console()
        out.print()
        render.step(out, "deleted", content.name, "")
        out.print()

    policy_app.add_typer(
        storage, name="storage",
        help="Storage policies (SPBM): the rules a datastore must satisfy to hold a disk.")
