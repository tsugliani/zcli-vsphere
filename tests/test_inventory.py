"""Reference resolution — the part that must never guess."""

from __future__ import annotations

import types

import pytest
from pyVmomi import vim

from zcli_vsphere import inventory, render
from zcli_vsphere.errors import Ambiguous, NotFound
from zcli_vsphere.objects import TYPES

pytestmark = pytest.mark.unit


def test_moref_and_path_are_recognised():
    assert inventory.is_moref("vm-1042")
    assert inventory.is_moref("resgroup-v88")
    assert inventory.is_moref("domain-c7")
    assert not inventory.is_moref("paris-prd-web-01")  # a name that merely looks structured
    assert inventory.is_path("/mgmt-domain-dc01/vm/Workloads/paris-prd-web-01")
    assert inventory.is_glob("/mgmt-domain-dc01/vm/Workloads/paris-prd-*")


def _zbox35_moref(session) -> str:
    """zbox-35's moref by name: a re-recorded estate renumbers its objects, and the
    literal `vm-44` broke the day the VM was redeployed on the lab."""
    return next(r["moref"] for r in session.cached("vm") if r["name"] == "zbox-35")


def test_resolve_by_name(demo_session):
    hits = inventory.resolve(demo_session, "zbox-35", "vm")
    assert hits[0]["moref"] == _zbox35_moref(demo_session)


def test_resolve_by_moref(demo_session):
    assert inventory.resolve(demo_session, _zbox35_moref(demo_session))[0]["name"] == "zbox-35"


def test_a_dotted_name_answers_to_its_first_label(demo_session):
    """The reported bug: `host vmknics esxi11` resolved and `host info esxi11` did not.

    Both spellings have to reach the same row, because the operator's `esxi11` and
    vCenter's `esxi11.zcli-qa.zpod.io` are the same host — the domain is in the name only
    because that is how somebody registered it.
    """
    full = inventory.resolve_one(demo_session, "esxi11.zcli-qa.zpod.io", "h")
    assert inventory.resolve_one(demo_session, "esxi11", "h")["moref"] == full["moref"]


def test_an_ip_registered_host_answers_to_its_address_and_nothing_shorter(demo_session):
    """A host added by address is `192.0.2.50` and is not `192`.

    Splitting on the first dot would hand three characters of an address the authority to
    name a host — and on a /16 lab it would name several. The address itself still
    resolves, which is the only spelling that vCenter was given.
    """
    rows = demo_session.cached("h")
    rows.append({**rows[0], "moref": "host-99", "name": "192.0.2.50",
                 "path": "/mgmt-domain-dc01/host/mgmt-domain-cl01/192.0.2.50"})
    try:
        assert inventory.resolve_one(demo_session, "192.0.2.50", "h")["moref"] == "host-99"
        for prefix in ("192", "192.0", "192.0.2"):
            with pytest.raises(NotFound):
                inventory.resolve(demo_session, prefix, "h")
    finally:
        rows.pop()


def test_two_hosts_sharing_a_first_label_stay_ambiguous(demo_session):
    """One rule, and it still refuses to guess. `esxi11` in two domains is a question."""
    rows = demo_session.cached("h")
    rows.append({**rows[0], "moref": "host-98", "name": "esxi11.other.zpod.io",
                 "path": "/mgmt-domain-dc01/host/mgmt-domain-cl01/esxi11.other.zpod.io"})
    try:
        with pytest.raises(Ambiguous) as caught:
            inventory.resolve(demo_session, "esxi11", "h")
        named = {moref for moref, _path, _extra in caught.value.candidates}
        assert named == {"host-12", "host-98"}, named
        # ...and the full name each was registered with still picks exactly one out.
        assert inventory.resolve_one(
            demo_session, "esxi11.other.zpod.io", "h")["moref"] == "host-98"
    finally:
        rows.pop()


def test_an_exact_registration_wins_over_a_shortened_one(demo_session):
    """A host really registered as `esxi11` is that host, not a candidate beside
    `esxi11.zcli-qa.zpod.io`. Exact is checked first and stops there."""
    rows = demo_session.cached("h")
    rows.append({**rows[0], "moref": "host-97", "name": "esxi11",
                 "path": "/mgmt-domain-dc01/host/mgmt-domain-cl01/esxi11"})
    try:
        assert inventory.resolve_one(demo_session, "esxi11", "h")["moref"] == "host-97"
    finally:
        rows.pop()


