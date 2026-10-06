"""Every pane in the app, built for a test — derived from the package, not from a list.

Three guards used to keep their own hand-written list of panes: the skeleton check, the
attribute-shadowing check and the snapshot suite. Each time a pane was added, whoever
added it had to remember three files, and the one that was forgotten went quietly
untested — which is how `self.query = ""` reached `nics.py` a third time and how the NIC
pane shipped without a snapshot.

So the classes are found by walking `zcli_vsphere.tui`, and the *only* hand-written thing
is how to construct each one, because a pane's constructor is a decision nothing can
infer. A class with no entry here fails :func:`missing_factories` rather than being
skipped: the absence of a decision has to be the loud case, or this is just another list
somebody can forget.
"""

from __future__ import annotations

import importlib
import pkgutil
from types import SimpleNamespace as N

from textual.screen import ModalScreen, Screen


def pane_classes(*, modal_only: bool = True) -> dict[str, type]:
    """`{"nics.NicScreen": NicScreen}` for every screen this package defines."""
    import zcli_vsphere.tui as package

    found: dict[str, type] = {}
    for info in pkgutil.iter_modules(package.__path__):
        module = importlib.import_module(f"zcli_vsphere.tui.{info.name}")
        for name in dir(module):
            obj = getattr(module, name)
            if not isinstance(obj, type) or not issubclass(obj, Screen):
                continue
            if not obj.__module__.startswith("zcli_vsphere"):
                continue
            if modal_only and not issubclass(obj, ModalScreen):
                continue
            found[f"{obj.__module__.split('.')[-1]}.{obj.__name__}"] = obj
    return found


def _vm_row(app):
    from zcli_vsphere.inventory import rows_for

    return rows_for(app.session, "vm")[0]


def _host_row(app):
    from zcli_vsphere.inventory import rows_for

    return rows_for(app.session, "h")[0]


# How to build each pane. Keyed by `module.ClassName`, valued by a callable taking the
# running app. `None` means "not a pane an operator opens" — the two form pickers that
# only exist inside another pane, which have their own coverage through it.
FACTORIES = {
    "app.FilterScreen": lambda app: _filter_screen(app),
    "app.PaletteScreen": lambda app: _palette(app),
    "deploy.ComputePicker": None,
    "deploy.PlacementForm": None,
    "deploy.DeployForm": lambda app: _deploy(app),
    "detail.ActionScreen": lambda app: _actions(app),
    "detail.ChildPicker": lambda app: _child_picker(app),
    "detail.ConfirmActionScreen": lambda app: _confirm(app),
    "detail.ConsoleScreen": lambda app: _console(app),
    "detail.CopyScreen": lambda app: _copy(app),
    "detail.EventScreen": lambda app: _events(app),
    "detail.PromptScreen": lambda app: _prompt(app),
    "envs.ConfirmScreen": lambda app: _env_confirm(app),
    "envs.EnvFormScreen": lambda app: _env_form(app),
    "guest.GuestFilesScreen": lambda app: _guest_files(app),
    "guest.GuestLoginScreen": lambda app: _guest_login(app),
    "guest.GuestProcessDetail": lambda app: _guest_process_detail(app),
    "guest.GuestProcessScreen": lambda app: _guest_processes(app),
    "guest.GuestRunScreen": lambda app: _guest_run(app),
    "help.HelpScreen": lambda app: _help(app),
    "inspector.InspectorScreen": lambda app: _inspector(app),
    "logs.LogScreen": lambda app: _logs(app),
    "mount.AddDatastoreWizard": lambda app: _add_datastore(app),
    "mount.MountScreen": lambda app: _mount(app),
    "mount.RemoveScreen": lambda app: _remove_datastore(app),
    # A `Static` that draws the per-host result lines, not a pane an operator opens.
    "mount.Results": None,
    "nics.NicScreen": lambda app: _nics(app),
    "releases.ReleaseScreen": lambda app: _releases(app),
    "search.OptionPicker": None,
    "search.OptionsScreen": lambda app: _options(app),
    "settings.SettingsScreen": lambda app: _settings(app),
    "settings.ValueScreen": lambda app: _values(app),
    "templates.PropertyForm": None,
    "templates.TemplateForm": lambda app: _template_form(app),
    "svmotion.SvMotionScreen": lambda app: _svmotion(app),
    "vmotion.VMotionScreen": lambda app: _vmotion(app),
    "xvmotion.XvMotionWizard": lambda app: _xvmotion(app),
}


