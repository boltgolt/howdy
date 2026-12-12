"""Face detection and encoding engine for howdy-gtk Video tab overlay.

Provides live face detection, encoding comparison against enrolled models,
and darkness analysis using the same dlib models and metrics as Howdy's
authentication path (compare.py), but scoped to the diagnostic GUI.
"""

import configparser
import json
import os
from pathlib import PurePath
from typing import NamedTuple, Optional

import cv2
import dlib
import numpy as np


class FaceResult(NamedTuple):
	"""Result of face detection (+ optional encoding) on a single face."""

	rect: dlib.rectangle
	encoding: Optional[np.ndarray]
	best_distance: Optional[float]
	is_match: bool
	# Facial landmark points (x, y) in original frame coordinates
	landmarks: Optional[list] = None
	# Who the best-matching enrolled model belongs to (only set on a match)
	identity: Optional[str] = None
	model_label: Optional[str] = None


class FaceEngine:
	"""Runs dlib face detection and encoding for the howdy-gtk Video tab.

	Uses the same models and distance metric as Howdy's compare.py,
	but runs in the GUI thread for real-time diagnostic feedback.
	"""

	def __init__(self, config_path: str, models_dir: PurePath, dlib_data_dir: PurePath):
		"""Initialize the engine with config and model paths.

		Args:
			config_path: Path to howdy's config.ini
			models_dir: Path to directory containing user .dat model files
			dlib_data_dir: Path to directory containing dlib .dat model files
		"""
		self._models_dir = models_dir
		self._dlib_data_dir = dlib_data_dir
		self._encodings: Optional[np.ndarray] = None
		# Encodings of ALL enrolled users, so other people can be recognised too
		self._flat_enc: Optional[np.ndarray] = None
		self._flat_meta: list = []
		self.enrolled: dict = {}  # user -> number of models

		# Read config
		config = configparser.ConfigParser()
		config.read(config_path)

		self.certainty_threshold = config.getfloat("video", "certainty", fallback=3.5)
		self.dark_threshold = config.getfloat("video", "dark_threshold", fallback=60.0)
		self.use_cnn = config.getboolean("core", "use_cnn", fallback=False)
		self.max_height = config.getfloat("video", "max_height", fallback=320.0)

		# Initialize dlib models
		try:
			if self.use_cnn:
				self._detector = dlib.cnn_face_detection_model_v1(
					str(dlib_data_dir / "mmod_human_face_detector.dat")
				)
			else:
				self._detector = dlib.get_frontal_face_detector()

			self._pose_predictor = dlib.shape_predictor(
				str(dlib_data_dir / "shape_predictor_5_face_landmarks.dat")
			)
			self._face_encoder = dlib.face_recognition_model_v1(
				str(dlib_data_dir / "dlib_face_recognition_resnet_model_v1.dat")
			)
		except (OSError, RuntimeError) as e:
			raise RuntimeError(
				"dlib models missing or corrupt in {}. Run install.sh to download them. Error: {}".format(
					dlib_data_dir, e
				)
			) from e

		# CLAHE equalizer (same as compare.py)
		self._clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))

	def load_models(self, user: str) -> bool:
		"""Load face encodings for a user from their .dat model file.

		Args:
			user: Username whose models to load

		Returns:
			True if models were loaded successfully, False otherwise.
		"""
		model_path = str(self._models_dir / f"{user}.dat")

		if not os.path.exists(model_path):
			return False

		try:
			with open(model_path, "r") as f:
				models = json.load(f)
		except (json.JSONDecodeError, IOError):
			return False

		if not models:
			return False

		encodings = []
		for model in models:
			encodings += model["data"]

		if not encodings:
			return False

		self._encodings = np.array(encodings)
		return True

	def load_all_users(self) -> int:
		"""Load encodings of every enrolled user. Returns number of models."""
		encs, meta, enrolled = [], [], {}
		try:
			names = sorted(os.listdir(str(self._models_dir)))
		except OSError:
			names = []
		for fname in names:
			if not fname.endswith(".dat"):
				continue
			user = fname[:-4]
			try:
				with open(os.path.join(str(self._models_dir), fname)) as f:
					models = json.load(f)
			except (OSError, ValueError):
				continue  # unreadable or corrupt: skip this user
			for m in models:
				label = m.get("label", "")
				for e in m.get("data", []):
					encs.append(e)
					meta.append((user, label))
				enrolled[user] = enrolled.get(user, 0) + 1
		self._flat_enc = np.array(encs) if encs else None
		self._flat_meta = meta
		self.enrolled = enrolled
		return sum(enrolled.values())

	@property
	def match_limit(self) -> float:
		"""Largest distance that still counts as a match."""
		return self.certainty_threshold / 10

	def confidence(self, distance: float) -> int:
		"""Map a distance to a 0-100 score. Heuristic, not a probability:
		0 distance = 100, the match limit = 60 (the pass/fail line), and it
		falls to 0 at three times the limit."""
		t = self.match_limit
		if distance <= t:
			pct = 100 - 40 * distance / t
		else:
			pct = 60 * (1 - (distance - t) / (2 * t))
		return int(max(0, min(100, round(pct))))

	def has_models(self) -> bool:
		return self._flat_enc is not None or self._encodings is not None

	def compute_darkness(self, frame_gray: np.ndarray) -> tuple:
		"""Compute frame darkness using the same histogram method as compare.py.

		Args:
			frame_gray: Grayscale image (uint8)

		Returns:
			Tuple of (darkness_percentage, is_too_dark)
		"""
		hist = cv2.calcHist([frame_gray], [0], None, [8], [0, 256])
		hist_total = np.sum(hist)

		if hist_total == 0:
			return (100.0, True)

		darkness = float(hist[0][0] / hist_total * 100)
		return (darkness, darkness > self.dark_threshold)

	def detect_and_encode(
		self,
		frame_bgr: np.ndarray,
		frame_gray: np.ndarray,
		do_encode: bool = True,
	) -> list:
		"""Detect faces and optionally compute encoding comparisons.

		Resizes frames to max_height before detection (matching compare.py's
		approach) for speed, then scales bounding boxes back to original
		coordinates.

		Args:
			frame_bgr: Color BGR image for encoding (uint8)
			frame_gray: Grayscale image for detection (uint8)
			do_encode: If True, compute face encodings and match against models

		Returns:
			List of FaceResult objects, one per detected face. Bounding boxes
			are in original frame coordinates.
		"""
		# Resize to max_height for faster detection (same as compare.py)
		h = frame_gray.shape[0]
		scale = (self.max_height / h) if h > 0 else 1.0

		if scale != 1.0:
			det_frame = cv2.resize(
				frame_bgr, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA
			)
			det_gray = cv2.resize(
				frame_gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA
			)
		else:
			det_frame = frame_bgr
			det_gray = frame_gray

		# Detect faces (upsample factor 1, same as compare.py)
		face_locations = self._detector(det_gray, 1)

		# Inverse scale for mapping bounding boxes back to original coords
		inv_scale = 1.0 / scale if scale != 0 else 1.0

		results = []
		for fl in face_locations:
			# CNN detector returns objects with .rect attribute
			if self.use_cnn:
				det_rect = fl.rect
			else:
				det_rect = fl

			# Scale bounding box back to original frame coordinates
			rect = dlib.rectangle(
				int(det_rect.left() * inv_scale),
				int(det_rect.top() * inv_scale),
				int(det_rect.right() * inv_scale),
				int(det_rect.bottom() * inv_scale),
			)

			encoding = None
			best_distance = None
			is_match = False

			# Landmarks are cheap, so compute them on every detection
			landmark = self._pose_predictor(det_frame, det_rect)
			points = [
				(p.x * inv_scale, p.y * inv_scale) for p in landmark.parts()
			]

			identity = None
			model_label = None

			known = self._flat_enc if self._flat_enc is not None else self._encodings
			if do_encode and known is not None:
				encoding = np.array(
					self._face_encoder.compute_face_descriptor(det_frame, landmark, 1)
				)

				# Compare against every enrolled model (Euclidean distance)
				matches = np.linalg.norm(known - encoding, axis=1)
				best_idx = int(np.argmin(matches))
				best_distance = float(matches[best_idx])
				# Threshold is certainty/10 (matching compare.py's video_certainty)
				is_match = 0 < best_distance < (self.certainty_threshold / 10)
				if is_match and self._flat_meta:
					identity, model_label = self._flat_meta[best_idx]

			results.append(
				FaceResult(
					rect=rect,
					encoding=encoding,
					best_distance=best_distance,
					is_match=is_match,
					landmarks=points,
					identity=identity,
					model_label=model_label,
				)
			)

		return results
