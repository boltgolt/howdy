# Howdy on Fedora

Fedora packages are built from this directory. `howdy.spec` packages the
CLI, the PAM module, the dlib face models (`howdy-data`) and the SELinux
module (`howdy-selinux`); `python-dlib.spec` packages the `dlib` Python
module that Fedora itself does not ship.

The specs, patches and `README.fedora` come from
[alvarogarinf/howdy-fedora](https://github.com/alvarogarinf/howdy-fedora),
the recipe behind the COPR the main README links, so users of that COPR
get a plain upgrade when builds move here.

## Installing

    sudo dnf copr enable alvarogarinf/howdy
    sudo dnf install howdy

Then follow [README.fedora](README.fedora) (also installed as
`/usr/share/doc/howdy/README.fedora`): camera setup, enrolling, the one
PAM line to add yourself, SELinux, and what this package does not support.
The package never edits `/etc/pam.d`.

## How the packages are built

`make-srpm.sh` turns the git checkout into an SRPM: the version comes from
the newest `v*` tag reachable from the built commit, the source tarball is
`git archive` of the tree, the dlib model files are downloaded from
davisking/dlib-models at a pinned commit, and the patches in this
directory are applied on top. A build at tag `v3.0.2` is `3.0.2-2`
(Release stays as in the spec); a commit after the tag is
`3.0.2^12.gabcdef0-2`. Release tags live on `master`, so a build from
`dev` carries the previous release's number (`3.0.1^73.g15329d6-2`
today), which sorts below the current release: releases are built from
their tag, never from the tip of `dev`. `.copr/Makefile` at the
repository root is COPR's entry point and calls the same script.

The GitHub workflow `fedora.yml` builds both packages in a Fedora
container on every pull request that touches packaging, then installs
them in a clean container and checks that the CLI runs as a user, the PAM
module loads with the paths it was compiled with, `/etc/howdy` stays
user-readable, `import dlib` works and the rubberstamp patches behave. It
cannot test a real face.

### Patches

`*.patch` files here change the tree being built and apply only to the
Fedora package. Each one says why it exists. When upstream merges the same
fix, delete the `Patch` line in the same commit; otherwise `%autosetup`
fails and the build stops, which is the point.

## COPR setup, one time (about ten minutes)

Any Fedora account can own a COPR project; nothing needs to be installed
in this repository and no token is stored anywhere. These steps wire an
existing project (such as `alvarogarinf/howdy`) to this tree.

1. In the project, add two packages of type **SCM** (web UI, or
   `copr-cli` with the lines below): clone URL
   `https://github.com/boltgolt/howdy`, committish `master` (the released
   code, so a manual "Rebuild" in COPR can never produce a version below
   the last release), subdirectory `howdy/fedora`, SRPM build method
   **make srpm**, spec file `howdy.spec` and `python-dlib.spec`,
   "Auto-rebuild" on. Tick "Follow Fedora
   branching" in the project settings so a new Fedora release gets the last
   build copied in.

       copr-cli add-package-scm <owner>/howdy --name howdy --clone-url https://github.com/boltgolt/howdy \
           --commit master --subdir howdy/fedora --spec howdy.spec --method make_srpm --webhook-rebuild on
       copr-cli add-package-scm <owner>/howdy --name python-dlib --clone-url https://github.com/boltgolt/howdy \
           --commit master --subdir howdy/fedora --spec python-dlib.spec --method make_srpm --webhook-rebuild on
       copr-cli build-package <owner>/howdy --name python-dlib     # once; rebuild only when its spec changes
       copr-cli build-package <owner>/howdy --name howdy

2. In the project's **Settings / Integrations** copy the GitHub webhook
   URL and append the package name: `.../webhooks/github/<id>/<uuid>/howdy/`
   (tags here are `v3.0.2`, not `howdy-3.0.2`, so COPR needs the name).
3. In this repository, **Settings / Webhooks / Add webhook**: that URL,
   content type `application/json`, "Let me select individual events",
   tick only **Branch or tag creation**. This is the only step that needs
   the repository owner.

From then on every pushed `v*` tag is built at that tag and published
when the build succeeds. The recipe has to be in the tagged commit: `dev`
must have reached `master` before the tag, or the build fails on the
missing `.copr/Makefile` and nothing is published. What stays manual: enabling the chroot of a new
Fedora release in the project (COPR does not do that by itself),
rebuilding `python-dlib` when its spec changes or a Fedora release brings
a new Python, and testing a real face before users get it.
