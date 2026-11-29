import os
import subprocess
import sys
import time
import unittest
from configparser import ConfigParser
from contextlib import ExitStack
from pathlib import Path
from select import poll, POLLIN
from tempfile import TemporaryDirectory
from unittest.mock import Mock, call, patch

import cv2
import numpy as np

from recorders.ipu3_reader import frame_layout, IPU3Reader, unpack_frame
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
        reader = self.reader_for_process("import time; time.sleep(10)")
        start = time.monotonic()
        self.assertFalse(reader.grab())
        self.assertLess(time.monotonic() - start, 2)
        self.assertIsNone(reader.process)

    def test_preserves_camera_controls_by_default(self):
        reader = IPU3Reader.__new__(IPU3Reader)
        reader.use_strobe = False
        config = ConfigParser()
        config["video"] = {}
        with patch("recorders.ipu3_reader.command") as command:
            self.assertEqual(reader._requested_controls(config, "/dev/v4l-subdev6", False), ({}, {}))
            command.assert_not_called()

    def test_follows_the_enabled_sensor_link(self):
        reader = IPU3Reader.__new__(IPU3Reader)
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
        reader = IPU3Reader.__new__(IPU3Reader)
        reader.use_strobe = True
        config = ConfigParser()
        config["video"] = {}
        with patch("recorders.ipu3_reader.command", return_value=""):
            with self.assertRaisesRegex(RuntimeError, "strobe_output_enable"):
                reader._requested_controls(config, "/dev/v4l-subdev6", False)

    def test_opencv_manual_exposure_is_still_applied(self):
        config = ConfigParser()
        config["video"] = {"device_path": os.devnull, "exposure": "-5"}
        with patch("recorders.video_capture.cv2.VideoCapture", return_value=Mock()) as camera:
            capture = VideoCapture(config)
            capture.apply_exposure()
            camera.return_value.set.assert_any_call(cv2.CAP_PROP_AUTO_EXPOSURE, 1.0)
            camera.return_value.set.assert_any_call(cv2.CAP_PROP_EXPOSURE, -5.0)

    def test_captures_with_the_negotiated_profile_on_another_media_graph(self):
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
            samples = np.arange(106, dtype=np.uint16).reshape(2, 53) * 9
            payload = pack_rows(samples, 104) + bytes(16)
            popen = subprocess.Popen

            def start_stream(args, **kwargs):
                self.assertEqual(args, [*video, "--stream-mmap=4", "--stream-poll", "--stream-to=-"])
                program = f"import os; os.write(1, bytes.fromhex({payload.hex()!r}))"
                return popen([sys.executable, "-c", program], **kwargs)

            def device_path(value):
                return root if value == "/dev" else Path(value)

            with patch("recorders.ipu3_reader.Path", side_effect=device_path), \
                 patch("recorders.ipu3_reader.command", mock_command), \
                 patch("recorders.ipu3_reader.subprocess.Popen", side_effect=start_stream) as stream:
                if fail_exposure:
                    with self.assertRaisesRegex(RuntimeError, "could not set exposure"):
                        IPU3Reader(device, config)
                    stream.assert_not_called()
                else:
                    reader = IPU3Reader(device, config)
                    try:
                        ok, frame = reader.read()
                    finally:
                        reader.release()

            if not fail_exposure:
                self.assertTrue(ok)
                np.testing.assert_array_equal(frame, samples)
            self.assertEqual(mock_command.call_args_list[-len(restore):], [call(*command) for command in restore])

    def reader_for_process(self, program):
        reader = IPU3Reader.__new__(IPU3Reader)
        reader.width, reader.height, reader.stride, reader.length = 2, 1, 32, 32
        reader.frame_timeout = 0.5
        reader.use_strobe = False
        reader.cleanup = ExitStack()
        reader.process = subprocess.Popen(
            [sys.executable, "-c", program], stdout=subprocess.PIPE, bufsize=0,
        )
        reader.cleanup.callback(reader._stop_stream)
        self.addCleanup(reader.release)
        reader.poller = poll()
        reader.poller.register(reader.process.stdout, POLLIN)
        return reader


if __name__ == "__main__":
    unittest.main()
