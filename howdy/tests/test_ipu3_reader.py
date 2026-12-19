import os
import subprocess
import sys
import time
import unittest
from configparser import ConfigParser
from contextlib import ExitStack
from pathlib import Path
from select import poll, POLLIN, select
from tempfile import TemporaryDirectory
from unittest.mock import Mock, call, patch

import cv2
import numpy as np

from recorders.ipu3_reader import force_emitter, frame_layout, IPU3Camera, IPU3Reader, unpack_frame
from recorders.video_capture import VideoCapture
from rotation import rotate_frame


def capture_format(fourcc="ip3y", stride=104, size=224, planes=1):
    return (
        f"Width/Height : 53/2\nPixel Format : '{fourcc}'\n"
        f"Number of planes : {planes}\nBytes per Line : {stride}\nSize Image : {size}\n"
    )


def pack_rows(rows, stride):
    payload = bytearray()
    for row in rows:
        for start in range(0, len(row), 25):
            block = row[start:start + 25]
            packed = sum(int(sample) << (10 * index) for index, sample in enumerate(block))
            payload.extend(packed.to_bytes(32, "little"))
        payload.extend(bytes([255]) * (stride - ((len(row) + 24) // 25) * 32))
    return payload


class IPU3ReaderTest(unittest.TestCase):
    def test_decodes_negotiated_layout_with_row_and_buffer_padding(self):
        width, height, stride, size = frame_layout(capture_format())
        self.assertEqual((width, height, stride, size), (53, 2, 104, 224))
        rows = (np.arange(width * height, dtype=np.uint16) * 127 % 1024).reshape(height, width)
        payload = pack_rows(rows, stride)
        payload.extend(bytes([255]) * (size - len(payload)))
        np.testing.assert_array_equal(unpack_frame(payload, width, height, stride), rows)

    def test_rejects_incompatible_capture_layouts(self):
        for fmt in (capture_format(fourcc="ip3G"), capture_format(planes=2),
                    capture_format(stride=95), capture_format(size=190)):
            with self.subTest(fmt=fmt), self.assertRaises(RuntimeError):
                frame_layout(fmt)

    def test_shared_rotation_leaves_dimensions_unchanged_at_180_degrees(self):
        frame = np.arange(6, dtype=np.uint8).reshape(2, 3)
        np.testing.assert_array_equal(rotate_frame(frame, 5, 1), frame[::-1, ::-1])
        self.assertIs(rotate_frame(frame, 0, 1), frame)
        np.testing.assert_array_equal(rotate_frame(frame, 3, 1), np.rot90(frame))

    def test_selects_brighter_strobe_frame(self):
        reader = self.reader_for_process("import os; os.write(1, bytes.fromhex(" +
                                         repr((pack_rows([[17, 11]], 32) +
                                               pack_rows([[510, 200]], 32)).hex()) + "))")
        reader.use_strobe = True
        ok, frame = reader.read()
        self.assertTrue(ok)
        np.testing.assert_array_equal(frame, [[510, 200]])

    def test_truncated_frame_closes_stream(self):
        reader = self.reader_for_process("print('partial frame')")
        self.assertEqual(reader.read(), (False, None))
        self.assertIsNone(reader.process)
        self.assertFalse(reader.grab())

    def test_frame_read_timeout_closes_stream(self):
        reader = self.reader_for_process("import sys; sys.stdin.buffer.read(1)")
        start = time.monotonic()
        self.assertFalse(reader.grab())
        self.assertLess(time.monotonic() - start, 2)
        self.assertIsNone(reader.process)

    def test_preserves_camera_controls_by_default(self):
        reader = IPU3Camera.__new__(IPU3Camera)
        config = ConfigParser()
        config["video"] = {}
        with patch("recorders.ipu3_reader.command") as command:
            self.assertEqual(reader._requested_controls(config, "/dev/v4l-subdev6", False), ({}, {}))
            command.assert_not_called()

    def test_follows_the_enabled_sensor_link(self):
        reader = IPU3Camera.__new__(IPU3Camera)
        reader.media = "/dev/media2"
        topology = """
- entity 32: ipu3-csi2 3 (2 pads, 3 links)
        pad0: Sink
                <- "mono sensor 3-0030":1 [ENABLED]
                <- "another sensor 3-0031":0 []
        pad1: Source
                -> "ipu3-cio2 3":0 [ENABLED,IMMUTABLE]
"""
        with patch("recorders.ipu3_reader.command", return_value=topology):
            self.assertEqual(reader._find_source("ipu3-csi2 3"), ("mono sensor 3-0030", "1", "ENABLED"))

    def test_strobe_requires_driver_support(self):
        reader = IPU3Camera.__new__(IPU3Camera)
        config = ConfigParser()
        config["video"] = {"force_emitter": "true"}
        with patch("recorders.ipu3_reader.command", return_value=""):
            with self.assertRaisesRegex(RuntimeError, "strobe_output_enable"):
                reader._requested_controls(config, "/dev/v4l-subdev6", False)

    def test_recognizes_earlier_rfc_option_names(self):
        camera = IPU3Camera.__new__(IPU3Camera)
        config = ConfigParser()
        config["video"] = {"ipu3_strobe": "true", "ipu3_gain": "41"}
        self.assertTrue(force_emitter(config))
        config["video"]["force_emitter"] = "false"
        self.assertFalse(force_emitter(config))
        output = ["analogue_gain 0x009e0903 (int)", "analogue_gain: 16"] * 2
        with patch("recorders.ipu3_reader.command", side_effect=output):
            self.assertEqual(camera._requested_controls(config, "/dev/v4l-subdev6", False)[0],
                             {"analogue_gain": 41})
            config["video"]["analogue_gain"] = "23"
            self.assertEqual(camera._requested_controls(config, "/dev/v4l-subdev6", False)[0],
                             {"analogue_gain": 23})

    def test_restores_camera_after_reader_is_killed(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            # A capture process that never writes a frame forces recovery to
            # depend on the control pipe, even when there is no broken stdout.
            capture = root / "v4l2-ctl"
            capture.write_text('#!/bin/sh\nprintf "%s\\n" "$$" > "$HOWDY_TEST_STREAM"\nexec sleep 30\n')
            capture.chmod(0o755)
            script = root / "camera.py"
            script.write_text("""\
import signal
import sys
from configparser import ConfigParser
from pathlib import Path
from unittest.mock import patch
from recorders import ipu3_reader

class Camera:
    def __init__(self, device, config, cleanup):
        self.device = device
        self.width, self.height, self.stride, self.length = 2, 1, 32, 32
        state = Path(device)
        state.write_text("streaming")
        cleanup.callback(state.write_text, "restored")

if sys.argv[1] == "reader":
    config = ConfigParser()
    config["video"] = {}
    with patch.object(ipu3_reader, "__file__", __file__):
        reader = ipu3_reader.IPU3Reader(sys.argv[2], config)
    print("ready", flush=True)
    signal.pause()
else:
    with patch.object(ipu3_reader, "IPU3Camera", Camera):
        ipu3_reader.run_camera(sys.argv[1])
""")
            stream = root / "stream"
            env = {**os.environ, "PATH": f"{root}:{os.environ['PATH']}", "HOWDY_TEST_STREAM": str(stream)}
            state = root / "state"
            with subprocess.Popen([sys.executable, str(script), "reader", str(state)],
                                  stdout=subprocess.PIPE, text=True, env=env) as client:
                try:
                    self.assertTrue(select([client.stdout], [], [], 8)[0])
                    self.assertEqual(client.stdout.readline(), "ready\n")
                    self.assertEqual(state.read_text(), "streaming")
                    deadline = time.monotonic() + 4
                    while (not stream.exists() or not stream.stat().st_size) and time.monotonic() < deadline:
                        time.sleep(0.01)
                    stream_pid = int(stream.read_text())
                finally:
                    client.kill()
                    client.wait(timeout=4)
                deadline = time.monotonic() + 4
                while state.read_text() != "restored" and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertEqual(state.read_text(), "restored")
                with self.assertRaises(ProcessLookupError):
                    os.kill(stream_pid, 0)

    def test_opencv_manual_exposure_is_still_applied(self):
        config = ConfigParser()
        config["video"] = {"device_path": os.devnull, "exposure": "-5"}
        with patch("recorders.video_capture.cv2.VideoCapture", return_value=Mock()) as camera:
            capture = VideoCapture(config)
            capture.apply_exposure()
            camera.return_value.set.assert_any_call(cv2.CAP_PROP_AUTO_EXPOSURE, 1.0)
            camera.return_value.set.assert_any_call(cv2.CAP_PROP_EXPOSURE, -5.0)

    def test_uses_the_negotiated_profile_on_another_media_graph(self):
        self.check_configured_camera(fail_exposure=False)

    def test_restores_camera_after_a_partial_configuration_failure(self):
        self.check_configured_camera(fail_exposure=True)

    def check_configured_camera(self, fail_exposure):
        config = ConfigParser()
        config["video"] = {"frame_width": "57", "frame_height": "2",
                           "device_fps": "60", "exposure": "200"}
        with TemporaryDirectory() as directory:
            root = Path(directory)
            media = root / "media2"
            device = root / "video19"
            media.touch()
            device.touch()
            sensor = "/dev/v4l-subdev9"
            source = '"mono sensor 3-0030":1'
            sink = '"ipu3-csi2 3":0'
            link = f"{source} -> {sink}"
            topology = f"""
- entity 11: ipu3-cio2 3 (1 pad, 1 link)
        device node name {device}
- entity 32: ipu3-csi2 3 (2 pads, 2 links)
        pad0: Sink
                <- {source} []
        pad1: Source
                -> "ipu3-cio2 3":0 [ENABLED,IMMUTABLE]
"""
            mc = ("media-ctl", "-d", media)
            video = ("v4l2-ctl", "-d", device)
            subdev = ("v4l2-ctl", "-d", sensor)
            restore = [
                (*video, "--set-fmt-video=width=50,height=2,pixelformat=ip3G"),
                (*mc, "--set-v4l2", f"{source}[fmt:Y10_1X10/50x2@1/30 field:none]"),
                (*subdev, "--set-ctrl=exposure=150"),
                (*mc, "--set-v4l2", f"{sink}[fmt:SGRBG10_1X10/50x2 field:none]"),
                (*mc, "--links", f"{link}[0]"),
            ]
            change_source = (*mc, "--set-v4l2", f"{source}[fmt:Y10_1X10/57x2@1/60 field:none]")
            change_exposure = (*subdev, "--set-ctrl=exposure=200")
            responses = {
                (*mc, "-p"): topology,
                (*mc, "-e", "mono sensor 3-0030"): sensor,
                (*mc, "--get-v4l2", sink): "[stream:0 fmt:SGRBG10_1X10/50x2 field:none]",
                (*subdev, "--list-ctrls"): "exposure 0x00980911 (int) : value=150",
                (*subdev, "--get-ctrl=exposure"): "exposure: 150",
                (*video, "--get-fmt-video"): "Width/Height : 50/2\nPixel Format : 'ip3G'",
                (*mc, "--links", f"{link}[1]"): "",
                change_source: "",
                (*mc, "--set-v4l2", f"{sink}[fmt:Y10_1X10/53x2 field:none]"): "",
                (*video, "--set-fmt-video=width=53,height=2,pixelformat=ip3y",
                 "--get-fmt-video"): capture_format(),
                change_exposure: "",
                **dict.fromkeys(restore, ""),
            }
            mock_command = Mock()

            def run_command(*args):
                if args == (*mc, "--get-v4l2", source):
                    if call(*change_source) in mock_command.call_args_list:
                        return "[stream:0 fmt:Y10_1X10/53x2@1/60 field:none]"
                    return "[stream:0 fmt:Y10_1X10/50x2@1/30 field:none]"
                if fail_exposure and args == change_exposure:
                    raise subprocess.CalledProcessError(1, args, output="could not set exposure")
                return responses[args]

            mock_command.side_effect = run_command
            def device_path(value):
                return root if value == "/dev" else Path(value)

            with patch("recorders.ipu3_reader.Path", side_effect=device_path), \
                 patch("recorders.ipu3_reader.command", mock_command):
                if fail_exposure:
                    with self.assertRaises(subprocess.CalledProcessError), ExitStack() as cleanup:
                        IPU3Camera(device, config, cleanup)
                else:
                    with ExitStack() as cleanup:
                        camera = IPU3Camera(device, config, cleanup)
                        self.assertEqual((camera.width, camera.height, camera.stride, camera.length),
                                         (53, 2, 104, 224))

            self.assertEqual(mock_command.call_args_list[-len(restore):], [call(*command) for command in restore])

    def reader_for_process(self, program):
        reader = IPU3Reader.__new__(IPU3Reader)
        reader.width, reader.height, reader.stride, reader.length = 2, 1, 32, 32
        reader.frame_timeout = 0.5
        reader.use_strobe = False
        reader.process = subprocess.Popen(
            [sys.executable, "-c", program], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, bufsize=0,
        )
        self.addCleanup(reader.release)
        reader.poller = poll()
        reader.poller.register(reader.process.stdout, POLLIN)
        return reader


if __name__ == "__main__":
    unittest.main()
