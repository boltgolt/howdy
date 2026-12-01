"""[challenge] 설정 읽기, compare.py 분기, pam.py 종료 코드 14 처리 테스트 (웹캠 필요 없음).

- challenge_gate: 설정 fallback / 값 검증 / enabled일 때만 challenge import
- compare.py: dlib·카메라·challenge를 가짜 모듈로 바꿔 실제 스크립트를 실행하고 종료 코드 확인
- pam.py: 가짜 pamh로 doAuth()를 호출해 종료 코드 → PAM 결과 확인

src/challenge.py(다른 팀원 담당)가 없어도 통과해야 한다.
"""
import configparser
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import textwrap
import types

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)

import challenge_gate  # noqa: E402


def make_config(text=""):
	config = configparser.ConfigParser()
	config.read_string(textwrap.dedent(text))
	return config


# ---------------------------------------------------------------------------
# 1. 설정 읽기
# ---------------------------------------------------------------------------

def test_defaults_when_section_missing():
	settings = challenge_gate.read_settings(make_config("[core]\nuse_cnn = false\n"))
	assert settings == {"enabled": False, "count": 2, "timeout": 5.0, "hold_frames": 3}


def test_defaults_for_missing_keys():
	settings = challenge_gate.read_settings(make_config("[challenge]\nenabled = true\n"))
	assert settings == {"enabled": True, "count": 2, "timeout": 5.0, "hold_frames": 3}


def test_reads_values():
	settings = challenge_gate.read_settings(make_config("""
		[challenge]
		enabled = yes
		count = 3
		timeout = 7.5
		hold_frames = 5
	"""))
	assert settings == {"enabled": True, "count": 3, "timeout": 7.5, "hold_frames": 5}


@pytest.mark.parametrize("key, value", [
	("count", "0"),
	("timeout", "0"),
	("timeout", "-1"),
	("hold_frames", "0"),
])
def test_rejects_out_of_range_values(key, value):
	with pytest.raises(ValueError):
		challenge_gate.read_settings(make_config("[challenge]\n%s = %s\n" % (key, value)))


def test_rejects_non_numeric_values():
	with pytest.raises(ValueError):
		challenge_gate.read_settings(make_config("[challenge]\ncount = two\n"))


def test_shipped_config_has_challenge_section_disabled():
	config = configparser.ConfigParser()
	config.read(os.path.join(SRC, "config.ini"))
	assert config.has_section("challenge")
	assert challenge_gate.read_settings(config) == {
		"enabled": False, "count": 2, "timeout": 5.0, "hold_frames": 3,
	}


# ---------------------------------------------------------------------------
# 2. 분기 (enabled / disabled, 통과 / 실패, 모듈 없음 / 예외)
# ---------------------------------------------------------------------------

ENABLED = {"enabled": True, "count": 2, "timeout": 5.0, "hold_frames": 3}
DISABLED = dict(ENABLED, enabled=False)


@pytest.fixture
def fake_challenge(monkeypatch):
	"""sys.modules에 가짜 challenge 모듈을 넣고 호출 기록을 돌려준다"""
	module = types.ModuleType("fake_challenge")
	module.calls = []
	module.result = True

	def run(cap, n=2, timeout=5.0, hold=3):
		module.calls.append({"cap": cap, "n": n, "timeout": timeout, "hold": hold})
		return module.result

	module.run = run
	monkeypatch.setitem(sys.modules, "fake_challenge", module)
	return module


def test_disabled_passes_without_importing(monkeypatch):
	def fail_import(name):
		raise AssertionError("challenge must not be imported when disabled")

	monkeypatch.setattr(challenge_gate.importlib, "import_module", fail_import)
	assert challenge_gate.passed(DISABLED, cap=object()) is True


def test_enabled_passes_settings_to_run(fake_challenge):
	cap = object()
	settings = {"enabled": True, "count": 3, "timeout": 7.5, "hold_frames": 5}
	assert challenge_gate.passed(settings, cap, module_name="fake_challenge") is True
	assert fake_challenge.calls == [{"cap": cap, "n": 3, "timeout": 7.5, "hold": 5}]


def test_enabled_challenge_failed(fake_challenge):
	fake_challenge.result = False
	assert challenge_gate.passed(ENABLED, object(), module_name="fake_challenge") is False