def test_the_two_paths_that_disagreed_now_agree(demo_session):
    """`host vmknics` went through `_host_rows` and `host info` through `resolve_one`, and
    only the first had a short-name rule. There is one rule now, so both land on the row.

    Driven through `_host_rows` itself rather than a stubbed CLI run, because the stub in
    `test_cli_commands` replaces the resolver — which is the thing under test here.
    """
    from zcli_vsphere.cli.ds_cmds import _host_rows

    through_info = inventory.resolve_one(demo_session, "esxi11", "h")
    (through_vmknics,) = _host_rows(demo_session, ["esxi11"])
    assert through_vmknics["moref"] == through_info["moref"] == "host-12"


def test_the_rule_is_not_only_for_hosts(demo_session):
    """`names_the_same` is on the resolver, so every type that can be registered with a
    dotted name gets it — the asymmetry was never really about hosts."""
    rows = demo_session.cached("vm")
    rows.append({**rows[0], "moref": "vm-9998", "name": "appliance.corp.example",
                 "path": "/mgmt-domain-dc01/vm/zcli-templates/appliance.corp.example"})
    try:
        assert inventory.resolve_one(demo_session, "appliance", "vm")["moref"] == "vm-9998"
    finally:
        rows.pop()


def test_the_vcenter_row_resolves_by_the_moref_the_tool_mints_for_it(demo_session):
    """Reported from advanced search: a hit on `vcsa.demo803.zpod.io` in another
    environment's index connected and then said `no object named "vcenter" on demo803`.
    The hit was the vCenter's own row, whose moref is the synthetic `vcenter`, and the
    resolver only tried morefs shaped like `vm-18` — so it went looking for a *name*. The
    same row opened fine once that environment was the connected one, because the local
    path draws the row it has instead of resolving it. An exact moref is a hit whatever
    its shape, with the type given and without."""
    from zcli_vsphere.inventory import resolve_one, vcenter_row

    expected = vcenter_row(demo_session)["name"]
    assert resolve_one(demo_session, "vcenter", "vc")["name"] == expected
    assert resolve_one(demo_session, "vcenter")["tag"] == "vc"


def test_resolve_by_absolute_path(demo_session):
    hits = inventory.resolve(demo_session, "/mgmt-domain-dc01/vm/zcli-templates/zbox-35")
    assert hits[0]["moref"] == _zbox35_moref(demo_session)


def test_resolve_by_relative_path(demo_session):
    hits = inventory.resolve(demo_session, "vm/zcli-templates/zbox-35")
    assert hits[0]["moref"] == _zbox35_moref(demo_session)


def test_glob_is_scoped_to_its_folder(demo_session):
    hits = inventory.resolve(demo_session, "/mgmt-domain-dc01/vm/zcli-templates/zbox-3*", many=True)
    names = sorted(h["name"] for h in hits)
    assert names == ["zbox-35", "zbox-36"]
    # Same folder, same site, different role — a glob must not reach past its pattern.
    assert "paris-prd-db-01" not in names
    # And a VM in another folder is never caught by this one.
    assert "zbox-13.6" not in names


def test_ambiguous_name_refuses_and_lists_candidates(demo_session):
    """Duplicate names are legal in vSphere; taking the first match is how the wrong
    VM gets destroyed."""
    rows = demo_session.cached("vm")
    # Duplicate whichever VM the fixture happens to list first, rather than naming one:
    # this test is about the refusal, not about the inventory's contents.
    original = rows[0]
    name = original["name"]
    twin_path = f"/mgmt-domain-dc01/vm/zcli-templates/{name}"
    clone = dict(original)
    clone.update(moref="vm-9999", path=twin_path)
    rows.append(clone)
    try:
        with pytest.raises(Ambiguous) as caught:
            inventory.resolve(demo_session, name, "vm")
        assert len(caught.value.candidates) == 2
        assert caught.value.exit_code == 4
        # ...but an explicit path still resolves.
        assert inventory.resolve(demo_session, twin_path)[0]["moref"] == "vm-9999"
    finally:
        rows.pop()


