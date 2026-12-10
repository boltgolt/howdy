# Run the howdy CLI (and the dlib-data installer) as the invoking user,
# escalating through polkit only when the operation needs privilege the
# user lacks. The GUI itself always runs unprivileged.
import os
import shutil
import subprocess


def escalate_if_needed(argv, path, write=True):
	"""Prepend pkexec when the invoking user cannot do this operation.

	`path` is the file or directory the operation needs access to;
	`write` selects write access, otherwise read access is checked.
	pkexec prompts through the session's polkit agent and runs the
	program as root under the stock org.freedesktop.policykit.exec
	action; the howdy CLI already attributes a pkexec invocation to
	the invoking user through PKEXEC_UID.
	"""
	if path is None:
		return list(argv)

	mode = os.W_OK if write else os.R_OK
	if os.access(path, mode):
		return list(argv)

	# pkexec needs an absolute program path
	program = shutil.which(argv[0]) or argv[0]
	return ["pkexec", program] + list(argv[1:])


def run_howdy(argv, path, write=True):
	"""Run the howdy CLI, escalating via pkexec only when needed."""
	return subprocess.run(
		escalate_if_needed(["howdy"] + list(argv), path, write),
		capture_output=True,
		text=True,
	)


def popen_howdy(argv, path, write=True, **kwargs):
	"""Popen variant of run_howdy for callers that stream output."""
	return subprocess.Popen(
		escalate_if_needed(["howdy"] + list(argv), path, write),
		**kwargs,
	)
