import configparser

from i18n import _
import paths_factory

from gi.repository import Gtk as gtk
from gi.repository import GdkPixbuf as pixbuf
from gi.repository import GLib as glib

MAX_HEIGHT = 300
MAX_WIDTH = 300


def _camera_unavailable(self, path=None):
	"""Show that the camera cannot be used, instead of crashing.

	Updates the video tab labels so the user sees which device failed
	and that no preview is available.
	"""
	print(_("Camera unavailable"))
	if path:
		self.builder.get_object("videoid").set_text(path.split("/")[-1])
	self.builder.get_object("videores").set_text(_("Camera unavailable"))
	self.builder.get_object("videoresused").set_text(_("Camera unavailable"))


def on_page_switch(self, notebook, page, page_num):
	if page_num == 1:

		try:
			self.config = configparser.ConfigParser()
			self.config.read(paths_factory.config_file_path())
		except Exception:
			print(_("Can't open camera"))
			return

		try:
			path = self.config.get("video", "device_path")
		except Exception:
			print(_("Can't open camera"))
			return

		try:
			# if not self.cv2:
			import cv2
			self.cv2 = cv2
		except Exception:
			print(_("Can't import OpenCV2"))
			_camera_unavailable(self, path)
			return

		try:
			self.capture = cv2.VideoCapture(path)
		except Exception:
			print(_("Can't open camera"))
			self.capture = None
			_camera_unavailable(self, path)
			return

		if not self.capture.isOpened():
			print(_("Can't open camera"))
			self.capture.release()
			self.capture = None
			_camera_unavailable(self, path)
			return

		opencvbox = self.builder.get_object("opencvbox")

		# Give the video preview a black background
		css = gtk.CssProvider()
		css.load_from_data(b"* { background-color: black; }")
		opencvbox.get_style_context().add_provider(css, gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

		height = self.capture.get(self.cv2.CAP_PROP_FRAME_HEIGHT) or 1
		width = self.capture.get(self.cv2.CAP_PROP_FRAME_WIDTH) or 1

		self.scaling_factor = (MAX_HEIGHT / height) or 1

		if width * self.scaling_factor > MAX_WIDTH:
			self.scaling_factor = (MAX_WIDTH / width) or 1

		config_height = self.config.getfloat("video", "max_height", fallback=320.0)
		config_scaling = (config_height / height) or 1

		self.builder.get_object("videoid").set_text(path.split("/")[-1])
		self.builder.get_object("videores").set_text(str(int(width)) + "x" + str(int(height)))
		self.builder.get_object("videoresused").set_text(str(int(width * config_scaling)) + "x" + str(int(height * config_scaling)))
		self.builder.get_object("videorecorder").set_text(self.config.get("video", "recording_plugin", fallback=_("Unknown")))

		glib.timeout_add(10, self.capture_frame)

	elif self.capture is not None:
		self.capture.release()
		self.capture = None


def capture_frame(self):
	if self.capture is None:
		return

	ret, frame = self.capture.read()

	if not ret or frame is None:
		# The camera went away (unplugged, busy, ...): stop the preview
		# instead of resizing None and crashing the whole GUI.
		self.capture.release()
		self.capture = None
		_camera_unavailable(self)
		return

	frame = self.cv2.resize(frame, None, fx=self.scaling_factor, fy=self.scaling_factor, interpolation=self.cv2.INTER_AREA)

	retval, buffer = self.cv2.imencode(".png", frame)

	loader = pixbuf.PixbufLoader()
	loader.write(buffer)
	loader.close()
	buffer = loader.get_pixbuf()

	self.opencvimage.set_from_pixbuf(buffer)

	glib.timeout_add(20, self.capture_frame)
