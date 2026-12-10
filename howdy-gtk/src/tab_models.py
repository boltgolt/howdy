import time

from i18n import _
import paths_factory
import privilege
from gi.repository import Gtk as gtk
from gi.repository import GLib as glib


def on_user_change(self, select):
	self.active_user = select.get_active_text()
	self.load_model_list()


def on_user_add(self, button):
	# Open question dialog
	dialog = gtk.MessageDialog(transient_for=self, modal=True, message_type=gtk.MessageType.QUESTION, buttons=gtk.ButtonsType.OK_CANCEL)
	dialog.set_title(_("Confirm User Creation"))
	dialog.props.text = _("Please enter the username of the user you want to add to Howdy")

	# Create the input field
	entry = gtk.Entry()

	# Add a label to ask for a model name
	hbox = gtk.Box(orientation=gtk.Orientation.HORIZONTAL)
	hbox.pack_start(gtk.Label(_("Username:")), False, 5, 5)
	hbox.pack_end(entry, True, True, 5)

	# Add the box and show the dialog
	dialog.get_content_area().pack_end(hbox, True, True, 0)
	dialog.show_all()

	# Show dialog
	response = dialog.run()

	entered_user = entry.get_text()
	dialog.destroy()

	if response == gtk.ResponseType.OK:
		self.userlist.append_text(entered_user)
		self.userlist.set_active(self.userlist.items)
		self.userlist.items += 1

		self.active_user = entered_user
		self.load_model_list()


def on_model_add(self, button):
	if self.userlist.items == 0:
		return
	# Open question dialog
	dialog = gtk.MessageDialog(transient_for=self, modal=True, message_type=gtk.MessageType.QUESTION, buttons=gtk.ButtonsType.OK_CANCEL)
	dialog.set_title(_("Confirm Model Creation"))
	dialog.props.text = _("Please enter a name for the new model, 24 characters max")

	# Create the input field
	entry = gtk.Entry()

	# Add a label to ask for a model name
	hbox = gtk.Box(orientation=gtk.Orientation.HORIZONTAL)
	hbox.pack_start(gtk.Label(_("Model name:")), False, 5, 5)
	hbox.pack_end(entry, True, True, 5)

	# Add the box and show the dialog
	dialog.get_content_area().pack_end(hbox, True, True, 0)
	dialog.show_all()

	# Show dialog
	response = dialog.run()

	entered_name = entry.get_text()
	dialog.destroy()

	if response == gtk.ResponseType.OK:
		dialog = gtk.MessageDialog(transient_for=self, modal=True, buttons=gtk.ButtonsType.NONE)
		dialog.set_title(_("Creating Model"))
		dialog.props.text = _("Please look directly into the camera")
		dialog.show_all()

		# Wait a bit to allow the user to read the dialog
		glib.timeout_add(600, lambda: execute_add(self, dialog, entered_name))


def execute_add(box, dialog, entered_name):

	# Run howdy without a shell so the label travels as one argument,
	# quotes and spaces in the name can't break out of the command.
	# Escalates through polkit only if the models directory is not writable.
	proc = privilege.run_howdy(
		["add", entered_name, "-y", "-U", box.active_user],
		paths_factory.user_models_dir_path(),
		write=True,
	)
	status = proc.returncode
	output = proc.stdout + proc.stderr

	dialog.destroy()

	if status != 0:
		dialog = gtk.MessageDialog(transient_for=box, modal=True, message_type=gtk.MessageType.ERROR, buttons=gtk.ButtonsType.CLOSE)
		dialog.set_title(_("Howdy Error"))
		dialog.props.text = _("Error while adding model, error code {}: \n\n").format(str(status))
		dialog.format_secondary_text(output)
		dialog.run()
		dialog.destroy()

	box.load_model_list()

def on_model_delete(self, button):
	selection = self.treeview.get_selection()
	(listmodel, rowlist) = selection.get_selected_rows()

	if len(rowlist) == 1:
		id = listmodel.get_value(listmodel.get_iter(rowlist[0]), 0)
		name = listmodel.get_value(listmodel.get_iter(rowlist[0]), 2)

		dialog = gtk.MessageDialog(transient_for=self, modal=True, buttons=gtk.ButtonsType.OK_CANCEL)
		dialog.set_title(_("Confirm Model Deletion"))
		dialog.props.text = _("Are you sure you want to delete model {id} ({name})?").format(id=id, name=name)
		response = dialog.run()
		dialog.destroy()

		if response == gtk.ResponseType.OK:
			proc = privilege.run_howdy(
				["remove", str(id), "-y", "-U", self.active_user],
				paths_factory.user_models_dir_path(),
				write=True,
			)
			status = proc.returncode
			output = proc.stdout + proc.stderr

			if status != 0:
				dialog = gtk.MessageDialog(transient_for=self, modal=True, message_type=gtk.MessageType.ERROR, buttons=gtk.ButtonsType.CLOSE)
				dialog.set_title(_("Howdy Error"))
				dialog.props.text = _("Error while deleting model, error code {}: \n\n").format(status)
				dialog.format_secondary_text(output)
				dialog.run()
				dialog.destroy()

			self.load_model_list()
