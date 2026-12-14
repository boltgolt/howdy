# howdy: Windows Hello style facial authentication for Linux.
#
# Fedora packaging, built from this git tree by howdy/fedora/make-srpm.sh
# (COPR "make srpm" method, see howdy/fedora/README.md). Version is set by
# that script from the newest v* tag; the value below is only what a plain
# "rpmbuild -bs howdy.spec" with a matching tarball would use.
#
# Only the howdy/ meson project is built (CLI + PAM module). howdy-gtk is
# not built: it imports the Python "elevate" module, which Fedora lacks.
#
# Deliberate choices:
#  * The package NEVER touches /etc/pam.d. Enabling howdy in the PAM stack
#    is a conscious admin action; see README.Fedora.md.
#  * The dlib face models (public domain, davisking/dlib-models) are bundled
#    so the package works offline out of the box instead of requiring the
#    install.sh download step.
#  * Config and enrolled face models live in /etc/howdy (models in
#    /etc/howdy/models, created by "howdy add", deliberately NOT owned by
#    the package so no rpm operation can ever remove them); snapshots in
#    /var/log/howdy/snapshots.
#  * The SELinux module (login-screen camera access) is shipped in an OPT-IN
#    subpackage, howdy-selinux. Nothing requires or recommends it, so
#    installing or upgrading howdy never changes the system SELinux policy.

# dlib-models commit the bundled model files were taken from
%global modelscommit    fd81b6308a6a73d4ce08859eb2f4b628a21e27a2
%global selinuxtype     targeted

# Upstream's meson project for the CLI + PAM module lives in howdy/
%global _vpath_srcdir   howdy

Name:           howdy
Version:        3.0.2
Release:        1%{?dist}
Summary:        Windows Hello style facial authentication for Linux

# howdy itself is MIT; the bundled dlib model data files are CC0/public domain
License:        MIT AND CC0-1.0
URL:            https://github.com/boltgolt/howdy
# Made by make-srpm.sh with "git archive" of the checked-out tree
Source0:        howdy-%{version}.tar.gz
# Face recognition model data, public domain, pinned to a dlib-models commit
Source1:        https://github.com/davisking/dlib-models/raw/%{modelscommit}/dlib_face_recognition_resnet_model_v1.dat.bz2
Source2:        https://github.com/davisking/dlib-models/raw/%{modelscommit}/mmod_human_face_detector.dat.bz2
Source3:        https://github.com/davisking/dlib-models/raw/%{modelscommit}/shape_predictor_5_face_landmarks.dat.bz2

BuildRequires:  meson >= 0.61.0
BuildRequires:  ninja-build
BuildRequires:  gcc-c++
BuildRequires:  pam-devel
BuildRequires:  libevdev-devel
BuildRequires:  inih-devel
BuildRequires:  python3-devel
BuildRequires:  gettext
BuildRequires:  bzip2
# SELinux module (upstream install_selinux_module meson option)
BuildRequires:  checkpolicy
BuildRequires:  policycoreutils
BuildRequires:  selinux-policy-devel

Requires:       python3
Requires:       python3-dlib
Requires:       python3-opencv
Requires:       python3-numpy
Provides:       bundled(dlib-models)

%description
Howdy provides Windows Hello style authentication for Linux: it authenticates
you by scanning your face with the IR emitters and camera found in many
laptops, as a PAM module usable for sudo, login and other PAM-aware services.

Installing this package does NOT modify your PAM configuration; see
README.Fedora.md for the one line you must add yourself.

%package selinux
Summary:        Optional SELinux policy module letting the login screen use the camera
License:        MIT
BuildArch:      noarch
Requires:       %{name} = %{version}-%{release}
Requires:       selinux-policy-%{selinuxtype}
Requires(post): selinux-policy-%{selinuxtype}
%{?selinux_requires}

%description selinux
Upstream Howdy's SELinux policy module "howdy". It allows the display
manager greeter and the GDM lock screen (domain xdm_t) to open and
memory-map V4L2 cameras (v4l_device_t), which the targeted policy denies,
so face authentication works at the login and lock screens with SELinux
enforcing. sudo and polkit do not need it. Not installed by default.

%prep
%autosetup -n howdy-%{version}
cp howdy/fedora/README.md README.Fedora.md

%build
# install_config=false: upstream's meson only installs config.ini when the
# BUILD host has no /etc/howdy/config.ini; we install it ourselves below.
%meson \
    -Dpam_dir=%{_libdir}/security \
    -Dconfig_dir=%{_sysconfdir}/howdy \
    -Dpython_path=%{python3} \
    -Dinstall_config=false \
    -Dinstall_selinux_module=true
