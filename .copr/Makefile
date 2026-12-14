# COPR "make srpm" entry point. COPR runs, from the package subdirectory
# (howdy/fedora) inside a mock chroot with network access:
#
#     make -f <repo>/.copr/Makefile srpm outdir="<outdir>" spec="<spec>"
#
# Everything real happens in howdy/fedora/make-srpm.sh so CI can run the
# same script. See howdy/fedora/README.md.
spec   ?= howdy.spec
outdir ?= $(CURDIR)
# repository root, from this Makefile's own path (git is not installed yet)
ROOT   := $(abspath $(dir $(lastword $(MAKEFILE_LIST)))..)

srpm:
	dnf -y install git rpm-build rpmdevtools
	$(ROOT)/howdy/fedora/make-srpm.sh "$(spec)" "$(outdir)"