def test_enabled_module_missing_fails_closed():
	assert challenge_gate.passed(ENABLED, object(), module_name="no_such_challenge_module") is False


def test_enabled_run_raises_fails_closed(fake_challenge):
	def broken(*args, **kwargs):
		raise RuntimeError("boom")

	fake_challenge.run = broken
	assert challenge_gate.passed(ENABLED, object(), module_name="fake_challenge") is False


def test_exit_code_is_14():
	assert challenge_gate.EXIT_CHALLENGE_FAILED == 14


# ---------------------------------------------------------------------------
# 3. compare.py 실제 실행 (dlib·카메라는 가짜, 얼굴은 항상 일치)
# ---------------------------------------------------------------------------

FAKE_DLIB = """
class _Rect:
	pass

def get_frontal_face_detector():
	return lambda image, upsample: [_Rect()]

def cnn_face_detection_model_v1(path):
	raise AssertionError("CNN is not used in this test")

def shape_predictor(path):
	return lambda image, rect: None

class face_recognition_model_v1:
	def __init__(self, path):
		pass

	def compute_face_descriptor(self, image, landmarks, jitters):
		# Distance to the stored all-zero model is 0.01 * sqrt(128) = 0.11 < 0.35
		return [0.01] * 128
"""

FAKE_VIDEO_CAPTURE = """
import numpy as np

class FakeCap:
	def get(self, prop):
		return 240

	def set(self, prop, value):
		return True

	def read(self):
		return True, np.full((240, 320, 3), 128, dtype=np.uint8)

	def release(self):
		pass

class VideoCapture:
	def __init__(self, config):
		self.internal = FakeCap()
		self.fw = 320

	def read_frame(self):
		ret, frame = self.internal.read()
		return frame, frame[:, :, 0].copy()
"""

FAKE_CHALLENGE = """
import os

def run(cap, n=2, timeout=5.0, hold=3):
	with open(os.environ["CHALLENGE_LOG"], "w") as f:
		f.write("%s %r %r %r" % (type(cap).__name__, n, timeout, hold))
	return os.environ["CHALLENGE_RESULT"] == "pass"
"""


def build_howdy_dir(tmp_path, challenge_section, with_challenge_module=True):
	"""compare.py와 실제 challenge_gate.py, 가짜 의존성을 tmp 폴더에 배치"""
	howdy = tmp_path / "howdy"
	(howdy / "recorders").mkdir(parents=True)
	(howdy / "models").mkdir()
	(howdy / "dlib-data").mkdir()

	shutil.copy(os.path.join(SRC, "compare.py"), str(howdy))
	shutil.copy(os.path.join(SRC, "challenge_gate.py"), str(howdy))

	config = configparser.ConfigParser()
	config.read(os.path.join(SRC, "config.ini"))
	config.set("snapshots", "capture_failed", "false")
	config.set("snapshots", "capture_successful", "false")
	if config.has_section("challenge"):
		config.remove_section("challenge")
	if challenge_section is not None:
		config.read_string(challenge_section)
	with open(str(howdy / "config.ini"), "w") as f:
		config.write(f)

	(howdy / "models" / "tester.dat").write_text(json.dumps([{"label": "test", "data": [[0.0] * 128]}]))
	(howdy / "dlib-data" / "shape_predictor_5_face_landmarks.dat").write_text("")
	(howdy / "dlib.py").write_text(FAKE_DLIB)
	(howdy / "snapshot.py").write_text("def generate(frames, text):\n\tpass\n")
	(howdy / "recorders" / "__init__.py").write_text("")
	(howdy / "recorders" / "video_capture.py").write_text(FAKE_VIDEO_CAPTURE)
	if with_challenge_module:
		(howdy / "challenge.py").write_text(FAKE_CHALLENGE)
	return howdy


def run_compare(howdy, tmp_path, result="pass"):
	log = tmp_path / "challenge.log"
	env = dict(os.environ, CHALLENGE_LOG=str(log), CHALLENGE_RESULT=result)
	# 실제 src/challenge.py가 생겨도 잡히지 않도록 PYTHONPATH 제거
	env.pop("PYTHONPATH", None)
	proc = subprocess.run(
		[sys.executable, str(howdy / "compare.py"), "tester"],
		env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60,
	)
	called = log.read_text() if log.exists() else None
	return proc, called


