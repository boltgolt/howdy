# 개발 환경 설정 (Docker)

## 준비물
- Docker + Docker Compose v2
  - Ubuntu / WSL: `sudo apt install -y docker.io docker-compose-v2` 후 `sudo usermod -aG docker $USER`, 재로그인 (WSL은 `wsl --shutdown`)
  - Mac / Windows: Docker Desktop
- 웹캠 데모는 **Linux 호스트에서만** 가능 (Mac, Windows는 테스트만. WSL2는 4번 usbipd 연결 후 가능)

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

## 4. WSL2에서 웹캠 연결 (usbipd-win)

WSL2는 기본적으로 USB 카메라가 보이지 않는다. Windows의 **usbipd-win** 으로 USB 웹캠을 WSL에 넘겨주면 `/dev/video0` 이 생긴다.

> ⚠️ TODO(팀원 확인): 아래 명령과 출력은 usbipd-win 4.x 공식 문서 기준이다. 실제로 연결에 성공한 팀원 노트북의 버전·출력으로 확인해서 고쳐야 한다.

### 4-1. usbipd-win 설치 (Windows, 한 번만)
관리자 권한 PowerShell:
```powershell
winget install --interactive --exact dorssel.usbipd-win
```
- 설치 후 PowerShell을 새로 연다
- TODO(팀원 확인): 설치한 usbipd-win 버전 (`usbipd --version`)

### 4-2. 웹캠 BUSID 확인
```powershell
usbipd list
```
- `Connected:` 목록에서 웹캠 줄의 맨 앞 값이 BUSID (예: `2-3`)
- 장치 이름은 보통 `USB Video Device`, `Integrated Camera`, `HD Webcam` 등
- TODO(팀원 확인): 팀원 노트북에서 웹캠이 어떤 이름·BUSID로 나오는지 예시 출력 붙이기
- 노트북 내장 카메라는 USB로 잡히지 않는 모델도 있다. 목록에 없으면 USB 외장 웹캠을 쓴다

### 4-3. 공유 등록 (bind, 관리자 권한, 장치당 한 번)
```powershell
usbipd bind --busid <BUSID>
```
- `usbipd list` 에서 해당 장치의 STATE가 `Shared` 로 바뀌면 성공

### 4-4. WSL에 연결 (attach)
WSL 배포판을 하나 열어 둔 상태에서:
```powershell
usbipd attach --wsl --busid <BUSID>
```
- 연결된 동안에는 Windows(카메라 앱, Teams 등)에서 그 웹캠을 쓸 수 없다
- 해제: `usbipd detach --busid <BUSID>`

### 4-5. WSL 안에서 확인
```bash
lsusb                      # 웹캠이 보이는지 (없으면 sudo apt install -y usbutils)
ls /dev/video*             # /dev/video0 이 생겼는지
```
- TODO(팀원 확인): WSL 커널 버전(`uname -r`)과, `/dev/video0` 이 바로 생겼는지 아니면 uvcvideo 드라이버 설정/커널 빌드가 필요했는지
- TODO(팀원 확인): `/dev/video0` 권한 문제로 `sudo chmod` 등이 필요했는지
- 이후 3번 데모 실행과 같다 (`docker compose run --rm demo`)
- TODO(팀원 확인): Docker Desktop(WSL 연동)인지, WSL 안에 직접 설치한 Docker Engine인지. Docker Desktop에서는 `/dev/video0` 장치 전달이 안 될 수 있다

### ⚠️ 주의: 다시 attach 해야 하는 경우
attach는 **유지되지 않는다.** 아래 경우에는 4-4 `usbipd attach --wsl --busid <BUSID>` 를 다시 실행해야 한다.
- Windows 재부팅
- `wsl --shutdown` 또는 WSL 재시작
- 웹캠 USB를 뽑았다 다시 꽂았을 때 (다른 포트에 꽂으면 **BUSID가 바뀔 수 있으니** `usbipd list` 로 다시 확인)
- 노트북 절전/최대 절전 복귀 후 연결이 끊긴 경우

`bind` (4-3)는 한 번 해 두면 유지된다.
- TODO(팀원 확인): `usbipd attach --wsl --busid <BUSID> --auto-attach` 로 재연결을 자동화할 수 있는지 (이 명령은 창을 열어 둔 동안만 동작함)

## 코드 수정 후
`src/` 를 바꾸면 이미지에 다시 복사해야 함:
```bash
docker compose build
```
(패키지 설치 단계는 캐시돼서 몇 초면 끝남)

## 알려진 제한
- `sudo howdy test` 는 화면 창(cv2.imshow)을 띄우는 명령이라 컨테이너(headless OpenCV)에서는 동작하지 않음 → `webcam_check.py`, `sudo ls` 로 확인
- WSL2는 기본적으로 웹캠이 잡히지 않음 (`/dev/video0` 없음) → 4번 usbipd-win 연결 필요
- 가상머신 Ubuntu는 VirtualBox(장치 → 웹캠) / VMware(이동식 장치 → 카메라 → 연결)로 카메라를 넘기면 사용 가능할 수 있음

## 문제 해결
| 증상 | 해결 |
|---|---|
| `permission denied ... docker.sock` | `docker` 그룹 추가 후 재로그인 안 함 → 재로그인 / `wsl --shutdown` |
| `Cannot connect to the Docker daemon` | `sudo service docker start` |
| demo 실행 시 `/dev/video0: no such file` | 웹캠이 없는 환경 → test만 실행. WSL이면 4번 attach (재부팅·USB 재연결 후 다시) |
| `No face model known` | `sudo howdy add` 로 얼굴 먼저 등록 |
