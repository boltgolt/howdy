# Howdy + 랜덤 표정 챌린지 (오픈소스기초 팀 프로젝트)

> 이 저장소는 [boltgolt/howdy](https://github.com/boltgolt/howdy) v2.6.1(MIT)을 포크해 확장한 것이다.
> 원본 Howdy README는 [아래](#원본-howdy-readme)에 그대로 유지한다.

## 소개

Howdy는 Linux에서 얼굴 인식으로 `sudo` 등의 인증을 통과시키는 PAM 모듈이다.
원본은 얼굴만 일치하면 통과하므로 **출력한 사진이나 휴대폰 화면 속 사진·영상으로도 뚫릴 수 있다.**

이 프로젝트는 얼굴 인식이 성공한 뒤 **랜덤 표정 챌린지**를 추가한다.

1. 기존 Howdy 얼굴 인식 (dlib 얼굴 인코딩 비교)
2. 일치하면 4가지 표정(왼쪽 윙크 / 오른쪽 윙크 / 입 벌리기 / 미소) 중 랜덤 2개를 요구
3. 제한 시간 안에 요구한 표정을 모두 하면 인증 성공, 아니면 실패 (비밀번호 입력으로 넘어감)

표정 인식은 dlib 68점 얼굴 랜드마크 모델을 사용한다.

## 실행 방법 (Docker)

자세한 내용은 [docs/setup.md](docs/setup.md) 참고.

```bash
git clone https://github.com/nexen1020-lgtm/open_source.git
cd open_source
git checkout dev
```

테스트 (웹캠 필요 없음, 모든 OS):
```bash
docker compose run --rm test
```

데모 (웹캠 필요, Linux 호스트):
```bash
docker compose run --rm demo
```
컨테이너 안에서 (`demo` 사용자, 비밀번호 `demo`):
```bash
sudo howdy add     # 얼굴 등록
sudo ls            # 얼굴 + 표정 챌린지로 인증
```

## 설정: `[challenge]`

`/lib/security/howdy/config.ini` (저장소의 `src/config.ini`). 컨테이너 안에서는 `sudo howdy config` 로 편집한다.

```ini
[challenge]
enabled = false
count = 2
timeout = 5.0
hold_frames = 3
```

| 키 | 기본값 | 설명 |
|---|---|---|
| `enabled` | `false` | `true` 일 때만 표정 챌린지를 실행한다. `false` 이면 원본 Howdy와 동일하게 동작한다 |
| `count` | `2` | 요구할 표정 개수 (1 이상) |
| `timeout` | `5.0` | 표정 하나당 제한 시간(초, 0보다 커야 함) |
| `hold_frames` | `3` | 표정을 연속으로 유지해야 하는 프레임 수 (1 이상) |

- `[challenge]` 섹션이나 키가 없으면 위 기본값을 쓴다 (기존 config.ini도 그대로 동작).
- `enabled = true` 인데 챌린지 모듈을 불러올 수 없거나 실행 중 오류가 나면 **실패로 처리**한다 (fail closed).

## 종료 코드 14

`compare.py` 는 결과를 종료 코드로 `pam.py` 에 알린다. 원본 코드(0, 10~13)에 **14** 를 추가했다.

| 코드 | 의미 | PAM 결과 |
|---|---|---|
| 0 | 얼굴 일치 (+ 챌린지 통과 또는 비활성) | `PAM_SUCCESS` |
| 10 | 얼굴 모델 없음 | `PAM_USER_UNKNOWN` |
| 11 | 얼굴 인식 시간 초과 | `PAM_AUTH_ERR` |
| 12 | 중단 | `PAM_AUTH_ERR` |
| 13 | 영상이 너무 어두움 | `PAM_AUTH_ERR` |
| **14** | **얼굴은 일치했지만 표정 챌린지 실패** | **`PAM_AUTH_ERR`** ("Expression challenge failed") |
| 그 외 | 알 수 없는 오류 | `PAM_SYSTEM_ERR` |

코드 분석 내용은 [docs/code-analysis.md](docs/code-analysis.md) 참고.

## 제한사항

- **웹캠 데모는 Linux 호스트에서만** 동작한다. Mac / Windows Docker Desktop은 컨테이너에 웹캠을 넘길 수 없어 테스트만 가능하다. (WSL2는 usbipd-win으로 연결하는 방법을 [docs/setup.md](docs/setup.md)에 정리 중)
- **호스트 로그인은 바뀌지 않는다.** PAM 설정은 컨테이너 안의 `sudo` 에만 적용된다.
- 기본 녹화 플러그인 `opencv` 만 지원한다 (`ffmpeg`, `pyv4l2` 는 지원하지 않음).
- 표정 챌린지는 사진 공격을 어렵게 할 뿐, 비밀번호만큼 안전하지 않다. 원본 Howdy의 보안 경고가 그대로 적용된다.
- 68점 랜드마크 모델은 상업적 이용이 제한된다 ([NOTICE](NOTICE) 참고).
- 공격 테스트 계획과 결과: [docs/attack-test-plan.md](docs/attack-test-plan.md)

## 라이선스

- 원본 Howdy 및 이 저장소의 코드: MIT License ([LICENSE](LICENSE), Copyright (c) 2018 boltgolt)
- 제3자 구성요소(dlib, dlib 모델 등): [NOTICE](NOTICE)

---

# 원본 Howdy README

![](https://boltgolt.nl/howdy/banner.png)

<p align="center">
	<a href="https://travis-ci.org/boltgolt/howdy">
		<img src="https://img.shields.io/travis/boltgolt/howdy/master.svg">
	</a>
	<a href="https://github.com/boltgolt/howdy/releases">
		<img src="https://img.shields.io/github/release/boltgolt/howdy.svg?colorB=4c1">
	</a>
	<a href="https://github.com/boltgolt/howdy/graphs/contributors">
		<img src="https://img.shields.io/github/contributors/boltgolt/howdy.svg?style=flat">
	</a>
	<a href="https://www.buymeacoffee.com/boltgolt">
		<img src="https://img.shields.io/badge/endpoint.svg?url=https://boltgolt.nl/howdy/shield.json">
	</a>
</p>

Howdy provides Windows Hello™ style authentication for Linux. Use your built-in IR emitters and camera in combination with facial recognition to prove who you are.

Using the central authentication system (PAM), this works everywhere you would otherwise need your password: Login, lock screen, sudo, su, etc.

## Installation

Howdy is currently available and packaged for Debian/Ubuntu, Arch Linux, Fedora and openSUSE. If you’re interested in packaging Howdy for your distro, don’t hesitate to open an issue.

**Note:** The build of dlib can hang on 100% for over a minute, give it time.

### Ubuntu or Linux Mint

Run the installer by pasting (`ctrl+shift+V`) the following commands into the terminal one at a time:

```
sudo add-apt-repository ppa:boltgolt/howdy
sudo apt update
sudo apt install howdy
```

This will guide you through the installation.

### Debian

Download the .deb file from the [Releases page](https://github.com/boltgolt/howdy/releases) and install with gdebi.

### Arch Linux
_Maintainer wanted._

Install the `howdy` package from the AUR. For AUR installation instructions, take a look at this [wiki page](https://wiki.archlinux.org/index.php/Arch_User_Repository#Installing_packages).

You will need to do some additional configuration steps. Please read the [ArchWiki entry](https://wiki.archlinux.org/index.php/Howdy) for more information.

### Fedora
_Maintainer: [@luyatshimbalanga](https://github.com/luyatshimbalanga)_

The `howdy` package is available as a [Fedora COPR repository](https://copr.fedorainfracloud.org/coprs/luya/howdy/), install it by simply executing the following commands in a terminal:

```
sudo dnf copr enable luya/howdy
sudo dnf install howdy
```

### openSUSE
_Maintainer: [@dmafanasyev](https://github.com/dmafanasyev)_

Go to the [openSUSE wiki page](https://en.opensuse.org/SDB:Facial_authentication) for detailed installation instructions.

## Setup

After installation, Howdy needs to learn what you look like so it can recognise you later. Run `sudo howdy add` to add a face model.

If nothing went wrong we should be able to run sudo by just showing your face. Open a new terminal and run `sudo -i` to see it in action. Please check [this wiki page](https://github.com/boltgolt/howdy/wiki/Common-issues) if you've experiencing problems or [search](https://github.com/boltgolt/howdy/issues) for similar issues.

If you're curious you can run `sudo howdy config` to open the central config file and see the options Howdy has to offer. On most systems this will open the nano editor, where you have to press `ctrl`+`x` to save your changes.

## CLI

The installer adds a `howdy` command to manage face models for the current user. Use `howdy --help` or `man howdy` to list the available options.

Usage:
```
howdy [-U user] [-y] command [argument]
```

| Command   | Description                                   |
|-----------|-----------------------------------------------|
| `add`     | Add a new face model for an user              |
| `clear`   | Remove all face models for an user            |
| `config`  | Open the config file in your default editor   |
| `disable` | Disable or enable howdy                       |
| `list`    | List all saved face models for an user        |
| `remove`  | Remove a specific model for an user           |
| `snapshot`| Take a snapshot of your camera input          |
| `test`    | Test the camera and recognition methods       |
| `version` | Print the current version number              |

## Contributing [![](https://img.shields.io/travis/boltgolt/howdy/dev.svg?label=dev%20build)](https://github.com/boltgolt/howdy/tree/dev) [![](https://img.shields.io/github/issues-raw/boltgolt/howdy/enhancement.svg?label=feature+requests&colorB=4c1)](https://github.com/boltgolt/howdy/issues?q=is%3Aissue+is%3Aopen+label%3Aenhancement)

The easiest ways to contribute to Howdy is by starring the repository and opening GitHub issues for features you'd like to see. If you want to do more, you can also [buy me a coffee](https://www.buymeacoffee.com/boltgolt).

Code contributions are also very welcome. If you want to port Howdy to another distro, feel free to open an issue for that too.

## Troubleshooting

Any python errors get logged directly into the console and should indicate what went wrong. If authentication still fails but no errors are printed you could take a look at the last lines in `/var/log/auth.log` to see if anything has been reported there.

If you encounter an error that hasn't been reported yet, don't be afraid to open a new issue.

## A note on security

This package is in no way as secure as a password and will never be. Although it's harder to fool than normal face recognition, a person who looks similar to you or well-printed photo of you could be enough to do it. Howdy is a more quick and convenient way of logging in, not a more secure one.

To minimize the chance of this program being compromised, it's recommended to leave Howdy in `/lib/security` and to keep it read-only.

DO NOT USE HOWDY AS THE SOLE AUTHENTICATION METHOD FOR YOUR SYSTEM.
