"""The `policy` command group — its output shape, and the two guards that are the point.

SPBM is a side endpoint the recorded estate cannot answer, so these fake the `policies`
layer and drive the CLI on top of it: the real risk in a policy command is not talking to
vCenter, it is the guard that decides *whether* to. Two are asserted here and again live —

* a **system-created** policy is refused by `update`/`rm` before any call is made;
* a policy **in use** is never deleted, and `update` warns how much it will reapply to —

because both are the kind of check that is easy to write and easy to have quietly stop
firing. The value coercion (`--rule stripeWidth=2` is an int, `checksumDisabled=true` a
bool) is here too: a wrong type is a profile vCenter rejects, so it is caught before the call.
"""

from __future__ import annotations

import io
import json as jsonlib
from types import SimpleNamespace as N

import pytest
from rich.console import Console

from tests.clirun import demo_session, invoke
from zcli_vsphere import policies, render

pytestmark = pytest.mark.unit


def _content(name, rules, *, builtin=False, description=""):
    """A stand-in for a PBM profile content object, shaped enough for `_rules_of`/`_describe`."""
    props = [N(id=key, value=value) for key, value in rules]
    sub = N(name="VSAN sub-profile", capability=[N(constraint=[N(propertyInstance=props)])])
    return N(name=name, description=description,
             profileId=N(uniqueId=f"id-{name}"),
             systemCreatedProfileType="VsanDefaultProfile" if builtin else None,
             constraints=N(subProfiles=[sub]))


CAPS = {"hostFailuresToTolerate": ("XSD_INT", "Primary FTT"),
        "stripeWidth": ("XSD_INT", "Stripes"),
        "checksumDisabled": ("XSD_BOOLEAN", "Disable checksum")}


@pytest.fixture
def spbm(monkeypatch):
    """Fakes the `policies` layer over an in-memory set of profiles, recording writes.

    Returns a namespace the test drives (`store`, `used`) and inspects (`created`,
    `updated`, `deleted`), so a command's effect is asserted on the calls it made.
    """
    state = N(store={}, used={}, created=[], updated=[], deleted=[], tags=[])

    def catalog(_session):
        return [policies._describe(c) for c in state.store.values()]

    def find(_session, name):
        exact = [c for c in state.store.values() if c.name == name]
        if len(exact) == 1:
            return object(), exact[0]
        from zcli_vsphere.errors import UsageError
        raise UsageError(f"no storage policy named {name!r}")

    def entities_using(_session, content):
        return state.used.get(content.name,
                              {"homes": 0, "disks": 0, "count": 0, "vms": [], "by_vm": []})

    def create_policy(_session, name, description, vsan_rules, tag_rules):
        state.created.append((name, description, vsan_rules, tag_rules))
        state.store[name] = _content(name, vsan_rules, description=description)
        return f"id-{name}"

    def update_policy(_session, content, vsan_rules, tag_rules):
        state.updated.append((content.name, vsan_rules, tag_rules))

    def delete(_session, content):
        state.deleted.append(content.name)
        state.store.pop(content.name, None)

    def ensure_tag(_session, category, tag):
        state.tags.append((category, tag))
        return category

    monkeypatch.setattr(policies, "catalog", catalog)
    monkeypatch.setattr(policies, "find", find)
    monkeypatch.setattr(policies, "entities_using", entities_using)
    monkeypatch.setattr(policies, "create_policy", create_policy)
    monkeypatch.setattr(policies, "update_policy", update_policy)
    monkeypatch.setattr(policies, "delete", delete)
    monkeypatch.setattr(policies, "vsan_capabilities", lambda _s: CAPS)
    monkeypatch.setattr(policies, "ensure_tag", ensure_tag)
    # A category is "usable" (datastore-associable) once it has been ensured here.
    monkeypatch.setattr(policies, "tag_categories", lambda _s: {c for c, _t in state.tags})
    return state