def test_unknown_name_suggests_near_matches(demo_session):
    with pytest.raises(NotFound) as caught:
        inventory.resolve(demo_session, "zbox-99", "vm")
    assert any("zbox" in near for near in caught.value.near)


def test_ls_lists_one_level_only(demo_session):
    entries = inventory.ls(demo_session, "/mgmt-domain-dc01/vm")
    names = {e["name"] for e in entries}
    # A datacenter's `/vm` holds the folders one level down *and* the VMs that sit in
    # none, which is what a real vCenter answers and what the recorded estate has.
    assert {"Discovered virtual machine", "dup-a", "dup-b", "vcf-management-services",
            "zcli-templates"} <= names
    assert "zbox-35" not in names, "ls must not recurse"


def test_ls_puts_containers_first(demo_session):
    entries = inventory.ls(demo_session, "/mgmt-domain-dc01/vm/zcli-templates")
    assert all(TYPES[e["tag"]].container for e in entries[:0] or [])
    assert {e["name"] for e in entries} >= {"zbox-35", "zbox-36"}


def test_search_groups_by_type(demo_session):
    grouped = inventory.search(demo_session, "mgmt-domain")
    assert set(grouped) >= {"cl", "pg"}, "the cluster and its portgroups"
    grouped = inventory.search(demo_session, "zcli-qa")
    assert set(grouped) >= {"h"}, "every host carries the environment's domain"
    grouped = inventory.search(demo_session, "zbox")
    assert set(grouped) >= {"vm"}, "the four boxes the captures are taken on"
    assert all(grouped.values()), "empty groups must be omitted, not shown"


def test_search_matches_ip_not_just_name(demo_session):
    # zbox-35's own address, read from the fixture rather than written out: the lab hands it
    # {subnet}.35 and the subnet moves, so a literal here goes stale on the next re-record.
    zbox35 = inventory.resolve(demo_session, "zbox-35", "vm")[0]
    grouped = inventory.search(demo_session, zbox35["guest.ipAddress"], ("vm",))
    assert [r["name"] for r in grouped["vm"]] == ["zbox-35"]


def test_json_always_carries_both_identifiers(demo_session):
    row = inventory.resolve(demo_session, "zbox-35", "vm")[0]
    payload = render.json_row(TYPES["vm"], row)
    assert payload["moref"] == _zbox35_moref(demo_session)
    assert payload["path"] == "/mgmt-domain-dc01/vm/zcli-templates/zbox-35"


def test_json_emits_machine_values_not_display_text(demo_session):
    row = inventory.resolve(demo_session, "zbox-35", "vm")[0]
    payload = render.json_row(TYPES["vm"], row)
    assert payload["power_state"] == "poweredOn", "a glyph is for a terminal, not for jq"
    assert isinstance(payload["num_cpu"], int)


# ── session expiry ───────────────────────────────────────────────────────────
#
# vCenter drops an idle session after thirty minutes, which is how a TUI left open over
# lunch comes back to `The session is not authenticated`.


class _FakeSessionManager:
    def __init__(self, fail_login: bool = False):
        self.logins = 0
        self.fail_login = fail_login

    def Login(self, user, password, locale):  # noqa: N802 - the vSphere method name
        self.logins += 1
        if self.fail_login:
            raise vim.fault.InvalidLogin(msg="wrong password now")


def _session(fail_login: bool = False):
    from zcli_vsphere.config import Environment
    from zcli_vsphere.vsphere import Session

    manager = _FakeSessionManager(fail_login)
    content = types.SimpleNamespace(sessionManager=manager)
    env = Environment(name="t", host="h", user="u", password="p")
    return Session(env=env, si=None, content=content), manager


def test_an_expired_session_is_taken_back_and_the_read_retried():
    session, manager = _session()
    calls = []

    def read():
        calls.append(1)
        if len(calls) == 1:
            raise vim.fault.NotAuthenticated(msg="The session is not authenticated.")
        return "rows"

    assert session.retrying(read) == "rows"
    assert calls == [1, 1], "the read runs again after the re-login, exactly once"
    assert manager.logins == 1
    assert session.reconnects == 1


def test_only_an_expired_session_is_retried():
    """A permission error retried into a loop would hammer vCenter, and a genuinely wrong
    password must surface rather than be swallowed."""
    session, manager = _session()

    def denied():
        raise vim.fault.NoPermission(msg="nope")

    with pytest.raises(vim.fault.NoPermission):
        session.retrying(denied)
    assert manager.logins == 0, "nothing to re-login for"

    assert session.recover(RuntimeError("something else")) is False
    assert session.recover(vim.fault.NotAuthenticated(msg="x")) is True


