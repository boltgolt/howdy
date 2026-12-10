#!/bin/bash

echo "Downloading 3 required data files..."

# Check if wget is installed
if hash wget;then
	# Check if wget supports the option to only show the progress bar
	wget --help | grep -q "\--show-progress" && \
		_PROGRESS_OPT="-q --show-progress" || _PROGRESS_OPT=""

	# Download the archives
	wget $_PROGRESS_OPT --tries 5 https://github.com/davisking/dlib-models/raw/master/dlib_face_recognition_resnet_model_v1.dat.bz2
	wget $_PROGRESS_OPT --tries 5 https://github.com/davisking/dlib-models/raw/master/mmod_human_face_detector.dat.bz2
	wget $_PROGRESS_OPT --tries 5 https://github.com/davisking/dlib-models/raw/master/shape_predictor_5_face_landmarks.dat.bz2

# Otherwise fall back on curl
else
	curl --location --retry 5 --output dlib_face_recognition_resnet_model_v1.dat.bz2 https://github.com/davisking/dlib-models/raw/master/dlib_face_recognition_resnet_model_v1.dat.bz2
	curl --location --retry 5 --output mmod_human_face_detector.dat.bz2 https://github.com/davisking/dlib-models/raw/master/mmod_human_face_detector.dat.bz2
	curl --location --retry 5 --output shape_predictor_5_face_landmarks.dat.bz2 https://github.com/davisking/dlib-models/raw/master/shape_predictor_5_face_landmarks.dat.bz2
fi

# Verify the downloads before unpacking them as root: the archives land
# on disk with root privileges, so a tampered download must fail the
# install instead of being unpacked. Sums pinned to the upstream files
# at https://github.com/davisking/dlib-models (master).
echo "Verifying downloads..."
sha256sum -c - <<EOF || { echo "SHA256 verification failed, refusing to unpack the model data" >&2; exit 1; }
abb1f61041e434465855ce81c2bd546e830d28bcbed8d27ffbe5bb408b11553a  dlib_face_recognition_resnet_model_v1.dat.bz2
db9e9e40f092c118d5eb3e643935b216838170793559515541c56a2b50d9fc84  mmod_human_face_detector.dat.bz2
6e787bbebf5c9efdb793f6cd1f023230c4413306605f24f299f12869f95aa472  shape_predictor_5_face_landmarks.dat.bz2
EOF

# Uncompress the data files and delete the original archive
echo " "
echo "Unpacking..."
bzip2 -d -f *.bz2
