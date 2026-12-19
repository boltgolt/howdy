![](https://boltgolt.nl/howdy/banner.png)

<p align="center">
	<a href="https://github.com/boltgolt/howdy/releases">
		<img src="https://img.shields.io/github/release/boltgolt/howdy.svg?colorB=4c1">
	</a>
	<a href="https://github.com/boltgolt/howdy/graphs/contributors">
		<img src="https://img.shields.io/github/contributors/boltgolt/howdy.svg?style=flat">
	</a>
	<a href="https://aur.archlinux.org/packages/howdy">
		<img src="https://img.shields.io/aur/votes/howdy?color=4c1&label=aur%20votes">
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
sudo apt install howdy-gtk
```

This  installs Howdy together with its graphical interface. Once installed, run this command to use the installation wizard:

```
howdy-gtk
```

### Debian

Download the .deb file from the [Releases page](https://github.com/boltgolt/howdy/releases) and install it with apt from the folder you downloaded it to:

```
sudo apt install ./howdy_*.deb
```

### Arch Linux

Install the `howdy` package from the AUR. For AUR installation instructions, take a look at this [wiki page](https://wiki.archlinux.org/index.php/Arch_User_Repository#Installing_packages).

You will need to do some additional configuration steps. Please read the [ArchWiki entry](https://wiki.archlinux.org/index.php/Howdy) for more information.

### Fedora

The `howdy` package is available as a [Fedora COPR repository](https://copr.fedorainfracloud.org/coprs/alvarogarinf/howdy/), install it by simply executing the following commands in a terminal:

```
sudo dnf copr enable alvarogarinf/howdy
sudo dnf --refresh install howdy
```

See the link to the COPR repository for detailed configuration steps.

### openSUSE

Go to the [openSUSE wiki page](https://en.opensuse.org/SDB:Facial_authentication) for detailed installation instructions.

### Building from source

If you want to build Howdy from source, a few dependencies are required.

#### Dependencies

- Python 3.10 or higher
  * pip
  * setuptools
  * wheel
- meson version 0.61 or higher
- ninja
- INIReader (can be pulled from git automatically if not found)
- libevdev

To install them on Debian/Ubuntu for example:

```
sudo apt-get update && sudo apt-get install -y \
python3 python3-pip python3-setuptools python3-wheel \
cmake make build-essential \
libpam0g-dev libinih-dev libevdev-dev python3-opencv \
python3-dev libopencv-dev
```

#### Build

```sh
pip install dlib
meson setup build howdy
meson compile -C build
```

You can also install Howdy to your system with `meson install -C build`.

The optional GTK interface is a separate project, built the same way:

```sh
meson setup build-gtk howdy-gtk
meson compile -C build-gtk
```

## Setup

After installation, Howdy needs to learn what you look like so it can recognise you later. Run `sudo howdy add` to add a face model.

If nothing went wrong we should be able to run sudo by just showing your face. Open a new terminal and run `sudo -i` to see it in action. Please check [this wiki page](https://github.com/boltgolt/howdy/wiki/Common-issues) if you're experiencing problems or [search](https://github.com/boltgolt/howdy/issues) for similar issues.

If you're curious you can run `sudo howdy config` to open the central config file and see the options Howdy has to offer. On most systems this will open the nano editor, where you have to press `ctrl`+`x` to save your changes.

## CLI

The installer adds a `howdy` command to manage face models for the current user. Use `howdy --help` or `man howdy` to list the available options.

Usage:
```
howdy [-U user] [-y] command [argument]
```

| Command   | Description                                   |
|-----------|-----------------------------------------------|
| `add`     | Add a new face model for a user               |
| `clear`   | Remove all face models for a user             |
| `config`  | Open the config file in your default editor   |
| `disable` | Disable or enable howdy                       |
| `list`    | List all saved face models for a user         |
| `remove`  | Remove a specific model for a user            |
| `set`     | Set a specific config value                   |
| `snapshot`| Take a snapshot of your camera input          |
| `test`    | Test the camera and recognition methods       |
| `version` | Print the current version number              |

### Intel IPU3 monochrome cameras

Use the `ipu3` recording plugin when the Intel IPU3 CIO2 capture node exposes
packed monochrome Y10 (`ip3y`). This plugin requires `media-ctl` and `v4l2-ctl`
(from `v4l-utils` on Ubuntu) and kernel support for the camera. Set
`device_path` to the camera's CIO2 video node, preferably using its persistent
symlink under `/dev/v4l/by-path/`. The plugin follows the media graph to the
connected sensor.

The Surface Laptop 1 OV7251 has been tested with Ubuntu 24.04 and the
linux-surface kernel. Use these settings under `[video]` as a starting point.

```ini
device_path = /dev/v4l/by-path/pci-0000:00:14.3-video-index2
recording_plugin = ipu3
force_emitter = true
rotate = 5
raw_black_level = 16
```

Start with `rotate = 0` on other hardware. Use `rotate = 5` if the preview is
upside down, as it is on the tested Surface Laptop 1. Set `force_emitter = true`
when the driver exposes the `strobe_output_enable` control. With the default
`false`, Howdy leaves that control alone and can still capture frames.

The default `frame_width` and `frame_height` of `-1` use the active sensor
size. Set a width, height, or positive `device_fps` to request a different mode.
`exposure` and `analogue_gain` use the sensor's V4L2 control units. Their
default of `-1` leaves the corresponding settings to the driver.

To test another camera:

1. Use `media-ctl -d /dev/mediaN -p` to find the sensor and its linked CIO2 video
   node. The sensor must expose the monochrome `Y10_1X10` media bus format.
2. Use `v4l2-ctl -d /dev/videoN --list-formats` on that node to check for `ip3y`.
   Set `device_path` and `recording_plugin = ipu3` in Howdy's configuration.
3. Run `sudo howdy test` to check that the preview opens and shows an upright
   image. Close it and open it again to check that the camera was released.
4. When reporting results, include the device model, kernel version, sensor
   name, reported format and any error message. Face images and enrollment
   files are unnecessary.

## Contributing [![](https://img.shields.io/travis/boltgolt/howdy/dev.svg?label=dev%20build)](https://github.com/boltgolt/howdy/tree/dev) [![](https://img.shields.io/github/issues-raw/boltgolt/howdy/enhancement.svg?label=feature+requests&colorB=4c1)](https://github.com/boltgolt/howdy/issues?q=is%3Aissue+is%3Aopen+label%3Aenhancement)

The easiest ways to contribute to Howdy is by starring the repository and opening GitHub issues for features you'd like to see. If you want to do more, you can also [buy me a coffee](https://www.buymeacoffee.com/boltgolt).

Code contributions are also very welcome. If you want to port Howdy to another distro, feel free to open an issue for that too.

## Troubleshooting

Any Python errors get logged directly into the console and should indicate what went wrong. If authentication still fails but no errors are printed, you could take a look at the last lines in `/var/log/auth.log` to see if anything has been reported there. There may also be logs under `journalctl -b | grep howdy`.

Please first check the [wiki on common issues](https://github.com/boltgolt/howdy/wiki/Common-issues) and
if you encounter an error that hasn't been reported yet, don't be afraid to open a new issue.

## A note on security

This package is in no way as secure as a password and will never be. Although it's harder to fool than normal face recognition, a person who looks similar to you, or a well-printed photo of you could be enough to do it. Howdy is a more quick and convenient way of logging in, not a more secure one.

To minimize the chance of this program being compromised, it's recommended to leave Howdy in `/lib/security` and to keep it read-only.

DO NOT USE HOWDY AS THE SOLE AUTHENTICATION METHOD FOR YOUR SYSTEM.
