# Optional Cinnamon presence companion

This prototype adds a per-session tab to Howdy GTK. It is intended for Cinnamon on X11 with systemd user services. It does not enroll users or change PAM. Any visible frontal face can delay locking. Leave idle inhibition off unless you accept that risk. Keep the desktop lock timer enabled as a fallback. The camera is sampled during inactivity and while waiting for return. No frames are saved. A camera error resets the absence timer.

## Try it

Install the patched GTK frontend using the project's normal Meson build. The companion needs Python 3, PyGObject, OpenCV, dlib, xset, Cinnamon ScreenSaver and Muffin IdleMonitor. Run these commands as the desktop user from this directory after backing up existing files.

```sh
install -Dm755 mint-presence ~/.local/bin/mint-presence
install -Dm644 mint-presence.service ~/.config/systemd/user/mint-presence.service
install -Dm644 mint-presence.desktop ~/.config/autostart/mint-presence.desktop
systemctl --user daemon-reload
systemctl --user start mint-presence
```

The default RGB device is /dev/video0. Override it in ~/.config/mint-presence-devices.json with a JSON object containing "rgb" and optionally "ir" device paths. Restart the service after changing devices. Open Howdy GTK via pkexec or sudo from that session. The settings apply to the caller regardless of model selection. The optional Polish catalog can be compiled with msgfmt pl.po into locales/pl/LC_MESSAGES/gtk.mo beside the installed Python modules.

After 8 idle seconds the service polls every 3 seconds. The 60-second timer starts on the first negative sample. Two positive samples after absence request wake. Automatic PAM prompting requires a separate Cinnamon screensaver integration consuming the short-lived mint-presence-return marker. Without this desktop hook use the standard unlock prompt. The marker is never proof of identity. No Cinnamon files are changed by this patch.

Run `/usr/bin/python3 -B -m unittest -v` here. Test lock and wake in a disposable session. To disable, stop mint-presence with systemctl --user and disable its Cinnamon autostart entry. Close and reopen Howdy after logging out and back in.
