# Shows a floating window when authenticating
import cairo
import gi
import signal
import sys
import paths_factory
import os

from i18n import _

# Prefer X11, as Wayland does not allow windows to position themselves
# Has to be set before Gtk is imported, which opens the display
os.environ.setdefault("GDK_BACKEND", "x11,*")

# Make sure we have the libs we need
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Pango", "1.0")

# Import them
from gi.repository import Gtk as gtk
from gi.repository import Gdk as gdk
from gi.repository import GdkPixbuf as gdkpixbuf
from gi.repository import GLib as glib
from gi.repository import Pango as pango

# Width of the popup itself, it grows in height to fit its content
windowWidth = 360
# Room around the popup so its shadow is not cut off by the window edges
shadowMargin = 16
# Distance between the top of the monitor and the popup, clears the GNOME top bar
topOffset = 36
# Symbolic icon shown next to the message, the logo is used if the theme lacks it
iconName = "avatar-default-symbolic"

# Styled after the GNOME Shell on-screen displays (volume, brightness, ...)
# Sizes are in logical pixels, so the popup follows the display scaling
CSS = b"""
.howdy-popup {
	background-color: rgba(30, 30, 30, 0.92);
	color: #ffffff;
	border-radius: 999px;
	border: 1px solid rgba(255, 255, 255, 0.08);
	box-shadow: 0 2px 8px 1px rgba(0, 0, 0, 0.35);
	padding: 10px 22px 10px 10px;
}

.howdy-icon {
	background-color: rgba(255, 255, 255, 0.12);
	border-radius: 999px;
	padding: 10px;
	color: #ffffff;
}

.howdy-title {
	font-weight: bold;
}

.howdy-subtitle {
	font-size: smaller;
	font-feature-settings: "tnum";
	color: rgba(255, 255, 255, 0.7);
}

.howdy-popup spinner {
	color: rgba(255, 255, 255, 0.8);
}
"""


