# 개발 환경 설정 (Docker)

## 준비물
- Docker + Docker Compose v2
  - Ubuntu / WSL: `sudo apt install -y docker.io docker-compose-v2` 후 `sudo usermod -aG docker $USER`, 재로그인 (WSL은 `wsl --shutdown`)
  - Mac / Windows: Docker Desktop
- 웹캠 데모는 **Linux 호스트에서만** 가능 (Mac, Windows, WSL은 테스트만)

## 1. 저장소 받기
```bash
git clone https://github.com/nexen1020-lgtm/open_source.git
cd open_source
git checkout dev
```

## 2. 테스트 실행 (모든 팀원, 웹캠 필요 없음)
```bash
docker compose run --rm test
```
- 처음 한 번은 이미지 빌드 때문에 몇 분 걸림. 이후엔 캐시돼서 빠름
- `failed` 없이 `N passed` 만 나오면 성공 (테스트 수는 기능이 추가되면서 늘어남)

## 3. 데모 실행 (Ubuntu 노트북, 웹캠 필요)
```bash
ls /dev/video*                 # /dev/video0 있는지 먼저 확인
docker compose run --rm demo   # demo 사용자로 컨테이너 접속
```
컨테이너 안에서:
```bash
python3 /opt/howdy-tools/webcam_check.py   # 웹캠 프레임 읽히는지 확인
sudo howdy add                             # 얼굴 등록 (처음엔 비번 demo 입력)
sudo ls                                    # 얼굴로 통과되는지 확인
```
- 데모 사용자: `demo` / 비밀번호: `demo`
- 등록한 얼굴은 `howdy-models` 볼륨에 저장돼서 컨테이너를 다시 띄워도 유지됨
- 얼굴 인증이 실패하면 비밀번호(`demo`)로 넘어감
- PAM 설정은 컨테이너 안에만 적용됨 → 호스트 로그인은 안 바뀌고 잠길 걱정 없음

## 코드 수정 후
`src/` 를 바꾸면 이미지에 다시 복사해야 함:
```bash
docker compose build
```
(패키지 설치 단계는 캐시돼서 몇 초면 끝남)

## 알려진 제한
- `sudo howdy test` 는 화면 창(cv2.imshow)을 띄우는 명령이라 컨테이너(headless OpenCV)에서는 동작하지 않음 → `webcam_check.py`, `sudo ls` 로 확인
- WSL2는 기본적으로 웹캠이 잡히지 않음 (`/dev/video0` 없음)
- 가상머신 Ubuntu는 VirtualBox(장치 → 웹캠) / VMware(이동식 장치 → 카메라 → 연결)로 카메라를 넘기면 사용 가능할 수 있음

## 문제 해결
| 증상 | 해결 |
|---|---|
| `permission denied ... docker.sock` | `docker` 그룹 추가 후 재로그인 안 함 → 재로그인 / `wsl --shutdown` |
| `Cannot connect to the Docker daemon` | `sudo service docker start` |
| demo 실행 시 `/dev/video0: no such file` | 웹캠이 없는 환경 (WSL 등) → test만 실행 |
| `No face model known` | `sudo howdy add` 로 얼굴 먼저 등록 |