def missing_factories() -> list[str]:
    """Pane classes nothing here knows how to build. Any entry is a test failure."""
    return sorted(set(pane_classes()) - set(FACTORIES))


def openable(app) -> dict[str, Screen]:
    """Every pane an operator can open, built and ready to push."""
    out = {}
    for name, build in FACTORIES.items():
        if build is None or name not in pane_classes():
            continue
        out[name] = build(app)
    return out


# ── the constructors ─────────────────────────────────────────────────────────


def _filter_screen(app):
    from zcli_vsphere.tui.app import FilterScreen

    return FilterScreen("vm")


def _palette(app):
    from zcli_vsphere.tui.app import PaletteScreen

    return PaletteScreen()


def _deploy(app):
    from zcli_vsphere.tui.deploy import DeployForm

    return DeployForm(app.session, {**_vm_row(app), "tag": "tpl", "obj": None})


def _actions(app):
    from zcli_vsphere.tui import actions as action_table
    from zcli_vsphere.tui.detail import ActionScreen

    row = _vm_row(app)
    return ActionScreen(row, list(action_table.for_row(row)))


def _child_picker(app):
    from zcli_vsphere.tui.detail import ChildPicker

    return ChildPicker("x", [("vm", [_vm_row(app)])])


def _confirm(app):
    from zcli_vsphere.tui.detail import ConfirmActionScreen

    return ConfirmActionScreen("do the thing", "it cannot be undone")


def _console(app):
    from zcli_vsphere.tui.detail import ConsoleScreen

    # The two keys `ops.console_url` returns; the pane reads both by name.
    return ConsoleScreen("zbox-01", {
        "vmrc": "vmrc://clone:x@vcsa.example/?moid=vm-1",
        "ui": ("https://vcsa.example/ui/app/vm;nav=h/"
               "urn:vmomi:VirtualMachine:vm-1:2c8f1b07-19b9-4b4b-97bc-ca1c9dbe341c/summary"),
    })


def _copy(app):
    from zcli_vsphere.tui.detail import CopyScreen

    return CopyScreen("zbox-01", [("name", "zbox-01"), ("moref", "vm-1")])


def _events(app):
    from zcli_vsphere.inventory import vcenter_row
    from zcli_vsphere.tui.detail import EventScreen

    return EventScreen(app.session, vcenter_row(app.session))


def _prompt(app):
    from zcli_vsphere.tui.detail import PromptScreen

    return PromptScreen("how many?")


def _env_confirm(app):
    from zcli_vsphere.tui.envs import ConfirmScreen

    return ConfirmScreen("remove cloud?")


def _env_form(app):
    from zcli_vsphere.tui.envs import EnvFormScreen

    return EnvFormScreen()


def _help(app):
    from zcli_vsphere.tui.help import HelpScreen

    return HelpScreen()


def _inspector(app):
    from zcli_vsphere.tui.inspector import InspectorScreen

    return InspectorScreen(app.session, _vm_row(app))


def _logs(app):
    from zcli_vsphere.tui.logs import LogScreen

    return LogScreen()


def _nics(app):
    from zcli_vsphere.tui.nics import NicScreen

    return NicScreen(app.session, {**_vm_row(app), "obj": None})


def _vm_named(app, name: str) -> dict:
    """One VM by name — the website pairs each pane's picture with a CLI capture of the
    same object, and `zbox-35` is the one the captures use."""
    for row in app.session.cached("vm"):
        if row.get("name") == name:
            return row
    raise AssertionError(f"no VM named {name} in the fixture")


def _guest_auth():
    """The fixture's own guest login, so the panes draw the recorded estate's guest fake
    rather than opening the login modal over themselves."""
    from zcli_vsphere import guest
    from zcli_vsphere.demo import GUEST_PASSWORD, GUEST_USER

    return guest.Credentials(GUEST_USER, GUEST_PASSWORD)


def _guest_processes(app):
    from zcli_vsphere.tui.guest import GuestProcessScreen

    return GuestProcessScreen(app.session, _vm_named(app, "zbox-35"), auth=_guest_auth())


def _guest_process_detail(app):
    from datetime import datetime

    from zcli_vsphere import guest
    from zcli_vsphere.tui.guest import GuestProcessDetail

    # vmtoolsd, the daemon that answers every guest call: the same process the website's
    # command-line half shows as a payload, so the two pictures are one object.
    proc = guest.Process(pid=987, name="vmtoolsd", owner="root", cmd="/usr/bin/vmtoolsd",
                         started=datetime(2026, 7, 3, 11, 6, 39),
                         cpu_percent=1.4, mem_percent=0.9)
    return GuestProcessDetail(proc, "zbox-35")