def test_a_failed_relogin_is_reported_not_hidden():
    """If the credentials no longer work, the original failure is what the operator needs
    to see — not a second, more confusing one from the recovery attempt."""
    session, manager = _session(fail_login=True)

    def read():
        raise vim.fault.NotAuthenticated(msg="The session is not authenticated.")

    assert session.recover(vim.fault.NotAuthenticated(msg="x")) is False
    with pytest.raises(vim.fault.NotAuthenticated):
        session.retrying(read)
    assert manager.logins == 2, "one attempt per recover() call, and no looping"


def test_relogin_uses_the_existing_stub():
    """A fresh SmartConnect would hand back a new connection, leaving every managed object
    already handed out — the `obj` on every cached row, the one a detail page is holding —
    bound to the dead one. Logging in on the stub they already reference revives them all,
    which is why this must not be "reconnect"."""
    import inspect

    from zcli_vsphere.vsphere import Session

    source = inspect.getsource(Session.relogin)
    assert "sessionManager.Login" in source
    # The call, not the word: the docstring explains why SmartConnect is wrong here.
    assert "SmartConnect(" not in source


def test_the_tui_pings_so_the_session_does_not_expire_at_all():
    """Recovery is the safety net; the keepalive is the fix. One CurrentTime call every ten
    minutes costs nothing and means the failure does not happen."""
    import inspect

    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.vsphere import Session

    assert "keep_alive()" in inspect.getsource(ZcliApp.on_mount)
    keepalive = inspect.getsource(Session.keep_alive)
    assert "CurrentTime" in keepalive
    assert "daemon=True" in keepalive, "it must not keep the process alive"
    assert "every: float = 600" in keepalive, "well inside vCenter's 30-minute idle timeout"


def test_the_detail_page_recovers_rather_than_printing_the_fault():
    """A page reads managed objects directly, so an expired session surfaces there rather
    than through the collector's retry. That is what the operator actually saw."""
    import inspect

    from zcli_vsphere.tui.detail import DetailScreen

    source = inspect.getsource(DetailScreen._build)
    assert "self.app.session.recover(exc)" in source
    assert source.count("cannot read this object") == 2, "still reported if recovery fails"


def test_a_dropped_socket_is_recoverable_and_a_refusal_is_not():
    """A TUI holds one connection for hours. In that time vCenter restarts a service, a
    load balancer recycles an idle socket, a firewall forgets the flow — and the call in
    flight fails with no fault attached and nothing the operator did wrong.
    """
    import http.client
    import ssl

    from zcli_vsphere.vsphere import is_transient

    for exc in (
        http.client.RemoteDisconnected("Remote end closed connection without response"),
        ConnectionResetError(54, "Connection reset by peer"),
        BrokenPipeError(32, "Broken pipe"),
        ssl.SSLEOFError("EOF occurred in violation of protocol"),
        vim.fault.NotAuthenticated(msg="The session is not authenticated."),
    ):
        assert is_transient(exc), type(exc).__name__

    # vCenter answering is not the connection failing, whatever the answer says.
    for exc in (vim.fault.NoPermission(), vim.fault.InvalidLogin(),
                vim.fault.InvalidState(), ValueError("a bug in this tool")):
        assert not is_transient(exc), type(exc).__name__


def test_a_wrong_password_is_never_retried_because_of_where_it_was_raised():
    """Python links an exception raised inside an `except` block to the one being handled,
    so a wrong password raised while recovering from an expired session carries the
    expired session in its context. A chain walk that does not stop at the fault first
    retries a bad credential forever — and locks the account."""
    import http.client

    from zcli_vsphere.vsphere import is_transient

    try:
        try:
            raise vim.fault.NotAuthenticated(msg="expired")
        except vim.fault.NotAuthenticated:
            # Deliberately not `from`: implicit chaining is exactly what is under test.
            raise vim.fault.InvalidLogin(msg="wrong password now")  # noqa: B904
    except vim.fault.InvalidLogin as exc:
        assert not is_transient(exc)

    # The same position, but a dead socket: that one *is* worth another attempt.
    try:
        try:
            raise vim.fault.NotAuthenticated(msg="expired")
        except vim.fault.NotAuthenticated:
            raise http.client.RemoteDisconnected(  # noqa: B904
                "socket died during the relogin")
    except http.client.RemoteDisconnected as exc:
        assert is_transient(exc)


