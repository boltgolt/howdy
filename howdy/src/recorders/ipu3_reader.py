import atexit
from configparser import ConfigParser
from contextlib import ExitStack
import fcntl
import json
import os
from pathlib import Path
import re
from select import poll, POLLIN
import signal
import subprocess
import sys
import time

import cv2
import numpy as np


# IPU3 packs 25 little-endian 10-bit samples into each 32-byte group.
PIXELS_PER_GROUP = 25
BYTES_PER_GROUP = 32
BYTE_OFFSETS, BIT_SHIFTS = divmod(np.arange(PIXELS_PER_GROUP, dtype=np.uint16) * 10, 8)

ENTITY = re.compile(r'^- entity \d+: ([^\n]+?) \([^\n]*\)\n(.*?)(?=^- entity |\Z)', re.M | re.S)
SENSOR_LINK = re.compile(r'<- "([^"]+)":(\d+) \[([^\]]*)\]')
PAD_FORMAT = re.compile(r"\[(?:stream:\s*0\s+)?(fmt:[^\n\]]+)")
MEDIA_SIZE = re.compile(r"^fmt:Y10_1X10/(\d+)x(\d+)")


def command(*args):
	return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT,
	                               timeout=3, env={**os.environ, "LC_ALL": "C"})


def video_format(output):
	size = re.search(r"Width/Height\s*:\s*(\d+)\s*/\s*(\d+)", output)
	fourcc = re.search(r"Pixel Format\s*:\s*'([^']+)'", output)
	if not size or not fourcc:
		raise RuntimeError("Could not read the CIO2 capture format")
	return int(size[1]), int(size[2]), fourcc[1]


