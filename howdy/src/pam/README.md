# Howdy PAM module

## Requirements

This module depends on `INIReader` and `libevdev`.
They can be installed with these packages:

```
Arch Linux - libinih libevdev
Debian     - libinih-dev libevdev-dev
Fedora     - inih-devel libevdev-devel
OpenSUSE   - inih libevdev-devel
```

If your distribution doesn't provide `INIReader`,
it will be automatically pulled from git at the subproject's pinned version.

## Build

``` sh
meson setup build
ninja -C build # or meson compile -C build
```

## Install

``` sh
meson install -C build
```

Add the following line to your PAM configuration (/etc/pam.d/your-service):

``` pam
auth  sufficient  pam_howdy.so
```

The `workaround` option from the config file can be overridden for a single service:

``` pam
auth  sufficient  pam_howdy.so  workaround=native
```

For `su` and similar services, PAM's target user is the account being switched
to (often `root`), while the enrolled face belongs to the original caller.
Use `auth_user=ruser` to select the model using `PAM_RUSER` instead:

``` pam
auth  required  pam_howdy.so  auth_user=ruser
auth  required  pam_unix.so
```

This option is opt-in. Only enable it for a trusted service that sets
`PAM_RUSER` to the authenticated original user. If `PAM_RUSER` is missing,
Howdy returns an authentication error rather than falling back to the target
user's model.