def _run(monkeypatch, argv, answers=None):
    """`(result, text)` where text is stdout *and* the refusal stream.

    A `UsageError` renders through `render.err_console()`; pointing that at a buffer here —
    wide, so a phrase the assertions look for is never split across a wrap — folds it in.
    """
    errbuf = io.StringIO()
    monkeypatch.setattr(render, "err_console",
                        lambda: Console(file=errbuf, width=300, highlight=False))
    result, out = invoke(monkeypatch, argv, session=demo_session(), answers=answers)
    return result, out + errbuf.getvalue()


# ── read ─────────────────────────────────────────────────────────────────────
def test_list_shows_rules_and_which_are_the_vcenters_own(monkeypatch, spbm):
    spbm.store["zpod-ftt0"] = _content("zpod-ftt0", [("hostFailuresToTolerate", 0)])
    spbm.store["vSAN Default"] = _content("vSAN Default", [("hostFailuresToTolerate", 1)],
                                          builtin=True)
    result, out = _run(monkeypatch, ["policy", "storage", "list"])
    assert result.exit_code == 0, out
    assert "zpod-ftt0" in out and "FTT=0" in out
    assert "user" in out and "system" in out


def test_list_json_is_the_rules_and_the_builtin_flag(monkeypatch, spbm):
    spbm.store["zpod-ftt0"] = _content("zpod-ftt0", [("hostFailuresToTolerate", 0),
                                                     ("stripeWidth", 2)])
    result, out = _run(monkeypatch, ["--json", "policy", "storage", "list"])
    assert result.exit_code == 0, out
    payload = jsonlib.loads(out)
    assert payload[0]["name"] == "zpod-ftt0"
    assert payload[0]["builtin"] is False
    assert {"id": "hostFailuresToTolerate", "value": 0} in payload[0]["rules"]


def test_get_lists_the_parent_vms_using_the_policy(monkeypatch, spbm):
    # A VM with a home and two disks on the policy is one VM to reassign, listed once.
    spbm.store["zpod-ftt0"] = _content("zpod-ftt0", [("hostFailuresToTolerate", 0)])
    spbm.used["zpod-ftt0"] = {"homes": 1, "disks": 2, "count": 3, "vms": ["zbox-policy-demo"]}
    result, out = _run(monkeypatch, ["policy", "storage", "get", "zpod-ftt0"])
    assert result.exit_code == 0, out
    assert "in use by 1 VM" in out            # VMs, not "1 home and 2 disks"
    assert "• zbox-policy-demo" in out        # bulleted, not "(zbox-policy-demo)"


def test_vms_lists_the_parent_vms_flat(monkeypatch, spbm):
    spbm.store["p"] = _content("p", [("hostFailuresToTolerate", 0)])
    spbm.used["p"] = {"homes": 0, "disks": 2, "count": 2, "vms": ["zbox-a"],
                      "by_vm": [{"name": "zbox-a", "moref": "vm-1", "home": False,
                                 "disks": [{"key": 2000, "file": "a.vmdk"},
                                           {"key": 2001, "file": "a_1.vmdk"}]}]}
    result, out = _run(monkeypatch, ["policy", "storage", "vms", "p"])
    assert result.exit_code == 0, out
    # One VM, though two of its disks are on the policy — deduped to the parent.
    assert "1 VM on p" in out and "• zbox-a" in out


def test_vms_tree_shows_the_disk_its_datastore_and_the_home(monkeypatch, spbm):
    spbm.store["p"] = _content("p", [("hostFailuresToTolerate", 0)])
    spbm.used["p"] = {"homes": 1, "disks": 1, "count": 2, "vms": ["zbox-a"],
                      "by_vm": [{"name": "zbox-a", "moref": "vm-1", "home": True,
                                 "home_datastore": "vsan01",
                                 "disks": [{"key": 2000, "file": "a.vmdk",
                                            "datastore": "vsan01"}]}]}
    result, out = _run(monkeypatch, ["policy", "storage", "vms", "p", "--tree"])
    assert result.exit_code == 0, out
    assert "zbox-a" in out and "a.vmdk" in out and "home" in out
    assert "vsan01" in out           # the datastore the disk sits on, for reference


