# Turns on the IR emitter through the USB control that Windows Hello uses
# https://learn.microsoft.com/en-us/windows-hardware/drivers/stream/uvc-extensions-1-5

# Import required modules
import ctypes
import errno
import fcntl
import os
import uuid

from recorders.v4l2 import _IOWR

# The extension unit and its face authentication control
UNIT_GUID = uuid.UUID("0f3f95dc-2632-4c4e-92c9-a04782f43bc8").bytes_le
FACE_AUTH = 6
# Lights the emitter on every other frame
ALTERNATING = 0x02

# UVC requests, from linux/usb/video.h
SET_CUR = 0x01
GET_MAX = 0x83
GET_LEN = 0x85


class uvc_xu_control_query(ctypes.Structure):
	_fields_ = [
		("unit", ctypes.c_uint8),
		("selector", ctypes.c_uint8),
		("query", ctypes.c_uint8),
		("size", ctypes.c_uint16),
		("data", ctypes.c_char_p),
	]


UVCIOC_CTRL_QUERY = _IOWR("u", 0x21, uvc_xu_control_query)


def find_unit(device_path):
	"""Get the ID of the unit that controls the emitter, it differs per camera"""
	video_name = os.path.basename(os.path.realpath(device_path))
	usb_interface = os.path.realpath("/sys/class/video4linux/" + video_name + "/device")

	with open(usb_interface + "/bInterfaceNumber") as file:
		interface = bytes([int(file.read(), 16)])
	with open(usb_interface + "/../descriptors", "rb") as file:
		descriptors = file.read()

	current = None
	# Every descriptor starts with its own length
	while descriptors and descriptors[0]:
		desc, descriptors = descriptors[:descriptors[0]], descriptors[descriptors[0]:]

		# Interface descriptor, everything after it belongs to that interface
		if desc[1:2] == b"\x04":
			current = desc[2:3]
		# Extension unit descriptor
		elif current == interface and desc[1:3] == b"\x24\x06" and desc[4:20] == UNIT_GUID and len(desc) > 21:
			# The supported controls are a bitmap, stored after a list of input pins
			controls = int.from_bytes(desc[23 + desc[21]:-1], "little")
			if controls >> (FACE_AUTH - 1) & 1:
				return desc[3]

	raise OSError(errno.ENOTSUP, "camera does not have a Windows Hello emitter control")


def enable(device_path):
	"""Turn on the emitter for the next stream, raises an OSError if that's not possible"""
	unit = find_unit(device_path)

	with open(device_path, "rb+", buffering=0) as camera:
		def query(request, data):
			buffer = ctypes.create_string_buffer(data, len(data))
			fcntl.ioctl(camera, UVCIOC_CTRL_QUERY, uvc_xu_control_query(
				unit, FACE_AUTH, request, len(data), ctypes.cast(buffer, ctypes.c_char_p)
			))
			return buffer.raw

		# The value is a count, then an interface number and 7 bytes of flags for each IR stream
		length = int.from_bytes(query(GET_LEN, bytes(2)), "little")
		maximum = query(GET_MAX, bytes(length))
		streams = [maximum[i] for i in range(1, length - 7, 8)[:maximum[0]] if maximum[i + 1] & ALTERNATING]
		if not streams:
			raise OSError(errno.ENOTSUP, "camera does not support alternating illumination")

		value = bytes([len(streams)]) + b"".join(bytes([stream, ALTERNATING]) + bytes(6) for stream in streams)
		query(SET_CUR, value.ljust(length, b"\0"))
