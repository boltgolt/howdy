# Open the config file in an editor

# Import required modules
import os
import stat
import subprocess
import shutil
import paths_factory

from i18n import _


def _trusted_editor(candidate):
    """Return the absolute path of candidate if it resolves to a root-owned regular file that is executable and not writable by group or others, else None."""
    path = shutil.which(candidate)
    if path is None:
        return None
    try:
        info = os.stat(path)
    except OSError:
        return None
    if not stat.S_ISREG(info.st_mode):
        return None
    if info.st_uid != 0 or info.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        return None
    return path


# Determine the editor to use
editor = None
preferred_editor = os.environ.get("EDITOR")

# Use the user preferred editor if it resolves to a trusted executable
if preferred_editor:
    editor = _trusted_editor(preferred_editor)
    if not editor:
        if shutil.which(preferred_editor):
            print(
                _("Ignoring EDITOR {editor}: it is not a root-owned executable, or it is writable by group or others.").format(
                    editor=preferred_editor
                )
            )
        else:
            print(
                _("Ignoring EDITOR {editor}: could not find it.").format(
                    editor=preferred_editor
                )
            )

if not editor:
    for candidate in ("nano", "vi"):
        editor = _trusted_editor(candidate)
        if editor:
            break

if editor:
    editor_name = os.path.basename(editor)

    # Let the user know what we're doing
    print(_("Opening config.ini in {editor}").format(editor=editor_name))

    # Open the editor as a subprocess and fork it
    try:
        subprocess.call([editor, paths_factory.config_file_path()])
    except Exception as e:
        print(_("Failed to open editor: {error}").format(error=e))
else:
    print(_("Error: Could not find a suitable text editor."))
    print(_("Please install 'nano' or 'vi', or set the EDITOR environment variable."))
    print(_("If you are running this command with sudo, try 'sudo -E howdy config' to preserve your EDITOR variable."))
