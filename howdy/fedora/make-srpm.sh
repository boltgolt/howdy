#!/bin/bash
# Build one SRPM from the current git checkout.
#
#   make-srpm.sh [howdy.spec|python-dlib.spec] [outdir]
#
# howdy.spec: the version comes from the newest v* tag, so a tagged release
# builds as 3.0.2-<Release> and a commit past it as 3.0.2^12.gabcdef0-<Release>
# (sorts after the release, before the next one). Release stays as in the
# spec. The source tarball is the git tree itself, so what is built is
# exactly what is checked out, plus the Fedora-only patches in this directory.
# python-dlib.spec: the version stays in the spec; sources are downloaded.
# Needs: git, rpm-build, rpmdevtools (spectool).
set -euo pipefail

spec=$(basename "${1:-howdy.spec}")
outdir=$(realpath -m "${2:-.}")
here=$(cd "$(dirname "$0")" && pwd)
root=$(git -C "$here" rev-parse --show-toplevel)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/SOURCES" "$outdir"
cp "$here/$spec" "$work/$spec"
# local sources and patches named in the spec live next to it
cp "$here"/*.patch "$here"/README.fedora "$work/SOURCES/"

if [ "$spec" = howdy.spec ]; then
    if desc=$(git -C "$root" describe --tags --match 'v[0-9]*' --abbrev=7 HEAD 2>/dev/null); then
        desc=${desc#v}
        case "$desc" in
            *-*-g*)                       # v3.0.2-12-gabcdef0 -> 3.0.2^12.gabcdef0
                base=${desc%%-*}; rest=${desc#*-}
                version="${base}^${rest%%-*}.${rest#*-}" ;;
            *)  version=$desc ;;          # v3.0.2 -> 3.0.2
        esac
    else                                  # no tag reachable (shallow clone)
        base=$(sed -n 's/^Version:[[:space:]]*//p' "$work/$spec")
        version="${base}^$(date -u +%Y%m%d).g$(git -C "$root" rev-parse --short=7 HEAD)"
    fi
    sed -i "s/^Version:.*/Version:        $version/" "$work/$spec"
    git -C "$root" archive --format=tar.gz --prefix="howdy-$version/" \
        -o "$work/SOURCES/howdy-$version.tar.gz" HEAD
    echo "howdy version $version"
fi

# Remote sources: the dlib model files, or the dlib sdist
spectool -g -C "$work/SOURCES" "$work/$spec"
rpmbuild -bs --define "_topdir $work" --define "_sourcedir $work/SOURCES" \
    --define "_srcrpmdir $outdir" "$work/$spec"
