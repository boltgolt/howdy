"""Optional per-session settings for the Cinnamon presence companion."""
import json
import os
import pwd
import subprocess
import threading
from pathlib import Path

from gi.repository import GLib, Gtk
from i18n import _


def session_command(uid, action, values=None):
    user = pwd.getpwuid(uid)
    runtime = f"/run/user/{uid}"
    env = dict(HOME=user.pw_dir, PATH="/usr/bin:/bin", XDG_RUNTIME_DIR=runtime,
               DBUS_SESSION_BUS_ADDRESS=f"unix:path={runtime}/bus")
    # Drop privileges before looking up or executing any user-owned code.
    command = ["/usr/bin/python3", "-I", user.pw_dir + "/.local/bin/mint-presence", action]
    result = subprocess.run(command, user=uid, group=user.pw_gid, extra_groups=[],
                            cwd="/", env=env, input=json.dumps(values), text=True,
                            capture_output=True, timeout=20, check=True)
    return json.loads(result.stdout)


def attach(book):
    raw = os.getenv("PKEXEC_UID") or os.getenv("SUDO_UID")
    if not raw or not raw.isdecimal() or not int(raw):
        return
    uid = int(raw)
    if not Path(f"/run/user/{uid}/mint-presence-ready").exists():
        return
    page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=14)
    book.append_page(page, Gtk.Label(label=_("Presence and lock")))
    grid = Gtk.Grid(column_spacing=18, row_spacing=6)
    page.pack_start(grid, False, False, 0)
    fields = {}
    rows = [
        ("lock", _("Lock when away"), None),
        ("absence", _("Face absent (s)"), (5, 3600)),
        ("idle", _("Idle before monitoring (s)"), (1, 600)),
        ("interval", _("Polling interval (s)"), (1, 10)),
        ("off", _("Turn off display after locking"), None),
        ("wake", _("Wake on return"), None),
        ("auth", _("Start Howdy on wake"), None),
        ("inhibit", _("Inhibit idle while a face is visible"), None)]
    for index, (key, label, limits) in enumerate(rows):
        field = Gtk.SpinButton.new_with_range(*limits, 1) if limits else Gtk.Switch()
        field.set_halign(Gtk.Align.END)
        grid.attach(Gtk.Label(label=label, xalign=0, hexpand=True), 0, index, 1, 1)
        grid.attach(field, 1, index, 1, 1)
        fields[key] = field
    page.add(Gtk.Label(label=_("Any face can delay locking. Howdy verifies identity."),
                       wrap=True, xalign=0, max_width_chars=52))
    status = Gtk.Label(xalign=0, wrap=True, max_width_chars=50)
    page.add(status)
    bar = Gtk.Box(spacing=5)
    page.add(bar)

    def sensitive(*args):
        fields["auth"].set_sensitive(fields["wake"].get_active())
        fields["off"].set_sensitive(fields["lock"].get_active())

    def fill(values):
        for key, field in fields.items():
            if isinstance(field, Gtk.Switch):
                field.set_active(values[key])
            else:
                field.set_value(values[key])
        sensitive()

    fields["wake"].connect("notify::active", sensitive)
    fields["lock"].connect("notify::active", sensitive)

    def finish(action, data):
        page.set_sensitive(True)
        if data is None:
            status.set_text(_("Service error. Check mint-presence and retry."))
            return False
        if action == "--probe":
            status.set_text({True: _("Face detected"), False: _("No face detected"),
                             None: _("Camera unavailable")}[data["seen"]])
        else:
            fill(data["values"])
            status.set_text(_("Service active") if data["active"] else _("Service inactive"))
            if action == "--defaults":
                status.set_text(_("Click Apply to save defaults."))
        return False

    def request(button, action):
        values = {k: f.get_active() if isinstance(f, Gtk.Switch) else f.get_value_as_int()
                  for k, f in fields.items()}
        page.set_sensitive(False)
        status.set_text(_("Please wait…"))

        def worker():
            try:
                data = session_command(uid, action, values)
            except (OSError, ValueError, subprocess.SubprocessError):
                data = None
            GLib.idle_add(finish, action, data)
        threading.Thread(target=worker, daemon=True).start()

    for label, action in [(_("Apply"), "--apply"), (_("Restore defaults"), "--defaults"),
                          (_("Test presence"), "--probe")]:
        button = Gtk.Button(label=label)
        button.connect("clicked", request, action)
        bar.add(button)
    request(None, "--read")
