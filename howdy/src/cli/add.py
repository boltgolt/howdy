# Save the face of the user in encoded form


# Force singlethreaded BLAS, dlib's matmuls can livelock when raced against other threads
import os
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("OMP_NUM_THREADS", "1")

# Import required modules
import time
import sys
import json
import configparser
import builtins
import numpy as np
import paths_factory

from recorders.video_capture import VideoCapture
from rotation import rotate_frame
from i18n import _

# Try to import dlib and give a nice error if we can't
# Add should be the first point where import issues show up
try:
	import dlib
except ImportError as err:
	print(err)

	print(_("\nCan't import the dlib module, check the output of"))
	print("pip3 show dlib")
	sys.exit(1)

# OpenCV needs to be imported after dlib
import cv2

# Test if at lest 1 of the data files is there and abort if it's not
if not os.path.isfile(paths_factory.shape_predictor_5_face_landmarks_path()):
	print(_("Data files have not been downloaded, please run the following commands:"))
	print("\n\tcd " + paths_factory.dlib_data_dir_path())
	print("\tsudo ./install.sh\n")
	sys.exit(1)

# Read config from disk
config = configparser.ConfigParser()
config.read(paths_factory.config_file_path())

use_cnn = config.getboolean("core", "use_cnn", fallback=False)
if use_cnn:
	face_detector = dlib.cnn_face_detection_model_v1(paths_factory.mmod_human_face_detector_path())
else:
	face_detector = dlib.get_frontal_face_detector()

pose_predictor = dlib.shape_predictor(paths_factory.shape_predictor_5_face_landmarks_path())
face_encoder = dlib.face_recognition_model_v1(paths_factory.dlib_face_recognition_resnet_model_v1_path())

user = builtins.howdy_user
# The permanent file to store the encoded model in
enc_file = paths_factory.user_model_path(user)
# Known encodings
encodings = []

# Make the ./models folder if it doesn't already exist
if not os.path.exists(paths_factory.user_models_dir_path()):
	print(_("No face model folder found, creating one"))
	os.makedirs(paths_factory.user_models_dir_path())

# To try read a premade encodings file if it exists
try:
	encodings = json.load(open(enc_file))
except FileNotFoundError:
	encodings = []

# Print a warning if too many encodings are being added
if len(encodings) > 3:
	print(_("NOTICE: Each additional model slows down the face recognition engine slightly"))
	print(_("Press Ctrl+C to cancel\n"))

# Make clear what we are doing if not human
if not builtins.howdy_args.plain:
	print(_("Adding face model for the user ") + user)

# Set the default label
label = "Initial model"

# some id's can be skipped, but the last id is always the maximum
next_id = encodings[-1]["id"] + 1 if encodings else 0

# Get the label from the cli arguments if provided
if builtins.howdy_args.arguments:
	label = builtins.howdy_args.arguments[0]

# Or set the default label
else:
	label = _("Model #") + str(next_id)

# Keep de default name if we can't ask questions
if builtins.howdy_args.y:
	print(_('Using default label "%s" because of -y flag') % (label, ))
else:
	# Ask the user for a custom label
	label_in = input(_("Enter a label for this new model [{}]: ").format(label))

	# Set the custom label (if any) and limit it to 24 characters
	if label_in != "":
		label = label_in[:24]

# Remove illegal characters
if "," in label:
	print(_("NOTICE: Removing illegal character \",\" from model name"))
	label = label.replace(",", "")

# Prepare the metadata for insertion
insert_model = {
	"time": int(time.time()),
	"label": label,
	"id": next_id,
	"data": []
}

# Set up video_capture
video_capture = VideoCapture(config)

print(_("\nPlease look straight into the camera"))

# Give the user time to read
time.sleep(2)

# Encodings of the frames in which exactly one face was found
captured = []
# How many of those to collect, and the fewest we can choose from
wanted_frames = 5
needed_frames = 3
# Count the number of read frames
frames = 0
# Count the number of illuminated read frames
valid_frames = 0
# Count the number of illuminated frames that
# were rejected for being too dark
dark_tries = 0
# Track the running darkness total
dark_running_total = 0

