import configparser
import math
import time

from i18n import _
import paths_factory

from gi.repository import Gtk as gtk
from gi.repository import GdkPixbuf as pixbuf
from gi.repository import GLib as glib

MAX_HEIGHT = 300
MAX_WIDTH = 300

# How often to run detection (every Nth frame)
DETECT_INTERVAL = 5
# How often to run encoding comparison (every Nth frame)
ENCODE_INTERVAL = 10


def on_page_switch(self, notebook, page, page_num):
	if page_num == 1:
		try:
			self.config = configparser.ConfigParser()
			self.config.read(paths_factory.config_file_path())
		except Exception:
			print(_("Can't open camera"))

		path = self.config.get("video", "device_path")

		try:
			# if not self.cv2:
			import cv2
			self.cv2 = cv2
		except Exception:
			print(_("Can't import OpenCV2"))

		try:
			self.capture = cv2.VideoCapture(path)
			if not self.capture.isOpened():
				self.capture = None
				self.builder.get_object("facelabel").set_text(_("Camera error"))
				self.builder.get_object("matchlabel").set_text(
					_("Could not open camera")
				)
				return
		except Exception:
			print(_("Can't open camera"))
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
		self.builder.get_object("videores").set_text(
			str(int(width)) + "x" + str(int(height))
		)
		self.builder.get_object("videoresused").set_text(
			str(int(width * config_scaling)) + "x" + str(int(height * config_scaling))
		)
		self.builder.get_object("videorecorder").set_text(
			self.config.get("video", "recording_plugin", fallback=_("Unknown"))
		)

		# Initialize face detection engine (the preview still works without it)
		try:
			from face_engine import FaceEngine
			self.face_engine = FaceEngine(
				paths_factory.config_file_path(),
				paths_factory.user_models_dir_path(),
				paths_factory.dlib_data_dir_path(),
			)
			# Don't load models yet — active_user may not be set.
			# Models will be loaded lazily in capture_frame on first valid frame.
			self._models_load_attempted = False
		except Exception as e:
			print(_("Face engine init failed: ") + str(e))
			self.face_engine = None
			self.builder.get_object("matchlabel").set_text(_("Face detection unavailable"))

		self.encoding_enabled = True
		self.frame_count = 0
		self.last_faces = []
		self.consecutive_failures = 0

		# Set up the Cairo overlay
		if not getattr(self, "_handlers_connected", False):
			self.builder.get_object("faceoverlay").connect("draw", self._draw_overlay)
			self.builder.get_object("encodingtoggle").connect(
				"state-set", self._on_encoding_toggle
			)
			self._handlers_connected = True

		# Set up the encoding toggle
		encodingtoggle = self.builder.get_object("encodingtoggle")
		encodingtoggle.set_active(True)

		# Extra rows in the info panel: who/which model matched
		if not getattr(self, "_model_panel", None):
			rec = self.builder.get_object("videorecorder")
			parent = rec.get_parent()
			hdr = gtk.Label()
			hdr.set_markup("<b>" + _("Matched model:") + "</b>")
			hdr.set_halign(gtk.Align.START)
			hdr.set_margin_top(10)
			val = gtk.Label(label="—")
			val.set_halign(gtk.Align.START)
			val.set_line_wrap(True)
			val.set_max_width_chars(28)
			hdr2 = gtk.Label()
			hdr2.set_markup("<b>" + _("Enrolled:") + "</b>")
			hdr2.set_halign(gtk.Align.START)
			hdr2.set_margin_top(10)
			val2 = gtk.Label(label="—")
			val2.set_halign(gtk.Align.START)
			val2.set_line_wrap(True)
			val2.set_max_width_chars(28)
			for w in (hdr, val, hdr2, val2):
				parent.pack_start(w, False, True, 0)
				w.show()
			self._model_panel = (val, val2)

		# Fixed-width status labels so changing text doesn't resize the window
		for lid, chars in (("facelabel", 10), ("matchlabel", 26), ("darkwarning", 11)):
			lbl = self.builder.get_object(lid)
			lbl.set_width_chars(chars)
			lbl.set_max_width_chars(chars)
			lbl.set_ellipsize(3)  # Pango.EllipsizeMode.END
			lbl.set_xalign(0)

		# Make the unlabeled controls self-explanatory
		bar = self.builder.get_object("brightnessbar")
		bar.set_tooltip_text(_("Lighting: full = well lit. Howdy skips frames that are too dark."))
		if not getattr(self, "_light_label", None):
			self._light_label = gtk.Label(label=_("Light:"))
			strip = self.builder.get_object("statusstrip")
			strip.pack_start(self._light_label, False, False, 0)
			strip.reorder_child(self._light_label, strip.get_children().index(bar))
			self._light_label.show()
		enc_label = self.builder.get_object("encodingtogglelabel")
		enc_label.set_text(_("Recognition:"))
		tip = _("On: work out WHO each face is (heavier). Off: only show where faces are.")
		enc_label.set_tooltip_text(tip)
		self.builder.get_object("encodingtoggle").set_tooltip_text(tip)

		# Set brightness bar range
		brightnessbar = self.builder.get_object("brightnessbar")
		brightnessbar.set_min_value(0)
		brightnessbar.set_max_value(100)
		brightnessbar.set_value(0)
		_stop_loop(self)
		self._capture_source = glib.timeout_add(20, self.capture_frame)

	else:
		_stop_loop(self)
		if self.capture is not None:
			self.capture.release()
			self.capture = None