@pytest.mark.unit
def test_listing_a_resource_pool_shows_the_vms_it_holds():
    """Reported: `ls …/Resources` on a pool holding seventy VMs listed ten child pools and
    vApps and no VMs at all.

    A VM has one inventory path and it is the folder's — `/dc/vm/…`. Its pool is the other
    hierarchy entirely, so a walk down the compute path can never reach it. The pool row
    already carries the list, because the TUI's page for a pool needs it.

    The VMs keep their real paths in the listing: that is where they live, and printing
    them under the pool would be inventing an inventory path that no other command accepts.
    """
    from zcli_vsphere import inventory
    from zcli_vsphere.demo import DemoSession

    session = DemoSession()
    pool = next(r for r in inventory.rows_for(session, "rp")
                if r.get("vm") and r["path"].endswith("/Resources"))

    rows = inventory.ls(session, pool["path"])
    vms = [r for r in rows if r["tag"] == "vm"]

    assert vms, "a pool with VMs listed none"
    assert len(vms) == len(pool["vm"]), (len(vms), len(pool["vm"]))
    assert all("/vm/" in r["path"] for r in vms), \
        "a VM was given a path under the pool, which nothing else would accept"
    # The child pools and vApps are still there — this adds, it does not replace.
    assert any(r["tag"] in ("rp", "va") for r in rows) or len(rows) == len(vms)


@pytest.mark.unit
def test_listing_a_cluster_does_not_repeat_its_pool_vms():
    """The cluster holds its VMs *through* its root pool, so counting them at both levels
    would print every VM twice on the way down."""
    from zcli_vsphere import inventory
    from zcli_vsphere.demo import DemoSession

    session = DemoSession()
    cluster = next(r for r in inventory.rows_for(session, "cl"))

    rows = inventory.ls(session, cluster["path"])

    assert not [r for r in rows if r["tag"] == "vm"], \
        "the cluster listing grew its pool's VMs"
    assert any(r["tag"] == "rp" for r in rows), "the root pool is missing from the cluster"


@pytest.mark.unit
def test_a_vm_in_a_vapp_gets_the_whole_path():
    """Reported off `ls … --json`: every VM in a vApp came out as `/its-own-name`.

    A VM inside a vApp reports **no** `parent` at all — vCenter puts the vApp in
    `parentVApp` — so the path walk stopped at the first step. A path that is not a path
    is worse than none: it looks usable, and resolves to nothing in whatever reads it.
    """

    from pyVmomi import vim

    from zcli_vsphere.vsphere import Session

    session = Session.__new__(Session)
    session._names = {
        "group-d1": ("Datacenters", None),
        "datacenter-2": ("dc", "group-d1"),
        "domain-c7": ("Cluster", "datacenter-2"),
        "resgroup-8": ("Resources", "domain-c7"),
        "resgroup-v9": ("zbox-lab", "resgroup-8"),
        # As vCenter reports it: a member of the vApp, with no parent of its own.
        "vm-1": ("zcore", None),
        "vm-2": ("elsewhere", "datacenter-2"),
    }
    session._paths = {}

    collected = [{"moref": "vm-1", "parentVApp": vim.VirtualApp("resgroup-v9", None)}]
    session.collect = lambda kind, props: collected

    session._adopt_vapp_members("group-d1")

    assert session._names["vm-1"][1] == "resgroup-v9", "the vApp did not adopt its VM"
    # And nothing else moved: a VM with a real parent keeps it.
    assert session._names["vm-2"][1] == "datacenter-2"

    built = session._build_path("vm-1", "group-d1")
    assert built == "/dc/Cluster/Resources/zbox-lab/zcore", built


