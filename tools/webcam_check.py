"""컨테이너 안에서 웹캠 프레임이 읽히는지 확인 (화면 없이 숫자로만 출력)."""
import sys
import time

import cv2

device = sys.argv[1] if len(sys.argv) > 1 else "/dev/video0"
cap = cv2.VideoCapture(device)

if not cap.isOpened():
    print("실패: %s 를 열 수 없음 (--device 옵션 / 호스트 웹캠 확인)" % device)
    sys.exit(1)

ok_frames = 0
start = time.time()
for _ in range(30):
    ok, frame = cap.read()
    if ok:
        ok_frames += 1
        shape = frame.shape
cap.release()

elapsed = time.time() - start
if ok_frames == 0:
    print("실패: 장치는 열렸지만 프레임을 못 읽음")
    sys.exit(1)

print("성공: %d/30 프레임, 해상도 %dx%d, 약 %.1f fps"
      % (ok_frames, shape[1], shape[0], ok_frames / elapsed))
