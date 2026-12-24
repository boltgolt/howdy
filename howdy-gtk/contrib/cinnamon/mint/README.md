# Linux Mint 22.3 integration notes

These are review artifacts from a Latitude 7430 running Howdy 3.0.2, Cinnamon Screensaver 6.6.3 and Slick Greeter 2.2.6. They are outside the Howdy build. The desktop patches belong to their respective projects. Keep a working recovery session and backups. Do not replace PAM files wholesale. No installer is provided.

## Camera and models

Use a stable V4L2 by-path link for the IR camera. On this machine interface 1.2 provides IR and 1.0 provides RGB. Release the device from any VM USB filter first. Run bash camera-check.sh with the IR path to check the local 640x360 monochrome profile and three required model files. The checks are device-specific heuristics. The test does not store images. If the dlib installer fails, recover missing .dat files from the corresponding bzip2 archives in the davisking/dlib-models distribution after verifying provenance. No weights or face templates are included. Review howdy.ini.example before merging any values. Enroll and test through Howdy.

## Authentication order

The included snippets document a particular Mint stack, including its existing nullok and eCryptfs rules. Do not copy those policies to other hosts. Match the local common-auth modules, preserve account and session requirements, and recalculate every PAM jump if the stack changes. Local copies require review after PAM updates.

* common-auth.reference records the unchanged Howdy-enabled baseline.
* sudo, sudo-i, login and polkit-1 use @include local-biometric-auth in place of @include common-auth. The example shows face, one fingerprint attempt with a 10 second timeout, then password.
* In lightdm the fragment replaces @include common-auth after the existing login restrictions. Only biometric success reaches the informational pam_echo marker. Password success skips it. Failure reaches pam_deny.
* In cinnamon-screensaver the fragment shows the complete local auth section, including keyring handling. Prompting for a password first avoided a repeated authentication symptom. Empty Enter or a failed password can initiate face authentication. The original root cause was not established.

## Desktop patches

cinnamon-screensaver.patch is relative to the directory containing unlock.py. It consumes a short-lived return marker and submits one empty response to an existing empty prompt. It does not approve login. Only enable this with a reviewed PAM stack where empty input cannot grant access. Ensure automatic wake does not trigger unintended repeated attempts.

slick-greeter.patch targets the 2.2.6 source root. The informational marker only affects the transition after successful LightDM authentication. Review whether outstanding informational messages should still require acknowledgment. Build with meson setup build --prefix=/usr and ninja -C build src/slick-greeter. The separate executable path, greeter desktop entry and LightDM selection are recorded in slick-biometric.desktop and 95-local-biometric.conf. Rebuild after greeter upgrades.

The optional Broadcom 0a5c:5843 fingerprint fallback used a separate vendor TOD driver and a host timestamp workaround for fprintd. Neither is a dependency of face recognition. Driver binaries, firmware, the preload library and enrollment data are excluded.

Validate password fallback, failed authentication, camera failure and both biometric paths in an isolated environment. To revert, restore the original PAM and unlock files, remove the custom greeter selection, and stop the presence service. Use a fresh session for verification.
