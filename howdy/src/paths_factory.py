from pathlib import PurePath
import grp
import os
import sys

import paths

models = [
    "shape_predictor_5_face_landmarks.dat",
    "mmod_human_face_detector.dat",
    "dlib_face_recognition_resnet_model_v1.dat",
]


def dlib_data_dir_path() -> str:
    return str(paths.dlib_data_dir)


def shape_predictor_5_face_landmarks_path() -> str:
    return str(paths.dlib_data_dir / models[0])


def mmod_human_face_detector_path() -> str:
    return str(paths.dlib_data_dir / models[1])


def dlib_face_recognition_resnet_model_v1_path() -> str:
    return str(paths.dlib_data_dir / models[2])


def user_model_path(user: str) -> str:
    return str(paths.user_models_dir / f"{user}.dat")


def config_file_path() -> str:
    return str(paths.config_dir / "config.ini")


def snapshots_dir_path() -> PurePath:
    return paths.log_path / "snapshots"


def snapshot_path(snapshot: str) -> str:
    return str(snapshots_dir_path() / snapshot)


def user_models_dir_path() -> PurePath:
    return paths.user_models_dir


def _models_dir_shared(dir_stat: os.stat_result) -> bool:
    """Whether a models directory opts into the group shape."""
    try:
        return grp.getgrgid(dir_stat.st_gid).gr_name == "howdy"
    except KeyError:
        return False


def restrict_model_file(enc_file: str) -> None:
    """Apply the models directory's permission shape to a model file.

    The default shape is owner-only: mode 0600. Where the models directory
    opts into sharing -- its group is named "howdy" -- the file takes that
    group and mode 0640 instead, so a PAM stack running in the owning
    user's context can read it. The directory's own mode still gates
    traversal, so a group-owned directory at mode 0700 grants no access
    by itself.
    """
    dir_stat = os.stat(os.path.dirname(enc_file))
    if _models_dir_shared(dir_stat):
        os.chown(enc_file, -1, dir_stat.st_gid)
        os.chmod(enc_file, 0o640)
    else:
        os.chmod(enc_file, 0o600)


def ensure_models_dir() -> None:
    """Create the models directory root-only unless it opts into sharing.

    A missing directory is created mode 0700. An existing directory whose
    group is not "howdy" is set to 0700; a directory in the group shape
    keeps whatever mode the admin gave it.
    """
    models_dir = user_models_dir_path()
    if not os.path.exists(models_dir):
        os.makedirs(models_dir, mode=0o700)
        return
    if not _models_dir_shared(os.stat(models_dir)):
        os.chmod(models_dir, 0o700)


def restrict_existing_model_files() -> None:
    """Apply the permission shape to model files already on disk.

    Newly written files get their shape at write time; this repairs files
    written before the shape existed. A file that cannot be set is warned
    about and skipped instead of aborting the whole pass.
    """
    models_dir = user_models_dir_path()
    for name in sorted(os.listdir(models_dir)):
        if not name.endswith(".dat"):
            continue
        try:
            restrict_model_file(str(models_dir / name))
        except OSError as err:
            print(f"Warning: could not set permissions on {name}: {err}",
                  file=sys.stderr)


def logo_path() -> str:
    return str(paths.data_dir / "logo.png")