def _stop_loop(self):
	"""Remove the capture timer if one is running (never more than one)."""
	src = getattr(self, "_capture_source", None)
	if src:
		glib.source_remove(src)
	self._capture_source = None


def _inherit(face, old_faces):
	"""Copy the last match result from the old face overlapping this one."""
	fx = (face.rect.left() + face.rect.right()) / 2
	fy = (face.rect.top() + face.rect.bottom()) / 2
	for o in old_faces:
		if o.best_distance is None:
			continue
		r = o.rect
		if r.left() <= fx <= r.right() and r.top() <= fy <= r.bottom():
			return face._replace(best_distance=o.best_distance, is_match=o.is_match,
								 identity=o.identity, model_label=o.model_label)
	return face


def _on_encoding_toggle(self, switch, state):
	"""Handle the encoding toggle switch."""
	self.encoding_enabled = state
	return False  # Allow the state change


def _hud_corner_brackets(cr, x, y, w, h, n):
	"""Draw four corner brackets of arm length n."""
	for (cx, cy, dx, dy) in ((x, y, 1, 1), (x + w, y, -1, 1),
							 (x, y + h, 1, -1), (x + w, y + h, -1, -1)):
		cr.move_to(cx + dx * n, cy)
		cr.line_to(cx, cy)
		cr.line_to(cx, cy + dy * n)
		cr.stroke()


