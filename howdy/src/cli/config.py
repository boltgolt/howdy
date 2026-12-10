# Open the config file in an editor

# Import required modules
import os
import subprocess
import shutil
import paths_factory

from i18n import _

# Only these editors may be run to edit the config file. $EDITOR comes
# from the environment, which can survive privilege escalation
# (e.g. sudo -E), so running it verbatim would let any executable run
# as root. Accept it only when it names an allowlisted editor, resolved
# to an absolute path; any directory in the value is ignored so a path
# to a lookalike binary cannot smuggle itself in as "nano" or "vi".
ALLOWED_EDITORS = ("nano", "vi")

# Determine the editor to use
editor = None
preferred_editor = os.environ.get("EDITOR")

# Use the user preferred editor if it is an allowlisted one
if preferred_editor:
    preferred_name = os.path.basename(preferred_editor)
    if preferred_name in ALLOWED_EDITORS:
        editor = shutil.which(preferred_name)
    else:
        print(
            _("Ignoring EDITOR {editor}: only {allowed} may be used to edit the config file.").format(
                editor=preferred_editor, allowed=" or ".join(ALLOWED_EDITORS)
            )
        )

if not editor:
    nano_path = shutil.which("nano")
    vi_path = shutil.which("vi")

    if nano_path:
        editor = nano_path
    elif vi_path:
        editor = vi_path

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
    print(_("Please install 'nano' or 'vi', or set the EDITOR environment variable to one of them."))
    print(_("If you are running this command with sudo, try 'sudo -E howdy config' to preserve your EDITOR variable."))