def test_vms_json_is_the_by_vm_breakdown(monkeypatch, spbm):
    spbm.store["p"] = _content("p", [("hostFailuresToTolerate", 0)])
    spbm.used["p"] = {"homes": 0, "disks": 1, "count": 1, "vms": ["zbox-a"],
                      "by_vm": [{"name": "zbox-a", "moref": "vm-1", "home": False,
                                 "home_datastore": "",
                                 "disks": [{"key": 2000, "file": "a.vmdk",
                                            "datastore": "nfs-01"}]}]}
    result, out = _run(monkeypatch, ["--json", "policy", "storage", "vms", "p"])
    assert result.exit_code == 0, out
    payload = jsonlib.loads(out)
    assert payload["policy"] == "p" and payload["count"] == 1
    assert payload["vms"][0]["disks"][0] == {"key": 2000, "file": "a.vmdk",
                                             "datastore": "nfs-01"}


def test_vms_says_when_nothing_uses_the_policy(monkeypatch, spbm):
    spbm.store["p"] = _content("p", [("hostFailuresToTolerate", 0)])
    result, out = _run(monkeypatch, ["policy", "storage", "vms", "p"])
    assert result.exit_code == 0 and "no VM uses p" in out


def test_the_in_use_vm_list_is_bulleted_and_capped(monkeypatch, spbm):
    spbm.store["big"] = _content("big", [("hostFailuresToTolerate", 0)])
    vms = [f"zbox-{n:02d}" for n in range(20)]
    spbm.used["big"] = {"homes": 20, "disks": 40, "count": 60, "vms": vms}
    result, out = _run(monkeypatch, ["policy", "storage", "get", "big"])
    assert result.exit_code == 0, out
    assert "in use by 20 VMs" in out
    assert "• zbox-00" in out and "• zbox-11" in out   # first twelve shown
    assert "and 8 more" in out                          # the rest summarised
    assert "• zbox-19" not in out


# ── create ───────────────────────────────────────────────────────────────────
def test_create_coerces_each_rule_to_its_declared_type(monkeypatch, spbm):
    result, out = _run(monkeypatch, ["policy", "storage", "create", "zpod-ftt0", "--vsan-ftt", "0",
                                     "--rule", "stripeWidth=2",
                                     "--rule", "checksumDisabled=true"])
    assert result.exit_code == 0, out
    (_name, _desc, rules, _tags), = spbm.created
    assert ("hostFailuresToTolerate", 0) in rules       # int, not "0"
    assert ("stripeWidth", 2) in rules                  # int
    assert ("checksumDisabled", True) in rules          # bool, not "true"


def test_create_refuses_a_name_that_exists(monkeypatch, spbm):
    spbm.store["zpod-ftt0"] = _content("zpod-ftt0", [("hostFailuresToTolerate", 0)])
    result, out = _run(monkeypatch, ["policy", "storage", "create", "zpod-ftt0", "--vsan-ftt", "0"])
    assert result.exit_code == 2 and "already exists" in out
    assert not spbm.created


def test_create_refuses_an_unknown_capability(monkeypatch, spbm):
    result, out = _run(monkeypatch, ["policy", "storage", "create", "p", "--rule", "notAThing=1"])
    assert result.exit_code == 2 and "not a vSAN capability" in out
    assert not spbm.created


def test_create_needs_at_least_one_rule(monkeypatch, spbm):
    result, out = _run(monkeypatch, ["policy", "storage", "create", "p"])
    assert result.exit_code == 2 and "at least one rule" in out


def test_create_dry_run_writes_nothing(monkeypatch, spbm):
    result, out = _run(monkeypatch, ["--dry-run", "policy", "storage", "create", "zpod-ftt0",
                                     "--vsan-ftt", "0"])
    assert result.exit_code == 0 and "would create" in out
    assert not spbm.created


def test_create_a_tag_based_policy_ensures_the_tag_and_builds_the_rule(monkeypatch, spbm):
    result, out = _run(monkeypatch, ["policy", "storage", "create", "nfs-standard",
                                     "--tag", "tier:gold"])
    assert result.exit_code == 0, out
    assert ("tier", "gold") in spbm.tags               # the category/tag was ensured
    (_name, _desc, vsan_rules, tag_rules), = spbm.created
    assert vsan_rules == [] and tag_rules == [("tier", ["gold"])]
    assert "tag tier: gold" in out


