"""Tests for the howdy-gtk FaceEngine. Run from howdy-gtk/: python3 -m unittest discover tests"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import PurePath

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

DLIB_DIR = os.environ.get("HOWDY_DLIB_DATA", "/usr/local/share/dlib-data")
HAVE_DLIB_DATA = os.path.exists(os.path.join(DLIB_DIR, "shape_predictor_5_face_landmarks.dat"))


@unittest.skipUnless(HAVE_DLIB_DATA, "dlib data files not installed")
class FaceEngineTest(unittest.TestCase):
	def setUp(self):
		self.tmp = tempfile.TemporaryDirectory()
		self.addCleanup(self.tmp.cleanup)
		self.config = os.path.join(self.tmp.name, "config.ini")
		open(self.config, "w").write("[video]\ncertainty = 3.5\ndark_threshold = 60\n")
		from face_engine import FaceEngine
		self.engine = FaceEngine(self.config, PurePath(self.tmp.name), PurePath(DLIB_DIR))

	def write_model(self, user, data):
		with open(os.path.join(self.tmp.name, user + ".dat"), "w") as f:
			f.write(data if isinstance(data, str) else json.dumps(data))

	def test_confidence_anchors(self):
		self.assertEqual(self.engine.confidence(0.0), 100)
		self.assertEqual(self.engine.confidence(self.engine.match_limit), 60)
		self.assertEqual(self.engine.confidence(self.engine.match_limit * 3), 0)

	def test_confidence_never_increases_with_distance(self):
		scores = [self.engine.confidence(d / 100) for d in range(0, 120, 5)]
		self.assertEqual(scores, sorted(scores, reverse=True))

	def test_missing_and_empty_models(self):
		self.assertFalse(self.engine.load_models("nobody"))
		self.write_model("empty", [])
		self.assertFalse(self.engine.load_models("empty"))

	def test_load_all_users_skips_corrupt_files(self):
		self.write_model("bad", "not json")
		self.write_model("ok", [{"label": "x", "data": [[0.0] * 128]}])
		self.assertEqual(self.engine.load_all_users(), 1)
		self.assertEqual(self.engine.enrolled, {"ok": 1})

	def test_darkness(self):
		import numpy as np
		self.assertTrue(self.engine.compute_darkness(np.full((480, 640), 10, np.uint8))[1])
		self.assertFalse(self.engine.compute_darkness(np.full((480, 640), 200, np.uint8))[1])

	def test_blank_frame_has_no_faces(self):
		import cv2
		import numpy as np
		frame = np.zeros((480, 640, 3), np.uint8)
		gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
		self.assertEqual(self.engine.detect_and_encode(frame, gray, do_encode=False), [])

	def test_missing_dlib_data_raises_clear_error(self):
		from face_engine import FaceEngine
		with self.assertRaises(RuntimeError) as ctx:
			FaceEngine(self.config, PurePath(self.tmp.name), PurePath(self.tmp.name))
		self.assertIn("install.sh", str(ctx.exception))


if __name__ == "__main__":
	unittest.main()