%meson_build

%install
%meson_install

install -D -p -m 0644 howdy/src/config.ini %{buildroot}%{_sysconfdir}/howdy/config.ini

# Bundle the public-domain dlib model files so howdy works out of the box
# (upstream expects the admin to run /usr/share/dlib-data/install.sh, which
# downloads these exact files)
for src in %{SOURCE1} %{SOURCE2} %{SOURCE3}; do
    base=$(basename "$src" .bz2)
    bzcat "$src" > %{buildroot}%{_datadir}/dlib-data/"$base"
done

# SELinux module: meson installs an uncompressed howdy.pp directly under
# packages/; Fedora's convention is packages/<policytype>/<name>.pp.bz2
install -d %{buildroot}%{_datadir}/selinux/packages/%{selinuxtype}
bzip2 -9 -c %{buildroot}%{_datadir}/selinux/packages/howdy.pp \
    > %{buildroot}%{_datadir}/selinux/packages/%{selinuxtype}/howdy.pp.bz2
rm %{buildroot}%{_datadir}/selinux/packages/howdy.pp

# Normalize odd upstream install modes
chmod 755 %{buildroot}%{_datadir}/dlib-data/install.sh
chmod 644 %{buildroot}%{_datadir}/dlib-data/Readme.md
chmod 644 %{buildroot}%{_datadir}/bash-completion/completions/howdy
# Completions are sourced, not executed; drop the shebang rpmlint trips on
sed -i "1{/^#!/d}" %{buildroot}%{_datadir}/bash-completion/completions/howdy

%check
# Every path the PAM module and CLI were configured with must be what we ship
grep -q '"%{_libdir}/howdy/compare.py"' %{_vpath_builddir}/src/pam/paths.hh
grep -q '"%{_sysconfdir}/howdy/config.ini"' %{_vpath_builddir}/src/pam/paths.hh
grep -q '"%{_sysconfdir}/howdy/models"' %{_vpath_builddir}/src/pam/paths.hh
grep -q '"%{python3}"' %{_vpath_builddir}/src/pam/paths.hh
PYTHONPATH=%{buildroot}%{_libdir}/howdy %{python3} -I -B - <<'EOF'
import sys
sys.path.insert(0, "%{buildroot}%{_libdir}/howdy")
import os, paths_factory as p
assert p.config_file_path() == "%{_sysconfdir}/howdy/config.ini"
assert str(p.user_models_dir_path()) == "%{_sysconfdir}/howdy/models"
assert str(p.snapshots_dir_path()) == "/var/log/howdy/snapshots"
for f in (p.shape_predictor_5_face_landmarks_path(),
          p.mmod_human_face_detector_path(),
          p.dlib_face_recognition_resnet_model_v1_path(),
          p.config_file_path()):
    assert os.path.isfile("%{buildroot}" + f), f
EOF

%post selinux
%selinux_modules_install -s %{selinuxtype} %{_datadir}/selinux/packages/%{selinuxtype}/howdy.pp.bz2

%postun selinux
if [ $1 -eq 0 ]; then
    %selinux_modules_uninstall -s %{selinuxtype} howdy
fi

%files
%license LICENSE
%doc README.md README.Fedora.md
%{_bindir}/howdy
%{_libdir}/security/pam_howdy.so
%dir %{_sysconfdir}/howdy
%config(noreplace) %{_sysconfdir}/howdy/config.ini
%{_libdir}/howdy/
%{_datadir}/howdy/
%{_datadir}/dlib-data/
%{_datadir}/bash-completion/completions/howdy
%{_mandir}/man1/howdy.1*

%files selinux
%license LICENSE
%{_datadir}/selinux/packages/%{selinuxtype}/howdy.pp.bz2
%ghost %verify(not md5 size mode mtime) %{_sharedstatedir}/selinux/%{selinuxtype}/active/modules/200/howdy

%changelog
* Mon Dec 14 2026 Scott Nelson <scottdnelson.coffee@gmail.com> - 3.0.2-1
- Fedora packaging in the upstream tree, built from the git checkout
- Bundle public-domain dlib model files so no post-install download is needed
- Never touch /etc/pam.d; the auth-stack line is documented, not automated
- Opt-in howdy-selinux subpackage with the login-screen camera policy module
- Check in %%check that the PAM module and CLI paths match what is shipped