def _guest_files(app):
    from zcli_vsphere import guest
    from zcli_vsphere.tui.guest import GuestFilesScreen

    return GuestFilesScreen(app.session, _vm_named(app, "zbox-35"), auth=_guest_auth(),
                            start=guest.GuestPath.parse("/var/log"))


def _guest_run(app):
    from zcli_vsphere import guest
    from zcli_vsphere.tui.guest import GuestRunScreen, Run

    # Two commands already answered, so the picture shows the shape: the echoed line with
    # its exit code at the end, in the health colours, and the output under it.
    uname = Run("uname -a", result=guest.RunResult(
        pid=4200, command="uname -a", shell="/bin/sh", exit_code=0,
        output="Linux zbox-35 6.1.0-18-amd64 #1 SMP PREEMPT_DYNAMIC Debian 6.1.76-1 "
               "(2024-02-01) x86_64 GNU/Linux\n", output_bytes=98, duration_s=0.4))
    sshd = Run("systemctl status ssh --no-pager", result=guest.RunResult(
        pid=4201, command="systemctl status ssh --no-pager", shell="/bin/sh", exit_code=3,
        output="○ ssh.service - OpenBSD Secure Shell server\n"
               "     Loaded: loaded (/lib/systemd/system/ssh.service; enabled)\n"
               "     Active: inactive (dead)\n", output_bytes=131, duration_s=0.5))
    return GuestRunScreen(app.session, _vm_named(app, "zbox-35"), auth=_guest_auth(),
                          history=[uname, sshd])


def _guest_login(app):
    from zcli_vsphere.tui.guest import GuestLoginScreen

    return GuestLoginScreen("zbox-35", user="root")


def _releases(app):
    from zcli_vsphere.tui.releases import ReleaseScreen

    return ReleaseScreen(_host_row(app))


def _options(app):
    """Opened from the search view, and it needs that view rather than a stand-in: it
    reads the fields and the sort off the screen it belongs to."""
    from zcli_vsphere.tui.search import OptionsScreen, SearchScreen

    return OptionsScreen(SearchScreen())


def _settings(app):
    from zcli_vsphere.tui.settings import SettingsScreen

    return SettingsScreen()


def _values(app):
    """The value list Enter opens on a setting: the four page sizes worth having."""
    from zcli_vsphere.tui.settings import ValueScreen

    return ValueScreen("Events pane: how many to read at a time",
                       [100, 200, 500, 1000], 200)


def _datastore_row(app):
    """A datastore row with the NAS details the pane reads off it."""
    from types import SimpleNamespace

    nas = SimpleNamespace(remoteHost="zcore.example", remotePath="/export/NFS-02",
                          type="NFS", accessMode="readWrite")
    return {"name": "NFS-02", "moref": "datastore-2", "tag": "ds",
            "path": "/dc/datastore/NFS-02", "summary.type": "NFS",
            "obj": SimpleNamespace(name="NFS-02", info=SimpleNamespace(nas=nas), host=[])}


def _mount(app):
    from zcli_vsphere.tui.mount import MountScreen

    return MountScreen(app.session, _datastore_row(app))


def _remove_datastore(app):
    from zcli_vsphere.tui.mount import RemoveScreen

    return RemoveScreen(app.session, _datastore_row(app))


def _add_datastore(app):
    from zcli_vsphere.tui.mount import AddDatastoreWizard

    return AddDatastoreWizard(app.session, _datastore_row(app))


def _template_form(app):
    from zcli_vsphere.tui.templates import TemplateForm

    return TemplateForm()


def _svmotion(app):
    from zcli_vsphere.tui.svmotion import SvMotionScreen

    return SvMotionScreen(app.session, {**_vm_row(app), "obj": None})


def _vmotion(app):
    from zcli_vsphere.tui.vmotion import VMotionScreen

    return VMotionScreen(app.session, _vm_row(app))


def _xvmotion(app):
    from zcli_vsphere.tui.xvmotion import XvMotionWizard

    return XvMotionWizard(app.session, {**_vm_row(app), "obj": None})


__all__ = ["FACTORIES", "N", "missing_factories", "openable", "pane_classes"]
