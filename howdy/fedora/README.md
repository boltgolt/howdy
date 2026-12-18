# Howdy on Fedora

Fedora packages are built from this directory. `howdy.spec` packages the
CLI and the PAM module, `python-dlib.spec` packages the `dlib` Python
module that Fedora itself no longer ships.

## Installing

    sudo dnf copr enable alvarogarinf/howdy
    sudo dnf install howdy
    sudo howdy add        # enroll your face
    sudo howdy test

The package deliberately does NOT touch your PAM configuration. To use
face authentication for a service, add this line at the top of its PAM
file, for example `/etc/pam.d/sudo`:

    auth sufficient pam_howdy.so

`sufficient` means a recognised face logs you in and anything else falls
through to the normal password prompt. Keep a root shell open the first
time you edit a PAM file. Fedora manages `/etc/pam.d/system-auth` and the
gdm files with authselect, which overwrites manual edits: either stick to
files it does not own (`sudo`, `polkit-1`), or make a custom authselect
profile (`authselect create-profile howdy -b local`, add the line under
`/etc/authselect/custom/howdy/`, `authselect select custom/howdy`).

Login and lock screen with SELinux enforcing also need the policy module:

    sudo dnf install howdy-selinux

Config lives in `/etc/howdy/config.ini`, enrolled faces in
`/etc/howdy/models` (never removed by the package), snapshots in
`/var/log/howdy/snapshots`. Both stay readable by the user (config is
0644, models are whatever `howdy add` creates, nothing is made root-only):
KDE's lock screen authenticates as the user, not root, and needs to read
them. `howdy-gtk` is not packaged: it imports the
Python `elevate` module, which Fedora does not have.

## How the packages are built

`make-srpm.sh` turns the git checkout into an SRPM: the version comes from
the newest `v*` tag (`v3.0.2` builds as `3.0.2-1`, a later commit as
`3.0.2^12.gabcdef0-1`), the source tarball is `git archive` of the tree,
and the dlib model files are downloaded from davisking/dlib-models at a
pinned commit. `.copr/Makefile` at the repository root is COPR's entry
point and calls the same script. The GitHub workflow `fedora.yml` builds
both packages in a Fedora container on every pull request that touches
packaging, then installs them in a clean container and checks that the
CLI runs, the PAM module loads and `import dlib` works. It cannot test a
real face.

## COPR setup, one time (about ten minutes)

Any Fedora account can own a COPR project; nothing needs to be installed
in this repository and no token is stored anywhere.

1. Log in at https://copr.fedorainfracloud.org/ with a Fedora account and
   create a project named `howdy` with the Fedora chroots you want
   (current releases, x86_64 and aarch64). Tick "Follow Fedora branching"
   so a new Fedora release gets the last build copied in.
2. Add two packages of type **SCM** (web UI, or `copr-cli` with the lines
   below): clone URL `https://github.com/boltgolt/howdy`, subdirectory
   `howdy/fedora`, SRPM build method **make srpm**, spec file
   `howdy.spec` and `python-dlib.spec`, "Auto-rebuild" on.

       copr-cli add-package-scm howdy --name howdy --clone-url https://github.com/boltgolt/howdy \
           --subdir howdy/fedora --spec howdy.spec --method make_srpm --webhook-rebuild on
       copr-cli add-package-scm howdy --name python-dlib --clone-url https://github.com/boltgolt/howdy \
           --subdir howdy/fedora --spec python-dlib.spec --method make_srpm --webhook-rebuild on
       copr-cli build-package howdy --name python-dlib     # once; rebuild only when its spec changes
       copr-cli build-package howdy --name howdy

3. In the project's **Settings / Integrations** copy the GitHub webhook
   URL and append the package name: `.../webhooks/github/<id>/<uuid>/howdy/`
   (tags here are `v3.0.2`, not `howdy-3.0.2`, so COPR needs the name).
   In this repository, **Settings / Webhooks / Add webhook**: that URL,
   content type `application/json`, "Let me select individual events",
   tick only **Branch or tag creation**.

From then on every pushed `v*` tag is built at that tag and published
when the build succeeds. What stays manual: enabling the chroot of a new
Fedora release in the project (COPR does not do that by itself), and
rebuilding `python-dlib` when its spec changes.
