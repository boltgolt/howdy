# Direct V4L2 mmap camera reader using Python's stdlib and Howdy's v4l2 bindings.
# Avoids OpenCV's slow VideoCapture probe/setup path on standard IR cameras while
# supporting common raw monochrome, YUV, RGB, and MJPEG pixel formats.

import ctypes
import errno
import fcntl
import mmap
import os
import select
import time

import cv2
import numpy as np

from recorders import v4l2

V4L2_PIX_FMT_Y12 = v4l2.v4l2_fourcc("Y", "1", "2", " ")

RAW16_FORMATS = (
	v4l2.V4L2_PIX_FMT_Y10,
	V4L2_PIX_FMT_Y12,
	v4l2.V4L2_PIX_FMT_Y16,
)


def decode_frame(raw, width, height, bytesperline, pixelformat):
	"""Decode a raw V4L2 buffer into a NumPy image matching OpenCV's output."""
	if width <= 0 or height <= 0 or not raw:
		return None

	if pixelformat in (v4l2.V4L2_PIX_FMT_MJPEG, v4l2.V4L2_PIX_FMT_JPEG):
		buf = np.frombuffer(raw, dtype=np.uint8)
		return cv2.imdecode(buf, cv2.IMREAD_COLOR)

	if pixelformat == v4l2.V4L2_PIX_FMT_GREY:
		stride = max(bytesperline, width)
		if len(raw) < stride * height:
			return None
		rows = np.frombuffer(raw[:stride * height], dtype=np.uint8).reshape((height, stride))
		return rows[:, :width].copy()

	if pixelformat in RAW16_FORMATS:
		stride = max(bytesperline, width * 2)
		if len(raw) < stride * height:
			return None
		rows = np.frombuffer(raw[:stride * height], dtype=np.uint8).reshape((height, stride))
		packed = np.ascontiguousarray(rows[:, :width * 2])
		return packed.view(np.uint16).reshape((height, width)).copy()

	if pixelformat in (v4l2.V4L2_PIX_FMT_YUYV, v4l2.V4L2_PIX_FMT_UYVY):
		stride = max(bytesperline, width * 2)
		if len(raw) < stride * height:
			return None
		rows = np.frombuffer(raw[:stride * height], dtype=np.uint8).reshape((height, stride))
		yuv = np.ascontiguousarray(rows[:, :width * 2]).reshape((height, width, 2))
		code = (
			cv2.COLOR_YUV2BGR_YUYV
			if pixelformat == v4l2.V4L2_PIX_FMT_YUYV
			else cv2.COLOR_YUV2BGR_UYVY
		)
		return cv2.cvtColor(yuv, code)

	if pixelformat == v4l2.V4L2_PIX_FMT_NV12:
		stride = max(bytesperline, width)
		total_rows = height * 3 // 2
		if len(raw) < stride * total_rows:
			return None
		rows = np.frombuffer(raw[:stride * total_rows], dtype=np.uint8).reshape((total_rows, stride))
		nv12 = np.ascontiguousarray(rows[:, :width])
		return cv2.cvtColor(nv12, cv2.COLOR_YUV2BGR_NV12)

	if pixelformat in (v4l2.V4L2_PIX_FMT_BGR24, v4l2.V4L2_PIX_FMT_RGB24):
		stride = max(bytesperline, width * 3)
		if len(raw) < stride * height:
			return None
		rows = np.frombuffer(raw[:stride * height], dtype=np.uint8).reshape((height, stride))
		img = np.ascontiguousarray(rows[:, :width * 3]).reshape((height, width, 3))
		if pixelformat == v4l2.V4L2_PIX_FMT_RGB24:
			return cv2.cvtColor(img, cv2.COLOR_RGB2BGR)
		return img.copy()

	return None


