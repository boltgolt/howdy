# Reads the [challenge] config section and runs the expression challenge
# after a face match in compare.py.
#
# The challenge module itself (challenge.py) is only imported when
# [challenge] enabled = true, so Howdy keeps working without it.

import importlib
import sys
import traceback

# compare.py exits with this code when the challenge fails
EXIT_CHALLENGE_FAILED = 14

DEFAULTS = {
	"enabled": False,
	"count": 2,
	"timeout": 5.0,
	"hold_frames": 3,
}


def read_settings(config):
	"""Read the [challenge] section, using defaults for missing keys or a missing section"""
	settings = {
		"enabled": config.getboolean("challenge", "enabled", fallback=DEFAULTS["enabled"]),
		"count": config.getint("challenge", "count", fallback=DEFAULTS["count"]),
		"timeout": config.getfloat("challenge", "timeout", fallback=DEFAULTS["timeout"]),
		"hold_frames": config.getint("challenge", "hold_frames", fallback=DEFAULTS["hold_frames"]),
	}

	if settings["count"] < 1:
		raise ValueError("[challenge] count must be 1 or higher")
	if settings["timeout"] <= 0:
		raise ValueError("[challenge] timeout must be higher than 0")
	if settings["hold_frames"] < 1:
		raise ValueError("[challenge] hold_frames must be 1 or higher")

	return settings


def passed(settings, cap, module_name="challenge"):
	"""
	Return True if the user may log in. settings comes from read_settings().

	Disabled: always True, challenge module is never imported.
	Enabled: result of challenge.run(cap, n, timeout, hold).
	Fails closed (False) if the module is missing or raises.
	"""
	if not settings["enabled"]:
		return True

	try:
		challenge = importlib.import_module(module_name)
	except ImportError:
		print("Expression challenge is enabled but the challenge module could not be loaded", file=sys.stderr)
		traceback.print_exc()
		return False

	try:
		result = challenge.run(
			cap,
			n=settings["count"],
			timeout=settings["timeout"],
			hold=settings["hold_frames"],
		)
	except Exception:
		print("Expression challenge crashed", file=sys.stderr)
		traceback.print_exc()
		return False

	return bool(result)