def _draw_overlay(self, widget, cr):
	"""Sci-fi style HUD: scan line, smoothed corner brackets, readout tags."""
	img_w, img_h = getattr(self, "display_size", (0, 0))
	if not img_w:
		return False

	if widget.get_allocated_width() < 2 or widget.get_allocated_height() < 2:
		return False

	t = time.monotonic()
	off_x = max(0, (widget.get_allocated_width() - img_w) // 2)
	off_y = max(0, (widget.get_allocated_height() - img_h) // 2)

	CYAN = (0.0, 0.9, 1.0)
	GREEN = (0.15, 1.0, 0.55)
	RED = (1.0, 0.3, 0.25)

	# Sweeping scan line with a fading trail, clipped to the video
	cr.save()
	cr.rectangle(off_x, off_y, img_w, img_h)
	cr.clip()
	sy = off_y + ((t * 0.45) % 1.0) * img_h
	for i in range(14):
		cr.set_source_rgba(*CYAN, 0.28 * (1 - i / 14))
		cr.rectangle(off_x, sy - i * 2, img_w, 2)
		cr.fill()
	cr.restore()

	faces = self.last_faces
	if not faces:
		self._hud = []
		cr.select_font_face("monospace", 0, 1)
		cr.set_font_size(11)
		blink = 0.5 + 0.5 * math.sin(t * 4)
		cr.set_source_rgba(*CYAN, 0.4 + 0.6 * blink)
		cr.move_to(off_x + 8, off_y + img_h - 8)
		cr.show_text("SCANNING...")
		return False

	targets = None
	# Ease each box toward its latest detection so it glides, not jumps
	targets = []
	for face in faces:
		r = face.rect
		targets.append((
			off_x + r.left() * self.scaling_factor,
			off_y + r.top() * self.scaling_factor,
			(r.right() - r.left()) * self.scaling_factor,
			(r.bottom() - r.top()) * self.scaling_factor,
		))
	# Drop anything non-finite or degenerate (would make cairo/pixman complain)
	if not all(math.isfinite(v) for tg in targets for v in tg) or any(
		tg[2] < 1 or tg[3] < 1 for tg in targets
	):
		return False
	hud = getattr(self, "_hud", [])
	if len(hud) != len(targets):
		hud = list(targets)
	else:
		hud = [tuple(c + (g - c) * 0.35 for c, g in zip(cur, tgt))
			   for cur, tgt in zip(hud, targets)]
	self._hud = hud

	cr.select_font_face("monospace", 0, 1)
	cr.set_font_size(11)

	for i, (face, (x, y, w, h)) in enumerate(zip(faces, hud)):
		if face.best_distance is None:
			color, status = CYAN, "TRACKING"
		elif face.is_match:
			color, status = GREEN, "IDENTITY CONFIRMED"
		else:
			color, status = RED, "UNKNOWN SUBJECT"

		pad = 4 + 2 * math.sin(t * 5)  # gentle pulse
		x, y, w, h = x - pad, y - pad, w + 2 * pad, h + 2 * pad
		arm = min(w, h) * 0.28

		# Glow pass then crisp pass for the corner brackets
		cr.set_line_cap(1)
		cr.set_source_rgba(*color, 0.25)
		cr.set_line_width(6)
		_hud_corner_brackets(cr, x, y, w, h, arm)
		cr.set_source_rgba(*color, 1.0)
		cr.set_line_width(2)
		_hud_corner_brackets(cr, x, y, w, h, arm)

		# Faint full outline
		cr.set_source_rgba(*color, 0.25)
		cr.set_line_width(1)
		cr.rectangle(x, y, w, h)
		cr.stroke()

		# Centre crosshair
		mx, my = x + w / 2, y + h / 2
		cr.set_source_rgba(*color, 0.7)
		for ax, ay, bx, by in ((mx - 7, my, mx - 2, my), (mx + 2, my, mx + 7, my),
							   (mx, my - 7, mx, my - 2), (mx, my + 2, mx, my + 7)):
			cr.move_to(ax, ay)
			cr.line_to(bx, by)
		cr.stroke()

		# Facial landmark points, mapped through the smoothed box so they glide
		if face.landmarks:
			r = face.rect
			rw = max(1, r.right() - r.left())
			rh = max(1, r.bottom() - r.top())
			pts = []
			for (lx, ly) in face.landmarks:
				nx = (lx - r.left()) / rw
				ny = (ly - r.top()) / rh
				pts.append((x + pad + nx * (w - 2 * pad), y + pad + ny * (h - 2 * pad)))
			# Thin web between the points
			cr.set_source_rgba(*color, 0.35)
			cr.set_line_width(1)
			for a in range(len(pts)):
				for b in range(a + 1, len(pts)):
					cr.move_to(*pts[a])
					cr.line_to(*pts[b])
			cr.stroke()
			# Glowing dots
			for (px_, py_) in pts:
				cr.set_source_rgba(*color, 0.25)
				cr.arc(px_, py_, 5, 0, 2 * math.pi)
				cr.fill()
				cr.set_source_rgba(1, 1, 1, 0.95)
				cr.arc(px_, py_, 1.8, 0, 2 * math.pi)
				cr.fill()

		# Readout tag on a dark plate so it is legible on any background
		if face.identity:
			lines = ["%s  %s" % (face.identity.upper(), status)]
			if face.model_label:
				lines.append("MODEL %s" % face.model_label)
		else:
			# Number faces only when several are in frame at once
			who = "SUBJECT %02d" % (i + 1) if len(faces) > 1 else "SUBJECT"
			lines = ["%s  %s" % (who, status)]
		if face.best_distance is not None:
			lines.append("MATCH %d%%   DIST %.3f" % (
				self.face_engine.confidence(face.best_distance), face.best_distance))
		widths = [cr.text_extents(l).width for l in lines]
		plate_w = max(widths) + 14
		plate_h = 16 * len(lines) + 4
		px = max(off_x, min(x, off_x + img_w - plate_w))
		py = y - plate_h - 4
		if py < off_y:
			py = y + h + 4
		cr.set_source_rgba(0.02, 0.05, 0.08, 0.82)
		cr.rectangle(px, py, plate_w, plate_h)
		cr.fill()
		cr.set_source_rgba(*color, 1.0)
		cr.rectangle(px, py, 3, plate_h)  # accent bar
		cr.fill()
		for j, line in enumerate(lines):
			cr.move_to(px + 9, py + 15 + 16 * j)
			cr.show_text(line)

	return False


def capture_frame(self):
	"""Timer callback: True = keep running, False = stop."""
	if self.capture is None:
		self._capture_source = None
		return False

	ret, frame = self.capture.read()

	if not ret or frame is None:
		self.consecutive_failures += 1
		if self.consecutive_failures >= 10:
			self.builder.get_object("facelabel").set_text(_("Camera disconnected"))
			self.builder.get_object("matchlabel").set_text("")
			self._capture_source = None
			return False  # Stop the timer
		return True

	self.consecutive_failures = 0
	self.frame_count += 1

	# Lazy-load models on first valid frame (active_user may not have been set during on_page_switch)
	if self.face_engine is not None and not getattr(
		self, "_models_load_attempted", True
	):
		self._models_load_attempted = True
		user = getattr(self, "active_user", "")
		if user:
			self.face_engine.load_all_users()
			self.face_engine.load_models(user)

	# Fit the video to whatever space the window gives it (keeps aspect ratio)
	area = self.builder.get_object("videooverlay")
	aw, ah = area.get_allocated_width(), area.get_allocated_height()
	if aw > 50 and ah > 50:
		fh, fw = frame.shape[:2]
		fit = min(aw / fw, ah / fh)
		self.scaling_factor = max(0.2, min(fit, 3.0))

	# Resize for display
	display_frame = self.cv2.resize(
		frame,
		None,
		fx=self.scaling_factor,
		fy=self.scaling_factor,
		interpolation=self.cv2.INTER_AREA,
	)

	self.display_size = (display_frame.shape[1], display_frame.shape[0])

	# Convert to grayscale for detection/darkness
	gray = self.cv2.cvtColor(frame, self.cv2.COLOR_BGR2GRAY)

	# Run darkness analysis and face detection
	if self.face_engine is not None:
		darkness, is_too_dark = self.face_engine.compute_darkness(gray)

		# Update brightness bar (invert: high brightness = high bar value)
		brightnessbar = self.builder.get_object("brightnessbar")
		brightnessbar.set_value(100 - darkness)

		# Update dark warning
		darkwarning = self.builder.get_object("darkwarning")
		if is_too_dark:
			darkwarning.set_text(_("⚠ Too dark"))
		else:
			darkwarning.set_text("")

		# Run detection every DETECT_INTERVAL frames, encoding every ENCODE_INTERVAL frames
		do_detect = self.frame_count % DETECT_INTERVAL == 0
		do_encode = (
			do_detect
			and self.encoding_enabled
			and (self.frame_count % ENCODE_INTERVAL == 0)
		)
		if do_detect:
			try:
				new_faces = self.face_engine.detect_and_encode(
					frame, gray, do_encode=do_encode
				)
				if not do_encode and self.encoding_enabled:
					# Detection-only frame: keep the last known match result
					# for faces that are still there (matched by index)
					new_faces = [_inherit(f, self.last_faces) for f in new_faces]
				self.last_faces = new_faces
			except Exception:
				self.last_faces = []

		# Update status strip labels
		facelabel = self.builder.get_object("facelabel")
		facelabel.set_text(_("Faces: ") + str(len(self.last_faces)))

		# Info panel readout
		panel = getattr(self, "_model_panel", None)
		if panel:
			matched = [f for f in self.last_faces if f.identity]
			if matched:
				f = matched[0]
				panel[0].set_text("%s / %s\n%d%% (distance %.3f)" % (
					f.identity, f.model_label or "?",
					self.face_engine.confidence(f.best_distance), f.best_distance))
			else:
				panel[0].set_text("—")
			panel[1].set_text(
				"\n".join("%s (%d model%s)" % (u, n, "" if n == 1 else "s")
						  for u, n in self.face_engine.enrolled.items()) or "—"
			)

		matchlabel = self.builder.get_object("matchlabel")
		if len(self.last_faces) == 0:
			matchlabel.set_text(_("No face detected"))
		elif not self.encoding_enabled:
			matchlabel.set_text(_("Encoding disabled"))
		elif not self.face_engine.has_models():
			matchlabel.set_text(_("No models loaded"))
		else:
			parts = []
			for i, face in enumerate(self.last_faces):
				if face.best_distance is not None:
					symbol = "✓" if face.is_match else "✗"
					who = face.identity or "Unknown"
					parts.append("{} {}% {}".format(
						who, self.face_engine.confidence(face.best_distance), symbol))
				else:
					parts.append("Face {}".format(i + 1))
			matchlabel.set_text(" | ".join(parts))

	# Trigger overlay redraw
	faceoverlay = self.builder.get_object("faceoverlay")
	if faceoverlay is not None:
		faceoverlay.queue_draw()

	# Render video frame straight from raw RGB bytes
	rgb = self.cv2.cvtColor(display_frame, self.cv2.COLOR_BGR2RGB)
	h, w = rgb.shape[:2]
	self.opencvimage.set_from_pixbuf(
		pixbuf.Pixbuf.new_from_bytes(
			glib.Bytes.new(rgb.tobytes()), pixbuf.Colorspace.RGB, False, 8, w, h, w * 3
		)
	)

	return True
