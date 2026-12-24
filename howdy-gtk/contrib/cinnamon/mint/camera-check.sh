#!/bin/bash
set -eu
cam=${1:?Pass an IR device path}
timeout 20 /usr/bin/python3 -I - "$cam" <<'PY'
import sys,cv2
v=cv2.VideoCapture(sys.argv[1],cv2.CAP_V4L2)
try:
    for _ in range(12):
        ok,f=v.read()
        if not ok: sys.exit('Nie można odczytać obrazu. Zamknij programy używające kamery.')
    print('Wymiary obrazu:',f.shape)
    if f.shape[:2]!=(360,640) or f.std()<1: sys.exit('Nietypowy lub pusty obraz. Sprawdź przesłonę i oświetlenie IR.')
    if f.ndim==3 and cv2.absdiff(f[:,:,0],f[:,:,2]).mean()>5: sys.exit('Wykryto obraz kolorowy. Sprawdź kamerę IR.')
finally: v.release()
PY
for model in dlib_face_recognition_resnet_model_v1 mmod_human_face_detector shape_predictor_5_face_landmarks; do
    if [[ ! -s /etc/howdy/dlib-data/$model.dat ]]; then
        echo "Missing dlib data: $model" >&2
        exit 1
    fi
done
