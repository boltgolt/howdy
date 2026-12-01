"""Docker 이미지가 제대로 만들어졌는지 확인하는 기본 테스트 (웹캠 필요 없음).

3단계 이후 tests/test_challenge.py가 추가되면 같이 실행된다.
"""
import os

HOWDY = "/lib/security/howdy"


def test_python_packages_import():
    import cv2
    import dlib
    import numpy

    assert cv2.__version__
    assert dlib.__version__
    assert numpy.__version__


def test_dlib_models_exist():
    for name in (
        "dlib_face_recognition_resnet_model_v1.dat",
        "mmod_human_face_detector.dat",
        "shape_predictor_5_face_landmarks.dat",
        "shape_predictor_68_face_landmarks.dat",
    ):
        assert os.path.isfile(os.path.join(HOWDY, "dlib-data", name)), name


def test_68_point_model_loads():
    import dlib

    predictor = dlib.shape_predictor(
        os.path.join(HOWDY, "dlib-data", "shape_predictor_68_face_landmarks.dat")
    )
    assert predictor is not None


def test_howdy_installed():
    assert os.path.isfile(os.path.join(HOWDY, "compare.py"))
    assert os.path.isfile(os.path.join(HOWDY, "pam.py"))
    assert os.path.islink("/usr/local/bin/howdy")


def test_config_points_to_webcam():
    with open(os.path.join(HOWDY, "config.ini")) as f:
        assert "device_path = /dev/video0" in f.read()


def test_sudo_uses_howdy_pam():
    with open("/etc/pam.d/sudo") as f:
        assert "pam_python.so /lib/security/howdy/pam.py" in f.read()