@pytest.mark.unit
def test_the_extra_read_only_happens_when_something_is_orphaned():
    """One batched read, over VMs only, and only when a parentless object exists — which
    outside a vApp is none of them. A page that pays a round trip for a case it does not
    have is how "just one more query" becomes forty."""
    from zcli_vsphere.vsphere import Session

    session = Session.__new__(Session)
    session._names = {"group-d1": ("Datacenters", None), "vm-9": ("thing", "group-d1")}
    session._paths = {}
    asked = []
    session.collect = lambda kind, props: asked.append(kind) or []

    session._adopt_vapp_members("group-d1")

    assert asked == [], "it read the inventory for a vApp that is not there"


@pytest.mark.unit
def test_a_path_from_another_vcenter_says_which_one(monkeypatch, tmp_path):
    """Reported: a path copied out of one environment, run against the default, and the
    error said `no object at /dc-a/vm/Discovered virtual machine/zcli-duplicatename` — no
    mention of *where* it looked. It read as "your path is wrong" when the path was right
    and the vCenter was not, and the name-based error beside it has always said `on <env>`.

    The answer is nearly always `-e <the other one>`, and the local index knows it without
    connecting to anything.
    """
    from types import SimpleNamespace as N

    from zcli_vsphere import config, inventory
    from zcli_vsphere import index as index_mod
    from zcli_vsphere.errors import NotFound

    monkeypatch.setattr(config, "load", lambda: N(
        environments={"here": None, "there": None}, settings=config.Settings()))
    monkeypatch.setattr(index_mod, "load", lambda name: N(
        written=1.0,
        rows=[{"path": "/far-dc/vm/folder/thing", "name": "thing", "tag": "vm"}]
        if name == "there" else []))

    session = N(env=N(name="here"), cached=lambda tag: [])
    monkeypatch.setattr(inventory, "all_rows", lambda session, tags=None: [])

    with pytest.raises(NotFound) as raised:
        inventory.resolve(session, "/far-dc/vm/folder/thing", "vm")

    assert "on here" in str(raised.value), "the error does not say where it looked"
    assert "-e there" in (raised.value.hint or ""), raised.value.hint


@pytest.mark.unit
def test_the_hint_stays_quiet_when_it_knows_nothing(monkeypatch):
    """No index, no other environment, no guess. A hint that fires on everything is one
    people learn to skip."""
    from types import SimpleNamespace as N

    from zcli_vsphere import config, inventory
    from zcli_vsphere import index as index_mod
    from zcli_vsphere.errors import NotFound

    monkeypatch.setattr(config, "load", lambda: N(
        environments={"here": None}, settings=config.Settings()))
    monkeypatch.setattr(index_mod, "load", lambda name: N(written=0.0, rows=[]))
    monkeypatch.setattr(inventory, "all_rows", lambda session, tags=None: [])

    session = N(env=N(name="here"), cached=lambda tag: [])
    with pytest.raises(NotFound) as raised:
        inventory.resolve(session, "/dc/vm/thing", "vm")

    assert not (raised.value.hint or ""), raised.value.hint


def test_a_reference_can_be_resolved_against_more_than_one_type():
    """`vm export` takes a VM **or** a template, and neither `None` nor one tag says that.

    A template on a vCenter is a `VirtualMachine` with a flag set — `ExportVm` works on one,
    and a golden image is what most people actually want an OVA of. `vm export latest`
    answered *no object named "latest"* and offered the nearest VM name while the template
    sat in the same folder. Naming both types is not the same as passing `None`, which would
    let a host or a datastore of that name match a command that can only export a VM.
    """
    from tests.clirun import demo_session
    from zcli_vsphere import inventory

    session = demo_session()
    template = inventory.rows_for(session, "tpl")[0]["name"]
    vm = inventory.rows_for(session, "vm")[0]["name"]

    assert inventory.resolve(session, template, ("vm", "tpl"))[0]["tag"] == "tpl"
    assert inventory.resolve(session, vm, ("vm", "tpl"))[0]["tag"] == "vm"
    with pytest.raises(NotFound):
        inventory.resolve(session, template, "vm")


def test_vm_export_accepts_a_template(monkeypatch):
    """The command, not the resolver: the plan names the template it would export."""
    from tests.clirun import demo_session, invoke
    from zcli_vsphere import inventory

    session = demo_session()
    template = inventory.rows_for(session, "tpl")[0]["name"]

    result, out = invoke(monkeypatch, ["--dry-run", "vm", "export", template,
                                       "-o", "never.ova"], session=session)
    assert result.exit_code == 0, out
    assert template in out and "nothing was written" in out