def test_create_can_combine_vsan_and_tag_rules(monkeypatch, spbm):
    result, out = _run(monkeypatch, ["policy", "storage", "create", "both",
                                     "--vsan-ftt", "1", "--tag", "tier:gold"])
    assert result.exit_code == 0, out
    (_n, _d, vsan_rules, tag_rules), = spbm.created
    assert vsan_rules == [("hostFailuresToTolerate", 1)]
    assert tag_rules == [("tier", ["gold"])]


def test_create_rejects_a_tag_without_a_category(monkeypatch, spbm):
    result, out = _run(monkeypatch, ["policy", "storage", "create", "p", "--tag", "gold"])
    assert result.exit_code == 2 and "CATEGORY:TAG" in out
    assert not spbm.created


# ── update / rm guards ───────────────────────────────────────────────────────
def test_update_refuses_a_system_policy(monkeypatch, spbm):
    spbm.store["vSAN Default"] = _content("vSAN Default", [("hostFailuresToTolerate", 1)],
                                          builtin=True)
    result, out = _run(monkeypatch, ["policy", "storage", "update", "vSAN Default", "--vsan-ftt", "0"])
    assert result.exit_code == 2 and "system policy" in out
    assert not spbm.updated


def test_update_warns_and_confirms_when_the_policy_is_in_use(monkeypatch, spbm):
    spbm.store["zpod-ftt0"] = _content("zpod-ftt0", [("hostFailuresToTolerate", 0)])
    spbm.used["zpod-ftt0"] = {"homes": 2, "disks": 3, "count": 5, "vms": ["a", "b"]}
    # The name typed back at the prompt. `--confirm NAME` was the non-interactive form and
    # went with the rule that `-y` is the only way past a confirmation.
    import typer

    monkeypatch.setattr(typer, "prompt", lambda *a, **k: "zpod-ftt0")
    result, out = _run(monkeypatch, ["policy", "storage", "update", "zpod-ftt0", "--vsan-ftt", "1"])
    assert result.exit_code == 0, out
    assert "reapplies" in out and spbm.updated == [("zpod-ftt0", [("hostFailuresToTolerate", 1)], [])]


def test_rm_refuses_while_the_policy_is_in_use(monkeypatch, spbm):
    spbm.store["zpod-ftt0"] = _content("zpod-ftt0", [("hostFailuresToTolerate", 0)])
    spbm.used["zpod-ftt0"] = {"homes": 1, "disks": 0, "count": 1, "vms": ["zbox-policy-demo"]}
    result, out = _run(monkeypatch, ["-y", "policy", "storage", "rm", "zpod-ftt0"])
    assert result.exit_code == 2 and "in use" in out
    assert not spbm.deleted


def test_rm_refuses_a_system_policy(monkeypatch, spbm):
    spbm.store["vSAN Default"] = _content("vSAN Default", [("hostFailuresToTolerate", 1)],
                                          builtin=True)
    result, out = _run(monkeypatch, ["-y", "policy", "storage", "rm", "vSAN Default"])
    assert result.exit_code == 2 and "system policy" in out
    assert not spbm.deleted


def test_rm_deletes_an_unused_policy(monkeypatch, spbm):
    spbm.store["zpod-ftt0"] = _content("zpod-ftt0", [("hostFailuresToTolerate", 0)])
    result, out = _run(monkeypatch, ["-y", "policy", "storage", "rm", "zpod-ftt0"])
    assert result.exit_code == 0, out
    assert spbm.deleted == ["zpod-ftt0"]


def test_rm_dry_run_deletes_nothing(monkeypatch, spbm):
    spbm.store["zpod-ftt0"] = _content("zpod-ftt0", [("hostFailuresToTolerate", 0)])
    result, out = _run(monkeypatch, ["--dry-run", "policy", "storage", "rm", "zpod-ftt0"])
    assert result.exit_code == 0 and "would delete" in out
    assert not spbm.deleted