ENABLED_SECTION = """
[challenge]
enabled = true
count = 3
timeout = 4.5
hold_frames = 2
"""


def test_compare_without_challenge_section_succeeds(tmp_path):
	howdy = build_howdy_dir(tmp_path, challenge_section=None)
	proc, called = run_compare(howdy, tmp_path)
	assert proc.returncode == 0, proc.stderr.decode()
	assert called is None


def test_compare_disabled_works_without_challenge_module(tmp_path):
	howdy = build_howdy_dir(tmp_path, "[challenge]\nenabled = false\n", with_challenge_module=False)
	proc, called = run_compare(howdy, tmp_path)
	assert proc.returncode == 0, proc.stderr.decode()


def test_compare_enabled_challenge_passed(tmp_path):
	howdy = build_howdy_dir(tmp_path, ENABLED_SECTION)
	proc, called = run_compare(howdy, tmp_path, result="pass")
	assert proc.returncode == 0, proc.stderr.decode()
	# video_capture.internal(cv2.VideoCapture 호환 객체)이 설정값과 함께 전달됨
	assert called == "FakeCap 3 4.5 2"


def test_compare_enabled_challenge_failed_exits_14(tmp_path):
	howdy = build_howdy_dir(tmp_path, ENABLED_SECTION)
	proc, called = run_compare(howdy, tmp_path, result="fail")
	assert proc.returncode == 14, proc.stderr.decode()
	assert called is not None


def test_compare_enabled_without_challenge_module_exits_14(tmp_path):
	howdy = build_howdy_dir(tmp_path, ENABLED_SECTION, with_challenge_module=False)
	proc, called = run_compare(howdy, tmp_path)
	assert proc.returncode == 14, proc.stderr.decode()


# ---------------------------------------------------------------------------
# 4. pam.py 종료 코드 → PAM 결과 (python2 모듈 ConfigParser는 configparser로 대체)
# ---------------------------------------------------------------------------

class FakePamh:
	PAM_SUCCESS = 0
	PAM_SYSTEM_ERR = 4
	PAM_AUTH_ERR = 7
	PAM_USER_UNKNOWN = 10
	PAM_AUTHINFO_UNAVAIL = 9
	PAM_ERROR_MSG = 3
	PAM_TEXT_INFO = 4

	def __init__(self):
		self.messages = []

	class Message:
		def __init__(self, style, text):
			self.style = style
			self.text = text

	def conversation(self, message):
		self.messages.append((message.style, message.text))

	def get_user(self):
		return "tester"


@pytest.fixture
def pam(monkeypatch):
	monkeypatch.setitem(sys.modules, "ConfigParser", configparser)
	spec = importlib.util.spec_from_file_location("howdy_pam", os.path.join(SRC, "pam.py"))
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	# 테스트 환경(SSH 접속, 노트북 덮개 등)에 영향받지 않게
	module.config.set("core", "ignore_ssh", "false")
	module.config.set("core", "ignore_closed_lid", "false")
	monkeypatch.setattr(module.syslog, "syslog", lambda *a: None)
	return module


def auth_with_status(pam, monkeypatch, status):
	monkeypatch.setattr(pam.subprocess, "call", lambda *a, **k: status)
	pamh = FakePamh()
	return pam.doAuth(pamh), pamh


def test_pam_status_14_is_auth_error(pam, monkeypatch):
	result, pamh = auth_with_status(pam, monkeypatch, 14)
	assert result == FakePamh.PAM_AUTH_ERR
	assert (FakePamh.PAM_ERROR_MSG, "Expression challenge failed") in pamh.messages


def test_pam_status_0_still_succeeds(pam, monkeypatch):
	result, pamh = auth_with_status(pam, monkeypatch, 0)
	assert result == FakePamh.PAM_SUCCESS


def test_pam_unknown_status_still_system_error(pam, monkeypatch):
	result, pamh = auth_with_status(pam, monkeypatch, 99)
	assert result == FakePamh.PAM_SYSTEM_ERR


def test_pam_py_has_no_python3_only_syntax():
	"""pam-python은 python2.7로 실행된다: f-string, print(file=) 등을 쓰지 않았는지 간단 확인"""
	with open(os.path.join(SRC, "pam.py")) as f:
		source = f.read()
	for bad in ('f"', "f'", "file=", "nonlocal", "async ", "await "):
		assert bad not in source, bad
