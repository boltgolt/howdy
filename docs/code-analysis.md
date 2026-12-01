# Howdy v2.6.1 코드 분석 (표정 챌린지 연동 관점)

- 기준: `dev` 브랜치 커밋 `143dfcc` (Howdy v2.6.1 `3c9537a` + Docker 환경 PR #1)
- 목적: `challenge.run(cap, n=2, timeout=5.0, hold=3) -> bool` 을 Howdy 인증 흐름 어디에, 어떻게 넣을지 정리한다.
- 줄 번호는 모두 위 커밋 기준이다. 챌린지 연동 PR이 머지되면 줄 번호가 바뀐다.

## 0. 전체 흐름

```
sudo
 └─ /etc/pam.d/sudo : auth sufficient pam_python.so /lib/security/howdy/pam.py   (Dockerfile에서 추가)
     └─ pam.py (python2, libpam-python 내장 인터프리터)
         └─ subprocess.call(["/usr/bin/python3", ".../compare.py", <user>])     pam.py:44
             └─ compare.py (python3)  →  종료 코드 0/10/11/12/13/1 …
         ← 종료 코드를 PAM 결과로 변환                                            pam.py:46-88
```

- `pam.py` 는 얼굴 인식을 직접 하지 않고, `compare.py` 를 **별도 python3 프로세스**로 실행한 뒤 **종료 코드만** 본다.
- 따라서 챌린지는 `compare.py` 안에서 실행하고, 결과를 새 종료 코드(14)로 넘기는 구조가 가장 자연스럽다.

## 1. compare.py: 얼굴 일치 판정 → 성공 종료 위치

| 줄 | 내용 |
|---|---|
| 167 | `while True:` 프레임 읽기 루프 시작 |
| 185 | `frame, gsframe = video_capture.read_frame()` |
| 224 | `face_locations = face_detector(gsframe, 1)` 얼굴 검출 |
| 233 | `face_encoding = ...compute_face_descriptor(...)` 128차원 인코딩 |
| 236-240 | 등록된 모델들과 유클리드 거리 계산, 최소값 `match` |
| **247** | **`if 0 < match < video_certainty:` ← 얼굴 일치 판정** |
| 248-279 | 타이밍 기록, `end_report` 디버그 출력 |
| 281-283 | `capture_successful` 이면 성공 스냅샷 저장 |
| **286** | **`sys.exit(0)` ← 성공 종료** |

### 챌린지 삽입 지점

`compare.py:247` 블록 안, **281줄(성공 스냅샷) 바로 앞**에 넣는다.

```python
		# (247) if 0 < match < video_certainty:
		...                                   # 248-279 타이밍/리포트
		# ▼ 여기: 얼굴은 일치, 아직 성공 처리 전
		if not <챌린지 통과>:
			if capture_failed:
				make_snapshot("FAILED")
			sys.exit(14)
		# ▲
		if capture_successful:                # 282
			make_snapshot("SUCCESSFUL")
		sys.exit(0)                           # 286
```

- 이 위치에서는 카메라가 아직 열려 있으므로(`video_capture` 해제 전) 그대로 넘길 수 있다.
- 281줄 앞에 넣어야 챌린지 실패 시 "SUCCESSFUL" 스냅샷이 남지 않는다.
- 얼굴 탐색 타임아웃(`[video] timeout`, 172줄)은 루프 안에서만 검사하므로 챌린지 시간과는 독립적이다. 챌린지는 자체 `timeout` 을 가져야 한다.

### 주의: 얼굴 일치 후 사람이 바뀌는 문제

얼굴 일치는 247줄에서 **한 번만** 판정한다. 챌린지 도중 다른 사람이 표정을 지어도 compare.py는 알 수 없다.
→ `challenge.py` 쪽에서 챌린지 중에도 얼굴이 1개만 보이는지 정도는 확인하는 것을 권장한다 (담당 팀원 판단).

## 2. 웹캠 캡처 객체: 변수 이름과 타입

| 항목 | 값 |
|---|---|
| 변수 | `video_capture` (`compare.py:133`) |
| 타입 | `recorders.video_capture.VideoCapture` — **Howdy 자체 래퍼 클래스, cv2.VideoCapture 아님** |
| 래퍼 API | `read_frame() -> (frame, gsframe)` , `release()` , `.fw` `.fh` |
| 내부 객체 | `video_capture.internal` (`video_capture.py:40, 115`) |

`video_capture.internal` 의 실제 타입은 `[video] recording_plugin` 설정에 따라 다르다 (`video_capture.py:92-117`).

| recording_plugin | `internal` 타입 | `read()` 반환 | cv2.VideoCapture 호환? |
|---|---|---|---|
| `opencv` (기본값, Docker 이미지 설정) | `cv2.VideoCapture` | `(True, frame)` | O |
| `ffmpeg` | `recorders.ffmpeg_reader.ffmpeg_reader` | **`(0, frame)`** | X (ret이 항상 0) |
| `pyv4l2` | `recorders.pyv4l2_reader.pyv4l2_reader` | 구현 확인 필요 | △ |

### challenge.run()에 넘길 것

```python
challenge.run(video_capture.internal, n=..., timeout=..., hold=...)
```

- 합의된 인터페이스가 "cv2.VideoCapture 호환 객체" 이므로 래퍼(`video_capture`)가 아니라 **`video_capture.internal`** 을 넘긴다.
- `ffmpeg` 플러그인은 `read()` 의 ret이 항상 `0` 이라 `ok, frame = cap.read(); if not ok: ...` 패턴과 맞지 않는다. 우리 프로젝트는 기본값 `opencv` 만 지원 대상으로 한다.
- 원본 `compare.py` 는 `read_frame()` 이 준 프레임에 `clahe.apply()` (186줄), 축소(`max_height`, 219줄)를 적용한다. `internal.read()` 로 직접 읽으면 이 전처리가 없는 원본 BGR 프레임이 온다. 랜드마크 검출에는 문제없지만, 어두운 IR 카메라에서는 챌린지 쪽에서 별도 보정이 필요할 수 있다.

## 3. 종료 코드

### compare.py (+ compare.py가 import하는 모듈)

| 코드 | 위치 | 의미 |
|---|---|---|
| 0 | `compare.py:286` | 얼굴 일치, 인증 성공 |
| 1 | `compare.py:36` | dlib 모델 파일 없음 (`shape_predictor_5_face_landmarks.dat`) |
| 1 | `video_capture.py:36` | `device_path` 경로가 없음 |
| 1 | `video_capture.py:79` | 카메라 프레임 읽기 실패 |
| 1 | (암묵적) | 처리되지 않은 파이썬 예외 (import 실패, 트레이스백 등) |
| 10 | `compare.py:100, 104` | 해당 사용자의 얼굴 모델 파일 없음 / 비어 있음 |
| 11 | `compare.py:182` | 타임아웃 (`[video] timeout` 초 동안 일치하는 얼굴 없음) |
| 12 | `compare.py:67` | 인자(사용자 이름) 없이 실행됨 = 중단 |
| 12 | `ffmpeg_reader.py:16` | `ffmpeg-python` 모듈 없음 (코드 12를 재사용) |
| 13 | `compare.py:180` | 타임아웃 + 모든 프레임이 `dark_threshold` 보다 어두움 |
| 13 | `pyv4l2_reader.py:15` | `v4l2` 모듈 없음 (코드 13을 재사용) |
| **14** | (추가 예정) | **표정 챌린지 실패 — 팀 합의** |

- 코드 14는 원본에서 쓰지 않는 번호라 충돌이 없다.
- 12, 13은 원본에서도 의미가 겹친다(플러그인 모듈 누락). 우리 쪽에서 고치지는 않는다.

### pam.py

pam.py 자체는 종료 코드를 쓰지 않고 PAM 결과 상수를 **반환**한다 (다음 절).

## 4. pam.py: 종료 코드 → PAM 결과

`pam.py:17 doAuth()` 기준.

| 조건 | 메시지 (PAM 대화) | syslog | 반환값 | 줄 |
|---|---|---|---|---|
| `[core] disabled = true` | - | - | `PAM_AUTHINFO_UNAVAIL` | 21-22 |
| SSH 접속 중 + `ignore_ssh` | - | - | `PAM_AUTHINFO_UNAVAIL` | 25-27 |
| 노트북 덮개 닫힘 + `ignore_closed_lid` | - | - | `PAM_AUTHINFO_UNAVAIL` | 30-32 |
| status 10 | "No face model known" (`suppress_unknown` 이면 생략) | Failure, no face model known | `PAM_USER_UNKNOWN` | 47-53 |
| status 11 | "Face detection timeout reached" | Failure, timeout reached | `PAM_AUTH_ERR` | 56-60 |
| status 12 | - | Failure, general abort | `PAM_AUTH_ERR` | 63-66 |
| status 13 | "Face detection image too dark" | Failure, image too dark | `PAM_AUTH_ERR` | 69-73 |
| status 0 | "Identified face as <user>" (`no_confirmation` 이면 생략) | Login approved | `PAM_SUCCESS` | 75-82 |
| 그 외 (1, **현재 14** 등) | "Unknown error: <코드>" | Failure, unknown error<코드> | `PAM_SYSTEM_ERR` | 85-88 |

- 현재 코드 그대로면 14는 "Unknown error: 14" / `PAM_SYSTEM_ERR` 로 처리된다 → 14 분기를 추가해야 한다.
- Docker 이미지의 sudo 설정은 `auth sufficient` 이다. `sufficient` 는 성공하면 바로 통과, 실패하면 **다음 모듈(비밀번호)로 넘어간다.** 따라서 `PAM_AUTH_ERR` 든 `PAM_SYSTEM_ERR` 든 사용자 입장에서는 "비밀번호 입력"으로 이어진다. 반환값 차이는 메시지와 로그에만 영향이 있다.
- `pam_sm_open_session` (96줄)도 `doAuth()` 를 호출한다. session 스택에 pam.py를 넣으면 인증이 두 번 돌 수 있으니 넣지 않는다 (현재 Dockerfile은 auth에만 추가).

### python2 제약

- `libpam-python 1.0.7-1ubuntu1` (Ubuntu 20.04)의 `pam_python.so` 는 `libpython2.7.so.1.0` 에 링크되어 있다. → pam.py는 **python 2.7** 로 실행된다.
- Docker 이미지에는 `python2` 실행 파일은 없지만 `/usr/lib/python2.7` 표준 라이브러리는 있다(libpython2.7-stdlib). pam.py를 직접 `python2 pam.py` 로 실행해 볼 수는 없다.
- `import ConfigParser` (10줄)처럼 python2 전용 모듈을 쓴다. 새 코드도 f-string, `print()` 외의 python3 전용 문법을 쓰면 안 된다.

## 5. config.ini 읽는 방식

### 파일 구조 (`src/config.ini`)

| 섹션 | 키 |
|---|---|
| `[core]` | detection_notice, no_confirmation, suppress_unknown, ignore_ssh, ignore_closed_lid, disabled, use_cnn |
| `[video]` | certainty, timeout, device_path, max_height, frame_width, frame_height, dark_threshold, recording_plugin, device_format, force_mjpeg, exposure |
| `[snapshots]` | capture_failed, capture_successful |
| `[debug]` | end_report |

### 읽는 쪽

| 파일 | 모듈 | 경로 | fallback |
|---|---|---|---|
| `compare.py:107-117` | `configparser` (py3) | `PATH + "/config.ini"` (compare.py와 같은 폴더) | **있음** (`fallback=`) |
| `compare.py:155-157` | 같은 객체 | - | **없음** (timeout, dark_threshold, end_report를 fallback 없이 다시 읽음) |
| `recorders/video_capture.py:34, 97-130` | 전달받은 객체 | - | 일부만 (`device_path`, `recording_plugin` 은 없음) |
| `pam.py:10-14` | `ConfigParser` (py2) | `pam.py` 와 같은 폴더 | **없음** (py2 ConfigParser는 `fallback` 인자 자체가 없음) |
| `cli/add.py:38-41`, `cli/disable.py:14-15` 등 | `configparser` | `cli/../config.ini` | 일부 |

- 모두 같은 파일 `/lib/security/howdy/config.ini` 를 읽는다.
- `compare.py` 는 `config.getboolean("섹션", "키", fallback=기본값)` 패턴을 쓰므로, 새 `[challenge]` 섹션도 같은 패턴으로 읽으면 **섹션이 없는 기존 config.ini에서도 에러가 나지 않는다.**
- `pam.py` 에서 `[challenge]` 를 읽을 필요는 없다 (챌린지는 compare.py가 실행).
- `howdy disable` (`cli/disable.py`) 은 configparser로 파일을 다시 쓰기 때문에 주석이 사라진다. 원본 동작이며 `[challenge]` 섹션 값 자체는 유지된다.

## 6. Dockerfile 의존성 점검 (원본 debian/control, debian/postinst 비교)

| 원본 | 원본 용도 | 현재 Dockerfile | 판단 |
|---|---|---|---|
| `python3`, `python3-pip`, `python3-setuptools` | 런타임 | 설치함 | OK |
| `libpam-python` | pam.py 실행 | 설치함 | OK |
| `curl \| wget` | 모델 다운로드 | `wget` | OK |
| `python3-dev`, `cmake`, `libopencv-dev` | dlib 소스 빌드 (postinst가 dlib v19.16을 `setup.py install`) | 없음 | 필요 없음: pip `dlib-bin==19.24.6` (미리 빌드된 휠) 사용 |
| pip `opencv-python` (postinst) | cv2 | `opencv-python-headless==4.10.0.84` | OK. 단 headless라 `howdy test` (cv2.imshow)는 동작 안 함 (setup.md에 기재됨) |
| pip `numpy` (postinst) | | `numpy<1.25` (1.24.4) | OK |
| Recommends: `libatlas-base-dev \| libopenblas-dev \| liblapack-dev` | dlib 빌드 시 BLAS 가속 | 없음 | 필요 없음 (dlib-bin 휠 사용) |
| Recommends: `streamer` | 코드에서 사용처 없음 | 없음 | 필요 없음 |
| pip `ffmpeg-python` + `ffmpeg` | `recording_plugin = ffmpeg` 일 때만 | 없음 | 기본값 opencv만 쓰므로 생략 가능. ffmpeg 플러그인을 쓰려면 추가 필요 |
| `v4l2` 파이썬 모듈 | `recording_plugin = pyv4l2` 일 때만 | 없음 | 위와 같음 |
| `pam-auth-update --package` + `src/pam-config/howdy` | PAM 등록 | sed로 `/etc/pam.d/sudo` 에만 추가 | 의도된 차이 (컨테이너 sudo에만 적용) |
| 모델 3종 (`dlib-data/install.sh`) | | 3종 + 68점 모델 | OK (68점은 표정용 추가) |

결론: **기본 설정(opencv 플러그인)으로 sudo 데모를 돌리는 데 빠진 의존성은 없다.** ffmpeg/pyv4l2 플러그인은 지원 범위 밖으로 둔다.

참고: 원본 `.travis.yml` 은 deb 패키지 빌드 기반이고 travis-ci.org는 종료된 서비스라 동작하지 않는다. CI는 GitHub Actions로 새로 만든다.

## 7. 챌린지 연동 시 수정할 파일·위치 요약

| 파일 | 위치 | 수정 내용 | 담당 브랜치 |
|---|---|---|---|
| `src/config.ini` | 파일 끝 | `[challenge]` 섹션 추가 (enabled=false, count=2, timeout=5.0, hold_frames=3) | feature/challenge-config |
| `src/compare.py` | 106-117 (config 읽기 부근) | `[challenge]` 값을 fallback 지정해서 읽기 | feature/challenge-config |
| `src/compare.py` | 247 블록 안, 281 앞 | enabled면 `challenge.run(video_capture.internal, ...)`, 실패 시 `sys.exit(14)`. challenge import는 enabled일 때만 | feature/challenge-config |
| `src/pam.py` | 73과 74 사이 (status 13 다음) | `elif status == 14:` → 영어 메시지, syslog, `PAM_AUTH_ERR` (python2 문법) | feature/challenge-config |
| `src/challenge.py` | 신규 | `run(cap, n=2, timeout=5.0, hold=3) -> bool` 구현 | feature/docker-challenge (다른 팀원) |
| `Dockerfile` | 3) 모델 다운로드 | 68점 모델은 이미 받고 있음. 변경 없음 | - |
| `tests/` | 신규 | config fallback, 분기, pam 14 처리 단위 테스트 | feature/challenge-config |
| `README.md`, `docs/setup.md` | | 설정 옵션, 종료 코드 14 문서화 | feature/docs-readme |
