# Nord Write for TypewriterOS

Nord Write is a native Cutefish writing studio. The Linux desktop package and the TypewriterOS installer run the same editor. Writing, projects, local versions and Markdown export work offline. An optional Nord Cloud account syncs the writings you choose with other clients of the same server. The service also supplies a web editor.

## Try the preview

Use the desktop package on Debian 13 amd64 with a compatible Wayland compositor. The TypewriterOS image supplies its own compositor and opens the editor fullscreen. The installer erases its destination drive. The **Try TypewriterOS with Nord Write** boot entry starts a temporary USB session.

Read the [native preview guide](docs/NATIVE_PREVIEW.md) for the writing workflow, account setup, data locations and preview limits. [The 0.1 guide](docs/ISO_PREVIEW.md) records the earlier WebKit image.

## Source responsibilities

| Area | Responsibility |
| --- | --- |
| `applications/Nord Write.app` | Application identity, bundle launcher, icon and the web companion's resources |
| `native/editor.cpp`, `native/projectpanel.cpp`, `native/versions.cpp`, `native/appearance.cpp` | Native workspace, project controls, revision panel and Nord appearance |
| `native/library.cpp`, `native/projects.cpp` | Per-user document, revision and project storage, including migration of earlier native libraries |
| `native/cloud_panel.cpp`, `native/sync.py` | Optional account controls and background synchronization against the document API |
| `cloud/nordos_cloud` | Account, document and ownership contracts, version policy, HTTP service and SQLite storage |
| `system/library`, `system/services` | Application discovery, install requests and session supervision |
| `system/platform/linux`, `native/appliance_files.cpp` | Linux accounts, boot, network, display and power integration, and the restricted writing-file picker |
| `distribution`, `overlay` | Compose the desktop package, optional server package and appliance installer |

In NordOS architectural terms the writing workspace is in User Space. The registered app, its runtime and service clients live in Application Space. This preview uses the Debian/Linux backend for execution, device access and kernel services. The writing account is unprivileged. The appliance picker presents Documents and accessible, mounted removable media. Full NordOS-wide mediation and Developer Mode remain wider operating-system work.

## Build

Use an isolated Debian 13 amd64 build machine with a matching C++20 compiler, CMake, the SQLite development headers, Python 3.13 with pip, dpkg-deb and the pinned Cutefish toolkit package. Building the boot image also uses debootstrap, grub-efi-amd64-bin, grub-common, xorriso, squashfs-tools, dosfstools, mtools and rsync. The image build downloads Debian packages.

The source archive includes the toolkit package and private service runtime wheels listed in `distribution/inputs.sha256`. From the source root, stage the Python dependencies in the project directory.

```sh
sha256sum -c distribution/inputs.sha256
python3 -m pip install --no-index --find-links inputs/wheels --no-compile --target inputs/runtime -r cloud/requirements.lock
```

To produce the two Debian packages run `python3 distribution/build-nord-packages`. To build the bootable UEFI image run `sudo ./distribution/build` in the build VM. Debian owns the system packages. The desktop package ships the matching Cutefish shared libraries privately so it can coexist with another installed toolkit version.

For native development with the matching toolkit SDK installed, build and run the library tests with CMake.

```sh
cmake -S native -B build-native -DNORD_WRITE_TESTS=ON
cmake --build build-native
ctest --test-dir build-native --output-on-failure
NORD_WRITE_SYNC_HELPER="$PWD/native/sync.py" ./build-native/editor
```

The [SoftGlass implementation notes](docs/SOFTGLASS.md) map the native material and window symbols to candidates for the shared Cutefish toolkit. The [cloud guide](cloud/README.md) documents the shared service, deployment and tests. The working tree contains no preconfigured accounts, service credentials or hosted Nord Cloud endpoint.