class StickyWindow(gtk.Window):
	def __init__(self):
		"""Initialize the sticky window"""
		# Make the class a GTK window
		gtk.Window.__init__(self)

		# Set the title of the window
		self.set_title(_("Howdy Authentication"))

		# Set a bunch of options to make the window stick and be on top of everything
		self.stick()
		self.set_gravity(gdk.Gravity.STATIC)
		self.set_resizable(False)
		self.set_keep_above(True)
		self.set_skip_pager_hint(True)
		self.set_skip_taskbar_hint(True)
		self.set_can_focus(False)
		self.set_accept_focus(False)
		self.set_focus_on_map(False)
		self.set_can_default(False)
		self.set_focus(None)
		self.set_type_hint(gdk.WindowTypeHint.NOTIFICATION)
		self.set_decorated(False)

		# Use a transparent window, so only the rounded popup is visible
		screen = gdk.Screen.get_default()
		visual = screen.get_rgba_visual()
		self.composited = visual is not None and screen.is_composited()
		if self.composited:
			self.set_visual(visual)
			self.set_app_paintable(True)

		provider = gtk.CssProvider()
		provider.load_from_data(CSS)
		gtk.StyleContext.add_provider_for_screen(screen, provider, gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

		# Listen for a window redraw, to clear the background
		self.connect("draw", self.draw)
		# Listen for a force close or click event and exit
		self.connect("destroy", self.exit)
		self.connect("delete_event", self.exit)
		self.connect("button-press-event", self.exit)
		self.connect("button-release-event", self.exit)

		# Build the popup: icon, message and subtext, spinner
		popup = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=14)
		popup.get_style_context().add_class("howdy-popup")
		popup.set_size_request(windowWidth, -1)

		icon = self.create_icon()
		icon.get_style_context().add_class("howdy-icon")
		icon.set_valign(gtk.Align.CENTER)
		popup.pack_start(icon, False, False, 0)

		labels = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=2)
		labels.set_valign(gtk.Align.CENTER)
		popup.pack_start(labels, True, True, 0)

		self.title = gtk.Label(label=_("Loading..."), xalign=0)
		self.title.get_style_context().add_class("howdy-title")
		self.title.set_ellipsize(pango.EllipsizeMode.END)
		# Keep long text from widening the popup, it is cut off with an ellipsis instead
		self.title.set_max_width_chars(1)
		labels.pack_start(self.title, False, False, 0)

		self.subtitle = gtk.Label(xalign=0)
		self.subtitle.get_style_context().add_class("howdy-subtitle")
		self.subtitle.set_ellipsize(pango.EllipsizeMode.END)
		self.subtitle.set_max_width_chars(1)
		self.subtitle.set_no_show_all(True)
		labels.pack_start(self.subtitle, False, False, 0)

		spinner = gtk.Spinner()
		spinner.set_valign(gtk.Align.CENTER)
		spinner.start()
		popup.pack_end(spinner, False, False, 0)

		# Keep some room around the popup so its shadow can be drawn
		if self.composited:
			popup.set_margin_top(shadowMargin)
			popup.set_margin_bottom(shadowMargin)
			popup.set_margin_start(shadowMargin)
			popup.set_margin_end(shadowMargin)

		self.add(popup)

		# Get the size of the primary monitor, or the first one if none is marked as primary
		display = gdk.Display.get_default()
		self.monitor = display.get_primary_monitor() or display.get_monitor(0)

		# Keep the window at the center top of the monitor, where a webcam usually is
		self.connect("size-allocate", self.reposition)

		# Fade the popup in instead of popping up
		if self.composited:
			self.set_opacity(0)
			glib.timeout_add(16, self.fade_in)

		# Show window
		self.show_all()
		self.reposition()

		# Add a timeout to catch input passed from compare.py
		glib.timeout_add(100, self.catch_stdin)

		# Start GTK main loop
		gtk.main()

	def create_icon(self):
		"""Use a symbolic theme icon, or the Howdy logo if the theme does not have one"""
		if gtk.IconTheme.get_default().has_icon(iconName):
			return gtk.Image.new_from_icon_name(iconName, gtk.IconSize.LARGE_TOOLBAR)

		try:
			pixbuf = gdkpixbuf.Pixbuf.new_from_file_at_size(paths_factory.logo_path(), 24, 24)
			return gtk.Image.new_from_pixbuf(pixbuf)
		except glib.Error:
			return gtk.Image.new_from_icon_name("camera-web", gtk.IconSize.LARGE_TOOLBAR)

	def reposition(self, *args):
		"""Center the window horizontally at the top of the monitor"""
		geometry = self.monitor.get_geometry()
		width, height = self.get_size()
		margin = shadowMargin if self.composited else 0

		self.move(geometry.x + int((geometry.width - width) / 2), geometry.y + topOffset - margin)

	def fade_in(self):
		"""Raise the window opacity a step at a time"""
		opacity = min(self.get_opacity() + 0.1, 1)
		self.set_opacity(opacity)
		return opacity < 1

	def draw(self, widget, ctx):
		"""Clear the window, leaving only the popup itself visible"""
		if self.composited:
			ctx.set_source_rgba(0, 0, 0, 0)
			ctx.set_operator(cairo.OPERATOR_SOURCE)
			ctx.paint()
			ctx.set_operator(cairo.OPERATOR_OVER)

		# Let GTK draw the widgets on top
		return False

	def catch_stdin(self):
		"""Catch input from stdin and update the labels"""
		# Wait for a line on stdin
		line = sys.stdin.readline()

		# Exit when compare.py has closed the pipe, as authentication is over
		if not line:
			gtk.main_quit()
			return False

		comm = line[:-1]

		# If the line is not empty
		if comm:
			# Parse a message
			if comm[0] == "M":
				self.title.set_text(comm[2:].strip())
			# Parse subtext
			if comm[0] == "S":
				subtext = comm[2:].strip()
				self.subtitle.set_text(subtext)
				self.subtitle.set_visible(bool(subtext))

		# Fire this function again in 10ms, as we're waiting on IO in readline anyway
		glib.timeout_add(10, self.catch_stdin)
		return False

	def exit(self, widget, context=None):
		"""Cleanly exit"""
		gtk.main_quit()
		return True


# Make sure we quit on a SIGINT
signal.signal(signal.SIGINT, signal.SIG_DFL)

# Open the GTK window
window = StickyWindow()
