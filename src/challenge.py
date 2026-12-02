"""Randomized facial-expression challenge based on dlib's 68 landmarks."""

import argparse
import os
import random
import time

import cv2
import numpy as np


EXPRESSIONS = ("left_wink", "right_wink", "mouth_open", "smile")
LANDMARK_MODEL = os.environ.get(
	"HOWDY_LANDMARK_MODEL",
	os.path.join(os.path.dirname(__file__), "dlib-data", "shape_predictor_68_face_landmarks.dat")
)


def _read_gray(cap):
	"""Read one grayscale frame from Howdy's or OpenCV's capture wrapper."""
	if hasattr(cap, "read_frame"):
		frame, gray = cap.read_frame()
		if gray is not None and len(gray.shape) == 2:
			return gray
	else:
		ok, frame = cap.read()
		if not ok or frame is None:
			return None

	if frame is None:
		return None
	if len(frame.shape) == 2:
		return frame
	return cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)


def eye_aspect_ratio(points):
	"""Return EAR for six ordered eye landmarks."""
	points = np.asarray(points, dtype=float)
	horizontal = np.linalg.norm(points[0] - points[3])
	if horizontal == 0:
		return 0.0
	return (np.linalg.norm(points[1] - points[5]) + np.linalg.norm(points[2] - points[4])) / (2.0 * horizontal)


def mouth_aspect_ratio(points):
	"""Return MAR for the eight inner-mouth landmarks (indices 60-67)."""
	points = np.asarray(points, dtype=float)
	horizontal = np.linalg.norm(points[0] - points[4])
	if horizontal == 0:
		return 0.0
	return (np.linalg.norm(points[2] - points[6]) + np.linalg.norm(points[3] - points[5])) / (2.0 * horizontal)


def _landmark_values(shape):
	points = np.asarray([(shape.part(i).x, shape.part(i).y) for i in range(68)], dtype=float)
	return {
		# dlib 68-point indexing: 36-41 subject right eye; 42-47 subject left eye.
		"right_ear": eye_aspect_ratio(points[36:42]),
		"left_ear": eye_aspect_ratio(points[42:48]),
		"mar": mouth_aspect_ratio(points[60:68]),
		"smile": np.linalg.norm(points[48] - points[54]) / max(1.0, np.linalg.norm(points[0] - points[16])),
	}


def _face_values(gray, detector, predictor):
	faces = detector(gray, 0)
	if len(faces) != 1:
		return None, len(faces)
	return _landmark_values(predictor(gray, faces[0])), 1


def _is_action(expression, values, neutral):
	if expression == "left_wink":
		closed = values["left_ear"]
		open_eye = values["right_ear"]
		return closed < min(0.20, neutral["left_ear"] * 0.72) and open_eye > max(0.16, neutral["right_ear"] * 0.55) and open_eye - closed > 0.035
	if expression == "right_wink":
		closed = values["right_ear"]
		open_eye = values["left_ear"]
		return closed < min(0.20, neutral["right_ear"] * 0.72) and open_eye > max(0.16, neutral["left_ear"] * 0.55) and open_eye - closed > 0.035
	if expression == "mouth_open":
		return values["mar"] > 0.50
	if expression == "smile":
		return values["smile"] >= neutral["smile"] * 1.12
	return False


def _instruction(expression):
	return {
		"left_wink": "Close your LEFT eye (your anatomical left eye).",
		"right_wink": "Close your RIGHT eye (your anatomical right eye).",
		"mouth_open": "Open your mouth clearly.",
		"smile": "Smile clearly.",
	}[expression]