dark_threshold = config.getfloat("video", "dark_threshold", fallback=60)

# Read exposure from config to use in the main loop
exposure = config.getint("video", "exposure", fallback=-1)

# Read the rotation from config, so the model is made from an upright face
rotate = config.getint("video", "rotate", fallback=0)

clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))

# Loop through frames till we have enough faces or hit a timeout
while frames < 60 and len(captured) < wanted_frames:
	frames += 1

	if exposure != -1:
		# For a strange reason on some cameras (e.g. Lenoxo X1E)
		# setting manual exposure works only after a couple frames
		# are captured and even after a delay it does not
		# always work. Setting exposure at every frame is
		# reliable though.
		video_capture.internal.set(cv2.CAP_PROP_AUTO_EXPOSURE, 1.0)  # 1 = Manual
		video_capture.internal.set(cv2.CAP_PROP_EXPOSURE, float(exposure))

	# Grab a single frame of video
	frame, gsframe = video_capture.read_frame()
	frame = rotate_frame(frame, rotate, frames)
	gsframe = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
	gsframe = clahe.apply(gsframe)

	# Create a histogram of the image with 8 values
	hist = cv2.calcHist([gsframe], [0], None, [8], [0, 256])
	# All values combined for percentage calculation
	hist_total = np.sum(hist)

	# Calculate frame darkness
	darkness = (hist[0] / hist_total * 100)

	# If the image is fully black due to a bad camera read,
	# skip to the next frame
	if (hist_total == 0) or (darkness == 100):
		continue

	# Include this frame in calculating our average session brightness
	dark_running_total += darkness
	valid_frames += 1

	# If the image exceeds darkness threshold due to subject distance,
	# skip to the next frame
	if (darkness > dark_threshold):
		dark_tries += 1
		continue

	# Get all faces from that frame as encodings
	face_locations = face_detector(gsframe, 1)

	if not face_locations:
		continue

	# If more than 1 faces are detected we can't know which one belongs to the user
	if len(face_locations) > 1:
		video_capture.release()
		print(_("Multiple faces detected, aborting"))
		sys.exit(1)

	face_location = face_locations[0]
	if use_cnn:
		face_location = face_location.rect

	# Get the encoding of the face in this frame
	face_landmark = pose_predictor(frame, face_location)
	captured.append(np.array(face_encoder.compute_face_descriptor(frame, face_landmark, 1)))

video_capture.release()

# If we've found no faces, try to determine why
if not captured:
	if valid_frames == 0:
		print(_("Camera saw only black frames - is IR emitter working?"))
	elif valid_frames == dark_tries:
		print(_("All frames were too dark, please check dark_threshold in config"))
		print(_("Average darkness: {avg}, Threshold: {threshold}").format(avg=str(dark_running_total / valid_frames), threshold=str(dark_threshold)))
	else:
		print(_("No face detected, aborting"))
	sys.exit(1)

if len(captured) < needed_frames:
	print(_("Your face was only found in {found} frames, {needed} are needed, please try again").format(found=len(captured), needed=needed_frames))
	sys.exit(1)

# A single frame can be caught mid-blink, half lit or with the head turned, so
# use the one closest to the others: the lowest median distance to the rest
distances = np.linalg.norm(np.array(captured)[:, None] - np.array(captured)[None, :], axis=2)
medians = [np.median(np.delete(row, i)) for i, row in enumerate(distances)]
best = int(np.argmin(medians))

# Frames of a still user should match each other at least as well as a later
# login has to match the model
if medians[best] > config.getfloat("video", "certainty", fallback=3.5) / 10:
	print(_("The captured frames differ too much from each other"))
	print(_("Hold still, look straight into the camera and try again"))
	sys.exit(1)

insert_model["data"].append(captured[best].tolist())

# Insert full object into the list
encodings.append(insert_model)

# Save the new encodings to disk
with open(enc_file, "w") as datafile:
	json.dump(encodings, datafile)

# Give let the user know how it went
print(_("""\nScan complete
Added a new model to """) + user)
