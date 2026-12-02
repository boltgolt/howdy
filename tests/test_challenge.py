"""Camera-free tests for the expression metrics and decision rules."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import challenge  # noqa: E402


def _eye(ear):
	"""Create six points with a known eye aspect ratio."""
	return np.asarray(
		[
			(0, 0),
			(1, 2 * ear),
			(3, 2 * ear),
			(4, 0),
			(3, -2 * ear),
			(1, -2 * ear),
		],
		dtype=float,
	)


def _mouth(mar):
	"""Create eight inner-mouth points with a known mouth aspect ratio."""
	return np.asarray(
		[
			(0, 0),
			(1, 0),
			(2, 2 * mar),
			(3, 2 * mar),
			(4, 0),
			(3, -2 * mar),
			(2, -2 * mar),
			(1, 0),
		],
		dtype=float,
	)


def _neutral():
	return {"right_ear": 0.30, "left_ear": 0.30, "mar": 0.10, "smile": 0.40}


def test_eye_aspect_ratio_returns_expected_ratio():
	assert np.isclose(challenge.eye_aspect_ratio(_eye(0.5)), 0.5)


def test_eye_aspect_ratio_handles_zero_width():
	assert challenge.eye_aspect_ratio(np.zeros((6, 2))) == 0.0


def test_mouth_aspect_ratio_returns_expected_ratio():
	assert np.isclose(challenge.mouth_aspect_ratio(_mouth(1.0)), 1.0)


def test_mouth_aspect_ratio_handles_zero_width():
	assert challenge.mouth_aspect_ratio(np.zeros((8, 2))) == 0.0


def test_left_wink_requires_left_eye_closed_and_right_eye_open():
	values = {"left_ear": 0.10, "right_ear": 0.25}
	assert challenge._is_action("left_wink", values, _neutral())
	assert not challenge._is_action(
		"left_wink", {"left_ear": 0.10, "right_ear": 0.10}, _neutral()
	)


def test_right_wink_requires_right_eye_closed_and_left_eye_open():
	values = {"right_ear": 0.10, "left_ear": 0.25}
	assert challenge._is_action("right_wink", values, _neutral())
	assert not challenge._is_action(
		"right_wink", {"right_ear": 0.10, "left_ear": 0.10}, _neutral()
	)


def test_both_winks_reject_blinking_both_eyes():
	assert not challenge._is_action(
		"left_wink", {"left_ear": 0.10, "right_ear": 0.10}, _neutral()
	)
	assert not challenge._is_action(
		"right_wink", {"right_ear": 0.10, "left_ear": 0.10}, _neutral()
	)


def test_mouth_open_requires_mar_above_threshold():
	assert challenge._is_action("mouth_open", {"mar": 0.51}, _neutral())
	assert not challenge._is_action("mouth_open", {"mar": 0.50}, _neutral())


def test_smile_is_compared_to_neutral_baseline():
	assert challenge._is_action("smile", {"smile": 0.45}, _neutral())
	assert not challenge._is_action("smile", {"smile": 0.44}, _neutral())


class _Point:
	def __init__(self, x, y):
		self.x = x
		self.y = y


class _Shape:
	def __init__(self, points):
		self.points = points

	def part(self, index):
		return _Point(*self.points[index])


def test_landmark_values_uses_68_point_eye_and_mouth_ranges():
	points = [(0, 0)] * 68
	points[36:42] = _eye(0.4).tolist()
	points[42:48] = _eye(0.6).tolist()
	points[48] = (0, 0)
	points[54] = (2, 0)
	points[0] = (0, 0)
	points[16] = (10, 0)
	points[60:68] = _mouth(1.0).tolist()

	values = challenge._landmark_values(_Shape(points))

	assert np.isclose(values["right_ear"], 0.4)
	assert np.isclose(values["left_ear"], 0.6)
	assert np.isclose(values["mar"], 1.0)
	assert np.isclose(values["smile"], 0.2)


def test_face_values_ignores_zero_or_multiple_faces():
	gray = np.zeros((20, 20), dtype=np.uint8)
	assert challenge._face_values(gray, lambda _gray, _upsample: [], None) == (None, 0)
	faces = [object(), object()]
	assert challenge._face_values(gray, lambda _gray, _upsample: faces, None) == (None, 2)


def test_instruction_names_the_requested_anatomical_eye():
	assert "anatomical left eye" in challenge._instruction("left_wink").lower()
	assert "anatomical right eye" in challenge._instruction("right_wink").lower()