class v4l2_reader:
	"""OpenCV VideoCapture-compatible reader backed directly by Linux V4L2 mmap."""

	def __init__(self, device_path, timeout=4.0, buffer_count=4):
		self._device_path = device_path
		self._timeout = max(float(timeout), 0.5)
		self._buffer_count = max(int(buffer_count), 2)
		self._fd = -1
		self._buffers = []
		self._streaming = False

		self._width = 0
		self._height = 0
		self._bytesperline = 0
		self._pixelformat = 0
		self._fps = 0.0

		self._requested_width = None
		self._requested_height = None
		self._requested_fourcc = None
		self._requested_fps = None

		self._fd = os.open(device_path, os.O_RDWR | os.O_NONBLOCK)
		try:
			self._read_format()
		except OSError:
			self.release()
			raise

	def __del__(self):
		self.release()

	def _read_format(self):
		fmt = v4l2.v4l2_format()
		fmt.type = v4l2.V4L2_BUF_TYPE_VIDEO_CAPTURE
		fcntl.ioctl(self._fd, v4l2.VIDIOC_G_FMT, fmt)
		self._width = int(fmt.fmt.pix.width)
		self._height = int(fmt.fmt.pix.height)
		self._bytesperline = int(fmt.fmt.pix.bytesperline)
		self._pixelformat = int(fmt.fmt.pix.pixelformat)

	def _apply_format(self):
		# Only call VIDIOC_S_FMT when the caller asked for something that differs
		# from the device's current format, avoiding unnecessary sensor resets.
		fmt = v4l2.v4l2_format()
		fmt.type = v4l2.V4L2_BUF_TYPE_VIDEO_CAPTURE
		fcntl.ioctl(self._fd, v4l2.VIDIOC_G_FMT, fmt)

		changed = False
		if self._requested_width is not None and fmt.fmt.pix.width != self._requested_width:
			fmt.fmt.pix.width = self._requested_width
			changed = True
		if self._requested_height is not None and fmt.fmt.pix.height != self._requested_height:
			fmt.fmt.pix.height = self._requested_height
			changed = True
		if self._requested_fourcc is not None and fmt.fmt.pix.pixelformat != self._requested_fourcc:
			fmt.fmt.pix.pixelformat = self._requested_fourcc
			changed = True

		if changed:
			fcntl.ioctl(self._fd, v4l2.VIDIOC_S_FMT, fmt)

		self._width = int(fmt.fmt.pix.width)
		self._height = int(fmt.fmt.pix.height)
		self._bytesperline = int(fmt.fmt.pix.bytesperline)
		self._pixelformat = int(fmt.fmt.pix.pixelformat)

	def _apply_fps(self):
		if self._requested_fps is None or self._requested_fps <= 0:
			return
		parm = v4l2.v4l2_streamparm()
		parm.type = v4l2.V4L2_BUF_TYPE_VIDEO_CAPTURE
		try:
			fcntl.ioctl(self._fd, v4l2.VIDIOC_G_PARM, parm)
			parm.parm.capture.timeperframe.numerator = 1
			parm.parm.capture.timeperframe.denominator = int(round(self._requested_fps))
			fcntl.ioctl(self._fd, v4l2.VIDIOC_S_PARM, parm)
			num = parm.parm.capture.timeperframe.numerator
			den = parm.parm.capture.timeperframe.denominator
			if num > 0 and den > 0:
				self._fps = float(den) / float(num)
		except OSError:
			pass

	def _set_control(self, ctrl_id, value):
		if self._fd < 0:
			return False
		ctrl = v4l2.v4l2_control()
		ctrl.id = ctrl_id
		ctrl.value = int(value)
		try:
			fcntl.ioctl(self._fd, v4l2.VIDIOC_S_CTRL, ctrl)
			return True
		except OSError:
			return False

	def _start_streaming(self):
		if self._streaming:
			return True
		if self._fd < 0:
			return False

		try:
			self._apply_format()
			self._apply_fps()

			req = v4l2.v4l2_requestbuffers()
			req.count = self._buffer_count
			req.type = v4l2.V4L2_BUF_TYPE_VIDEO_CAPTURE
			req.memory = v4l2.V4L2_MEMORY_MMAP
			fcntl.ioctl(self._fd, v4l2.VIDIOC_REQBUFS, req)
			if req.count < 1:
				return False

			for i in range(req.count):
				buf = v4l2.v4l2_buffer()
				buf.type = v4l2.V4L2_BUF_TYPE_VIDEO_CAPTURE
				buf.memory = v4l2.V4L2_MEMORY_MMAP
				buf.index = i
				fcntl.ioctl(self._fd, v4l2.VIDIOC_QUERYBUF, buf)
				mapping = mmap.mmap(
					self._fd,
					buf.length,
					mmap.PROT_READ | mmap.PROT_WRITE,
					mmap.MAP_SHARED,
					offset=buf.m.offset,
				)
				self._buffers.append((buf, mapping))
				fcntl.ioctl(self._fd, v4l2.VIDIOC_QBUF, buf)

			btype = ctypes.c_int(v4l2.V4L2_BUF_TYPE_VIDEO_CAPTURE)
			fcntl.ioctl(self._fd, v4l2.VIDIOC_STREAMON, btype)
			self._streaming = True
			return True
		except OSError:
			self._stop_streaming()
			return False

	def _stop_streaming(self):
		if self._streaming and self._fd >= 0:
			btype = ctypes.c_int(v4l2.V4L2_BUF_TYPE_VIDEO_CAPTURE)
			try:
				fcntl.ioctl(self._fd, v4l2.VIDIOC_STREAMOFF, btype)
			except OSError:
				pass
		self._streaming = False

		for _, mapping in self._buffers:
			try:
				mapping.close()
			except OSError:
				pass
		self._buffers = []

	def set(self, prop, value):
		if prop == cv2.CAP_PROP_FRAME_WIDTH:
			self._requested_width = int(value)
			return True
		if prop == cv2.CAP_PROP_FRAME_HEIGHT:
			self._requested_height = int(value)
			return True
		if prop == cv2.CAP_PROP_FOURCC:
			self._requested_fourcc = int(value) & 0xFFFFFFFF
			return True
		if prop == cv2.CAP_PROP_FPS:
			self._requested_fps = float(value)
			return True
		if prop == cv2.CAP_PROP_AUTO_EXPOSURE:
			return self._set_control(v4l2.V4L2_CID_EXPOSURE_AUTO, int(value))
		if prop == cv2.CAP_PROP_EXPOSURE:
			if self._set_control(v4l2.V4L2_CID_EXPOSURE_ABSOLUTE, int(value)):
				return True
			return self._set_control(v4l2.V4L2_CID_EXPOSURE, int(value))
		return False

	def get(self, prop):
		if prop == cv2.CAP_PROP_FRAME_WIDTH:
			return float(self._requested_width if (not self._streaming and self._requested_width) else self._width)
		if prop == cv2.CAP_PROP_FRAME_HEIGHT:
			return float(self._requested_height if (not self._streaming and self._requested_height) else self._height)
		if prop == cv2.CAP_PROP_FOURCC:
			return float(self._pixelformat)
		if prop == cv2.CAP_PROP_FPS:
			return float(self._fps)
		return 0.0

	def grab(self):
		# Start V4L2 streaming immediately so the IR emitter warms up while
		# compare.py finishes loading dlib models, without discarding frame 1.
		return self._start_streaming()

	def read(self):
		if not self._start_streaming():
			return False, None

		deadline = time.monotonic() + self._timeout
		while True:
			remaining = deadline - time.monotonic()
			if remaining <= 0:
				return False, None

			try:
				ready, _, _ = select.select([self._fd], [], [], remaining)
			except InterruptedError:
				continue
			except OSError:
				return False, None

			if not ready:
				return False, None

			buf = v4l2.v4l2_buffer()
			buf.type = v4l2.V4L2_BUF_TYPE_VIDEO_CAPTURE
			buf.memory = v4l2.V4L2_MEMORY_MMAP
			try:
				fcntl.ioctl(self._fd, v4l2.VIDIOC_DQBUF, buf)
			except OSError as exc:
				if exc.errno in (errno.EAGAIN, errno.EINTR):
					continue
				return False, None

			try:
				if buf.index >= len(self._buffers):
					return False, None
				raw = self._buffers[buf.index][1][:buf.bytesused]
				frame = decode_frame(
					raw,
					self._width,
					self._height,
					self._bytesperline,
					self._pixelformat,
				)
			finally:
				try:
					fcntl.ioctl(self._fd, v4l2.VIDIOC_QBUF, buf)
				except OSError:
					pass

			if frame is None:
				return False, None
			return True, frame

	def release(self):
		self._stop_streaming()
		if getattr(self, "_fd", -1) >= 0:
			try:
				os.close(self._fd)
			except OSError:
				pass
			self._fd = -1
