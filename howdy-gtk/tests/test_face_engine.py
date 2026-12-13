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

	def engine_with(self, config_text):
		from face_engine import FaceEngine
		path = os.path.join(self.tmp.name, "other.ini")
		with open(path, "w") as f:
			f.write(config_text)
		return FaceEngine(path, PurePath(self.tmp.name), PurePath(DLIB_DIR))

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

	def test_malformed_model_files_do_not_stop_healthy_users(self):
		good = [{"label": "front", "data": [[0.5] * 128]}]
		self.write_model("a_wrong_shape", {"data": []})            # valid JSON, wrong structure
		self.write_model("b_strings", ["x", 3, None])              # not model records
		self.write_model("c_short_vector", [{"label": "s", "data": [[0.1] * 5]}])
		self.write_model("d_bad_values", [{"label": "v", "data": [["a"] * 128]}])
		self.write_model("e_good", good)
		self.assertEqual(self.engine.load_all_users(), 1)
		self.assertEqual(self.engine.enrolled, {"e_good": 1})
		self.assertTrue(self.engine.load_models("e_good"))
		self.assertFalse(self.engine.load_models("a_wrong_shape"))

	def test_max_height_zero_disables_resizing(self):
		import cv2
		import numpy as np
		engine = self.engine_with("[video]\nmax_height = 0\n")
		frame = np.zeros((480, 640, 3), np.uint8)
		gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
		self.assertEqual(engine.detect_and_encode(frame, gray, do_encode=False), [])

	def test_every_rotate_mode_runs(self):
		import cv2
		import numpy as np
		frame = np.zeros((480, 640, 3), np.uint8)
		gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
		for mode in range(5):
			engine = self.engine_with("[video]\nrotate = %d\n" % mode)
			for n in range(3):
				self.assertEqual(engine.detect_and_encode(frame, gray, False, n), [])

	def test_rotation_mapping_round_trips(self):
		import cv2
		import numpy as np
		width, height = 640, 480
		for code in (cv2.ROTATE_90_COUNTERCLOCKWISE, cv2.ROTATE_90_CLOCKWISE):
			img = np.zeros((height, width), np.uint8)
			img[100, 200] = 255  # marker at x=200, y=100
			ys, xs = np.nonzero(cv2.rotate(img, code))
			x, y = self.engine._unrotate_point(xs[0], ys[0], code, width, height)
			self.assertEqual((round(x), round(y)), (200, 100))

	def test_rotation_codes_follow_compare_py(self):
		import cv2
		for mode, expected in ((0, [None] * 3),
				(1, [None, cv2.ROTATE_90_COUNTERCLOCKWISE, cv2.ROTATE_90_CLOCKWISE]),
				(2, [cv2.ROTATE_90_COUNTERCLOCKWISE, cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_90_COUNTERCLOCKWISE]),
				(3, [cv2.ROTATE_90_COUNTERCLOCKWISE] * 3),
				(4, [cv2.ROTATE_90_CLOCKWISE] * 3)):
			engine = self.engine_with("[video]\nrotate = %d\n" % mode)
			self.assertEqual([engine._rotation_code(n) for n in range(3)], expected)

	def test_equalize_keeps_shape_and_raises_contrast(self):
		import numpy as np
		low = np.tile(np.linspace(100, 120, 640, dtype=np.uint8), (480, 1))
		out = self.engine.equalize(low)
		self.assertEqual(out.shape, low.shape)
		self.assertGreater(int(out.max()) - int(out.min()), int(low.max()) - int(low.min()))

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
