# Run the howdy CLI (and the dlib-data installer) as the invoking user,
# escalating through polkit only when the operation needs privilege the
# user lacks. The GUI itself always runs unprivileged.
#
# A refused escalation never raises out of these helpers: run_howdy
# returns a failed result for the caller's own error dialog,
# popen_howdy shows an error dialog (its callers never check the
# status), and popen_escalated carries the reason in the streamed
# output for the caller's error handling. Every path fails closed.
import io
import os
import shutil
import stat
import subprocess
import sys


def _check_dir_chain(directory):
	"""Refuse unless every directory from `directory` up to / is
	root-owned and not group- or other-writable."""
	while True:
		try:
			info = os.stat(directory)
		except OSError as exc:
			raise RuntimeError(
				f"refusing to escalate, cannot stat directory: {directory}") from exc
		if info.st_uid != 0 or info.st_mode & 0o022:
			raise RuntimeError(
				f"refusing to escalate, directory not owned by root or writable by non-root: {directory}")
		if directory == "/":
			return
		directory = os.path.dirname(directory)


def _check_program(program):
	"""Canonicalize and vet a program before it may run as root.

	Returns the canonical path. Raises RuntimeError otherwise.

	The program name comes from the unprivileged GUI, so a binary
	planted earlier in PATH must never be the thing that runs as root.
	Canonicalize first: shutil.which returns the path as found in
	PATH, and os.stat follows symlinks, so a symlink in a
	user-writable directory pointing at a root-owned binary would
	pass a plain stat — and pkexec resolves and executes the program
	after the authorization dialog, leaving the whole prompt for an
	attacker to flip the symlink. Handing pkexec the canonical path
	closes the flip. Requiring the file itself and every directory
	component from / down to be root-owned and not group- or
	other-writable closes the file-replace race: after these checks a
	non-root user cannot change what pkexec executes, so the remaining
	check-to-exec window is only usable by root, which is already
	privileged.
	"""
	canonical = os.path.realpath(program)
	try:
		info = os.stat(canonical)
	except OSError as exc:
		raise RuntimeError(
			f"refusing to escalate, program not found: {program}") from exc
	if not stat.S_ISREG(info.st_mode):
		raise RuntimeError(
			f"refusing to escalate, program is not a regular file: {canonical}")
	if info.st_uid != 0 or info.st_mode & 0o022:
		raise RuntimeError(
			f"refusing to escalate, program not owned by root or writable by non-root: {canonical}")
	_check_dir_chain(os.path.dirname(canonical))
	return canonical


def _show_error_dialog(message):
	"""Show a modal error dialog for a refused escalation.

	Falls back to stderr when Gtk is unavailable (headless runs,
	tests): the refusal must never crash the GUI, and failing closed
	with the reason on stderr beats a traceback.
	"""
	try:
		from gi.repository import Gtk
		dialog = Gtk.MessageDialog(
			modal=True,
			message_type=Gtk.MessageType.ERROR,
			buttons=Gtk.ButtonsType.CLOSE,
		)
		dialog.set_title("Howdy Error")
		dialog.props.text = message
		dialog.run()
		dialog.destroy()
	except Exception:
		print(message, file=sys.stderr)


def escalate_if_needed(argv, path, write=True):
	"""Prepend pkexec when the invoking user cannot do this operation.

	`path` is the file or directory the operation needs access to;
	`write` selects write access, otherwise read access is checked.
	pkexec prompts through the session's polkit agent and runs the
	program as root under the stock org.freedesktop.policykit.exec
	action; the howdy CLI already attributes a pkexec invocation to
	the invoking user through PKEXEC_UID. The program is canonicalized
	and vetted by _check_program first; anything that fails the vet
	raises RuntimeError instead of escalating.
	"""
	if path is None:
		return list(argv)

	mode = os.W_OK if write else os.R_OK
	if os.access(path, mode):
		return list(argv)

	# pkexec needs an absolute program path. Resolve it and vet it:
	# the program name comes from the unprivileged GUI, so a binary
	# planted earlier in PATH must never be the thing that runs as
	# root. Refuse instead.
	program = _check_program(shutil.which(argv[0]) or argv[0])
	return ["pkexec", program] + list(argv[1:])


class _RefusedProcess:
	"""Stand-in for a process refused before it started.

	Behaves like a process that exited 126, so callers that wait on
	it see a failure instead of a traceback. The refusal reason is
	carried on stderr; for popen_escalated it is also the first line
	of stdout, so callers that stream output show it.
	"""

	def __init__(self, args, message, stdout=b""):
		self.args = args
		self.returncode = 126
		self.stdout = io.BytesIO(stdout)
		self.stderr = io.BytesIO(message.encode("utf-8"))

	def wait(self, timeout=None):
		return 126

	def poll(self):
		return 126

	def terminate(self):
		return None

	def kill(self):
		return None


def run_howdy(argv, path, write=True):
	"""Run the howdy CLI, escalating via pkexec only when needed.

	A refused escalation returns a failed result (exit 126, reason
	on stderr) instead of raising: the callers already show an error
	dialog on a non-zero status.
	"""
	try:
		command = escalate_if_needed(["howdy"] + list(argv), path, write)
	except RuntimeError as exc:
		return subprocess.CompletedProcess(
			["howdy"] + list(argv), 126, "", str(exc))
	return subprocess.run(
		command,
		capture_output=True,
		text=True,
	)


def popen_howdy(argv, path, write=True, **kwargs):
	"""Popen variant of run_howdy for callers that stream output.

	A refused escalation shows an error dialog and returns a
	stand-in failed process: these callers never check the status,
	so without the dialog the refusal would pass silently.
	"""
	try:
		command = escalate_if_needed(["howdy"] + list(argv), path, write)
	except RuntimeError as exc:
		_show_error_dialog(str(exc))
		return _RefusedProcess(["howdy"] + list(argv), str(exc))
	return subprocess.Popen(
		command,
		**kwargs,
	)


def popen_escalated(argv, path, write=True, **kwargs):
	"""Popen variant for a caller-supplied program (the dlib-data
	install script), escalating via pkexec only when needed.

	A refused escalation returns a stand-in failed process whose
	output carries the reason, so the caller's own error handling
	shows it; no separate dialog is shown here.
	"""
	try:
		command = escalate_if_needed(list(argv), path, write)
	except RuntimeError as exc:
		return _RefusedProcess(
			list(argv), str(exc), stdout=(str(exc) + "\n").encode("utf-8"))
	return subprocess.Popen(
		command,
		**kwargs,
	)