def frame_layout(output):
	width, height, fourcc = video_format(output)
	stride = re.search(r"Bytes per Line\s*:\s*(\d+)", output)
	length = re.search(r"Size Image\s*:\s*(\d+)", output)
	planes = re.search(r"Number of planes\s*:\s*(\d+)", output)
	if fourcc != "ip3y" or not stride or not length or not planes or planes[1] != "1":
		raise RuntimeError("CIO2 did not negotiate single-plane packed IPU3 Y10 (ip3y)")
	stride, length = int(stride[1]), int(length[1])
	packed_width = ((width + PIXELS_PER_GROUP - 1) // PIXELS_PER_GROUP) * BYTES_PER_GROUP
	if not width or not height or stride < packed_width or length < height * stride:
		raise RuntimeError("CIO2 reported an invalid IPU3 frame layout")
	return width, height, stride, length


def unpack_frame(payload, width, height, stride):
	# Slice each row separately so stride and image padding stay out of the pixels.
	groups = (width + PIXELS_PER_GROUP - 1) // PIXELS_PER_GROUP
	rows = np.frombuffer(payload, dtype=np.uint8, count=height * stride).reshape(height, stride)
	packed = rows[:, :groups * BYTES_PER_GROUP].reshape(height, groups, BYTES_PER_GROUP)
	pairs = packed[..., BYTE_OFFSETS].astype(np.uint16)
	pairs |= packed[..., BYTE_OFFSETS + 1].astype(np.uint16) << 8
	return ((pairs >> BIT_SHIFTS) & 1023).reshape(height, -1)[:, :width]


class IPU3Camera:
	"""Configure and restore a CIO2 camera in the process that owns its lock."""

	def __init__(self, device, config, cleanup):
		self.device = Path(device).resolve(strict=True)
		self.cleanup = cleanup
		self._configure(config)

	def _find_media_device(self):
		for media in sorted(Path("/dev").glob("media[0-9]*")):
			try:
				topology = command("media-ctl", "-d", media, "-p")
			except subprocess.CalledProcessError:
				# Other cameras may be inaccessible to the current user.
				continue
			for name, details in ENTITY.findall(topology):
				node = re.search(r"device node name (\S+)", details)
				capture = re.fullmatch(r"ipu3-cio2 (\d+)", name)
				if capture and node and node[1] == str(self.device):
					return media, f"ipu3-csi2 {capture[1]}"
		raise RuntimeError(f"No IPU3 CIO2 media device found for {self.device}")

	def _pad_format(self, pad):
		output = command("media-ctl", "-d", self.media, "--get-v4l2", pad)
		match = PAD_FORMAT.search(output)
		if not match:
			raise RuntimeError(f"Could not read the media bus format for {pad}")
		return match[1].strip()

	def _restore(self, *args):
		try:
			command(*args)
		except (OSError, subprocess.SubprocessError) as error:
			print(f"Could not restore IPU3 camera settings: {error}", file=sys.stderr)

	def _find_source(self, receiver):
		topology = command("media-ctl", "-d", self.media, "-p")
		entities = dict(ENTITY.findall(topology))
		sink_details = re.search(r"^\s*pad0: Sink[^\n]*\n(.*?)(?=^\s*pad\d+:|\Z)",
		                         entities.get(receiver, ""), re.M | re.S)
		links = SENSOR_LINK.findall(sink_details[1]) if sink_details else []
		active_links = [link for link in links if "ENABLED" in link[2].split(",")]
		candidates = active_links or links
		if len(candidates) != 1:
			raise RuntimeError(f"Expected one camera source linked to {receiver}")
		return candidates[0]

	def _requested_controls(self, config, sensor, change_profile):
		# Keep the option used by the earlier RFC working in existing configs.
		gain_option = "analogue_gain" if config.has_option("video", "analogue_gain") else "ipu3_gain"
		controls = {
			name: value for name, value in (
				("exposure", config.getint("video", "exposure", fallback=-1)),
				("analogue_gain", config.getint("video", gain_option, fallback=-1)),
			) if value != -1
		}
		if force_emitter(config):
			controls["strobe_output_enable"] = 1

		if not change_profile and not controls:
			return controls, {}
		listed = command("v4l2-ctl", "-d", sensor, "--list-ctrls")
		available = set(re.findall(r"^\s*(\w+)\s+0x[\da-f]+\s+", listed, re.M))
		missing = controls.keys() - available
		if missing:
			raise RuntimeError(f"IPU3 camera does not expose these controls: {', '.join(sorted(missing))}")
		names = set(controls)
		# Profile changes can reset controls on sensors such as the OV7251.
		if change_profile:
			names.update(available & {"exposure", "analogue_gain", "vertical_blanking"})
		if not names:
			return controls, {}
		result = command("v4l2-ctl", "-d", sensor, "--get-ctrl=" + ",".join(sorted(names)))
		previous = dict(re.findall(r"^(\w+):\s*(-?\d+)", result, re.M))
		if previous.keys() != names:
			raise RuntimeError("Could not read the IPU3 camera controls")
		return controls, previous

	def _configure(self, config):
		fourcc = config.get("video", "pixel_format", fallback="").strip()
		if fourcc not in ("", "ip3y"):
			raise RuntimeError("The IPU3 recorder requires pixel_format=ip3y or an empty pixel_format")

		self.media, receiver = self._find_media_device()
		media_fd = self.cleanup.enter_context(self.media.open("rb+", buffering=0))
		# Use the same POSIX media-device lock as libcamera.
		fcntl.lockf(media_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

		sink = f'"{receiver}":0'
		name, pad_number, flags = self._find_source(receiver)
		source = f'"{name}":{pad_number}'
		sensor = command("media-ctl", "-d", self.media, "-e", name).strip()

		original_source = self._pad_format(source)
		size = MEDIA_SIZE.match(original_source)
		if not size:
			raise RuntimeError(f"IPU3 camera source {source} must use the Y10_1X10 media bus format")
		width, height = int(size[1]), int(size[2])
		requested_width = config.getint("video", "frame_width", fallback=-1)
		requested_height = config.getint("video", "frame_height", fallback=-1)
		requested_size = (width if requested_width == -1 else requested_width,
						  height if requested_height == -1 else requested_height)
		if min(requested_size) <= 0:
			raise RuntimeError("IPU3 frame_width and frame_height must be positive or -1")
		fps = config.getint("video", "device_fps", fallback=-1)

		if fps > 0 and not re.search(r"@\d+/\d+", original_source):
			raise RuntimeError("IPU3 camera does not report a frame interval")

		change_profile = requested_size != (width, height) or fps > 0
		controls, saved_controls = self._requested_controls(config, sensor, change_profile)

		original_sink = self._pad_format(sink)
		original_capture = video_format(command("v4l2-ctl", "-d", self.device, "--get-fmt-video"))
		if "ENABLED" not in flags.split(","):
			link = f"{source} -> {sink}"
			self.cleanup.callback(self._restore, "media-ctl", "-d", self.media, "--links", f"{link}[0]")
			command("media-ctl", "-d", self.media, "--links", f"{link}[1]")
		# ExitStack restores the capture format first. Restore the sensor mode
		# before its controls, since a mode change can reset their values.
		self.cleanup.callback(self._restore, "media-ctl", "-d", self.media, "--set-v4l2",
		                      f"{sink}[{original_sink}]")
		if saved_controls:
			self.cleanup.callback(self._restore, "v4l2-ctl", "-d", sensor,
			                      "--set-ctrl=" + ",".join(f"{name}={value}" for name, value in saved_controls.items()))

		if change_profile:
			self.cleanup.callback(self._restore, "media-ctl", "-d", self.media, "--set-v4l2",
			                      f"{source}[{original_source}]")
			requested_format = MEDIA_SIZE.sub(f"fmt:Y10_1X10/{requested_size[0]}x{requested_size[1]}", original_source)
			if fps > 0:
				requested_format = re.sub(r"@\d+/\d+", f"@1/{fps}", requested_format)
			command("media-ctl", "-d", self.media, "--set-v4l2", f"{source}[{requested_format}]")
			size = MEDIA_SIZE.match(self._pad_format(source))
			if not size:
				raise RuntimeError("IPU3 camera did not negotiate the Y10_1X10 media bus format")
			width, height = int(size[1]), int(size[2])

		command("media-ctl", "-d", self.media, "--set-v4l2", f"{sink}[fmt:Y10_1X10/{width}x{height} field:none]")
		self.cleanup.callback(self._restore, "v4l2-ctl", "-d", self.device,
		                      "--set-fmt-video=width={},height={},pixelformat={}".format(*original_capture))
		active = command("v4l2-ctl", "-d", self.device,
		                 f"--set-fmt-video=width={width},height={height},pixelformat=ip3y", "--get-fmt-video")
		self.width, self.height, self.stride, self.length = frame_layout(active)
		if (self.width, self.height) != (width, height):
			raise RuntimeError("CIO2 capture dimensions do not match the sensor format")
		if controls:
			command("v4l2-ctl", "-d", sensor,
			        "--set-ctrl=" + ",".join(f"{name}={value}" for name, value in controls.items()))


def force_emitter(config):
	option = "force_emitter" if config.has_option("video", "force_emitter") else "ipu3_strobe"
	return config.getboolean("video", option, fallback=False)


def stop_process(process):
	if process.poll() is None:
		process.terminate()
		try:
			process.wait(timeout=1)
		except subprocess.TimeoutExpired:
			process.kill()
			process.wait()


def run_camera(device):
	# The worker owns both the camera settings and the lock. Only the reader
	# holds the write end of stdin, so even SIGKILL of Howdy lets us clean up.
	def stop_camera(signum, _frame):
		sys.exit(128 + signum)

	signal.signal(signal.SIGINT, stop_camera)
	signal.signal(signal.SIGTERM, stop_camera)
	options = sys.stdin.buffer.readline()
	if not options:
		return
	config = ConfigParser(interpolation=None)
	config.read_dict({"video": json.loads(options)})
	with ExitStack() as cleanup:
		try:
			camera = IPU3Camera(device, config, cleanup)
		except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
			detail = str(error)
			if isinstance(error, subprocess.CalledProcessError) and error.output:
				detail = error.output.strip()
			elif isinstance(error, FileNotFoundError) and error.filename in ("media-ctl", "v4l2-ctl"):
				detail = f"Missing {error.filename} from v4l-utils"
			print(json.dumps({"error": detail}), flush=True)
			return

		# Send the negotiated layout before v4l2-ctl starts writing raw frames
		# to the same pipe. Let the reader see EOF if the capture process exits.
		print(json.dumps({"layout": [camera.width, camera.height, camera.stride, camera.length]}), flush=True)
		stream = subprocess.Popen(
			["v4l2-ctl", "-d", camera.device, "--stream-mmap=4", "--stream-poll", "--stream-to=-"],
			stdin=subprocess.DEVNULL,
		)
		cleanup.callback(stop_process, stream)
		os.close(sys.stdout.fileno())
		sys.stdin.buffer.read(1)


class IPU3Reader:
	"""Read packed monochrome frames from an Intel IPU3 CIO2 capture node."""

	def __init__(self, device, config):
		self.use_strobe = force_emitter(config)
		self.frame_timeout = max(config.getint("video", "timeout", fallback=4), 1)
		self.process = subprocess.Popen(
			[sys.executable, __file__, str(device)], stdin=subprocess.PIPE,
			stdout=subprocess.PIPE,
		)
		try:
			self.poller = poll()
			self.poller.register(self.process.stdout, POLLIN)
			self.process.stdin.write(json.dumps(dict(config["video"])).encode() + b"\n")
			self.process.stdin.flush()
			# Use a separate deadline for negotiation, which requires several ioctls.
			deadline = time.monotonic() + 8
			header = bytearray()
			while len(header) < 4096:
				char = self._read_bytes(1, deadline)
				if char == b"\n":
					break
				if not char:
					raise RuntimeError("IPU3 camera setup did not complete")
				header.extend(char)
			else:
				raise RuntimeError("IPU3 camera returned an invalid frame layout")
			reply = json.loads(header)
			if "error" in reply:
				raise RuntimeError(reply["error"])
			self.width, self.height, self.stride, self.length = reply["layout"]
		except BaseException:
			self.release()
			raise
		atexit.register(self.release)

	def _read_bytes(self, size, deadline):
		remaining = deadline - time.monotonic()
		if remaining <= 0 or not self.poller.poll(max(1, int(remaining * 1000))):
			return b""
		return os.read(self.process.stdout.fileno(), size)

	def _read_payload(self, deadline):
		if self.process is None:
			return None
		payload = bytearray()
		while len(payload) < self.length:
			chunk = self._read_bytes(self.length - len(payload), deadline)
			if not chunk:
				# Stop on a short read. A new read could mistake the
				# remaining bytes for the beginning of the next frame.
				self.release()
				return None
			payload.extend(chunk)
		return payload

	def grab(self):
		return self._read_payload(time.monotonic() + self.frame_timeout) is not None

	def read(self):
		deadline = time.monotonic() + self.frame_timeout
		payload = self._read_payload(deadline)
		if payload is None:
			return False, None
		samples = unpack_frame(payload, self.width, self.height, self.stride)
		if self.use_strobe:
			# A pulsed emitter can leave every other frame unlit. Sample
			# both frames to select the brighter one without scanning every pixel.
			payload = self._read_payload(deadline)
			if payload is None:
				return False, None
			other = unpack_frame(payload, self.width, self.height, self.stride)
			if other[::8, ::8].mean() > samples[::8, ::8].mean():
				samples = other
		return True, samples

	def get(self, prop):
		return {cv2.CAP_PROP_FRAME_HEIGHT: self.height, cv2.CAP_PROP_FRAME_WIDTH: self.width}.get(prop, 0)

	def release(self):
		atexit.unregister(self.release)
		process, self.process = self.process, None
		if process is None:
			return
		# Closing the control pipe also works if the worker is out of frames.
		try:
			process.stdin.close()
		except BrokenPipeError:
			pass
		process.stdout.close()
		try:
			process.wait(timeout=8)
		except subprocess.TimeoutExpired:
			stop_process(process)


if __name__ == "__main__":
	try:
		run_camera(sys.argv[1])
	except BrokenPipeError:
		# The reader can exit during setup, before it receives the layout.
		pass