def run(cap, n=2, timeout=5.0, hold=3, debug=False, model_path=LANDMARK_MODEL, expression=None):
	"""Sample ``n`` unique expression challenges and return True only if all pass.

	A neutral baseline is taken from 10 single-face frames. Each requested
	expression must then meet its landmark thresholds for ``hold`` consecutive
	frames before its per-expression timeout expires.
	"""
	if n < 1 or n > len(EXPRESSIONS) or timeout <= 0 or hold < 1:
		print("Invalid challenge settings: n must be between 1 and 4, timeout > 0, hold >= 1.")
		return False
	try:
		import dlib
	except ImportError:
		print("The 4-expression challenge needs dlib. Install dlib in this Python environment.")
		return False
	if not os.path.isfile(model_path):
		print("The 68-point model is missing: {}".format(model_path))
		print("Set HOWDY_LANDMARK_MODEL or place shape_predictor_68_face_landmarks.dat in src/dlib-data.")
		return False

	detector = dlib.get_frontal_face_detector()
	try:
		predictor = dlib.shape_predictor(model_path)
	except RuntimeError as error:
		print("Could not load the 68-point landmark model: {}".format(error))
		return False

	neutral_frames = []
	baseline_deadline = time.monotonic() + max(timeout, 5.0)
	print("Keep a neutral expression while calibrating (10 frames).")
	while len(neutral_frames) < 10 and time.monotonic() < baseline_deadline:
		gray = _read_gray(cap)
		if gray is None:
			return False
		values, face_count = _face_values(gray, detector, predictor)
		if values is not None:
			neutral_frames.append(values)
		elif debug:
			print("DEBUG calibration faces={}".format(face_count))
	if len(neutral_frames) < 10:
		print("Could not collect 10 neutral single-face frames.")
		return False
	neutral = {key: float(np.mean([row[key] for row in neutral_frames])) for key in neutral_frames[0]}
	if debug:
		print("DEBUG neutral={}".format(neutral))

	challenges = [expression] if expression else random.SystemRandom().sample(EXPRESSIONS, n)
	print("Random challenges: {}".format(", ".join(challenges)))
	for expression in challenges:
		print(_instruction(expression))
		deadline = time.monotonic() + timeout
		consecutive = 0
		last_debug = 0.0
		while time.monotonic() < deadline:
			gray = _read_gray(cap)
			if gray is None:
				return False
			values, face_count = _face_values(gray, detector, predictor)
			if values is None:
				consecutive = 0
				if debug and time.monotonic() - last_debug >= 0.5:
					print("DEBUG {} faces={}".format(expression, face_count))
					last_debug = time.monotonic()
				continue
			matched = _is_action(expression, values, neutral)
			consecutive = consecutive + 1 if matched else 0
			if debug and time.monotonic() - last_debug >= 0.5:
				print("DEBUG {} matched={} consecutive={} values={}".format(expression, matched, consecutive, values))
				last_debug = time.monotonic()
			if consecutive >= hold:
				print("{} challenge passed.".format(expression))
				break
		else:
			print("Timed out on {}.".format(expression))
			return False
	return True


def main():
	parser = argparse.ArgumentParser(description="Run Howdy's randomized facial-expression challenge")
	parser.add_argument("--device", default=os.environ.get("HOWDY_CAMERA_DEVICE", "/dev/video0"))
	parser.add_argument("--n", type=int, default=int(os.environ.get("CHALLENGE_N", "2")))
	parser.add_argument("--timeout", type=float, default=float(os.environ.get("CHALLENGE_TIMEOUT", "5.0")))
	parser.add_argument("--hold", type=int, default=int(os.environ.get("CHALLENGE_HOLD", "3")))
	parser.add_argument("--debug", action="store_true", help="print landmark measurements while challenging")
	parser.add_argument("--model", default=LANDMARK_MODEL, help="path to the dlib 68-point model")
	parser.add_argument("--expression", choices=EXPRESSIONS, help="run one chosen expression for focused calibration")
	args = parser.parse_args()

	backend = cv2.CAP_V4L2 if args.device.startswith("/dev/video") else cv2.CAP_ANY
	cap = cv2.VideoCapture(args.device, backend)
	if not cap.isOpened():
		print("Could not open camera: {}".format(args.device))
		return 1
	if args.device.startswith("/dev/video"):
		cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
		cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
		cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
	try:
		n = 1 if args.expression else args.n
		return 0 if run(cap, n=n, timeout=args.timeout, hold=args.hold, debug=args.debug, model_path=args.model, expression=args.expression) else 1
	finally:
		cap.release()


if __name__ == "__main__":
	raise SystemExit(main())
