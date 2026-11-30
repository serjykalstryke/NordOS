# Nord Kernel API

The Nord Kernel API implements the boundary between
Application Space and Kernel Space defined as the Nord
System API in the NordOS architectural vision.

Linux is the first supported kernel backend, not the
defining architecture of NordOS.

## Architectural responsibilities

- User Space owns personal content and the user environment.
- Application Space owns application execution and system services.
- Kernel Space provides low-level execution and hardware access.

The User API mediates access to User Space resources.
The Kernel API provides system capabilities to authorized
Application Space components.

## Implemented system capabilities

The Python implementation currently provides:

- Host architecture detection
- System information
- Process execution
- Power management
- Storage discovery
- Network management
- Default audio output volume and mute control
- Firmware detection
- Boot configuration
- Filesystem mount detection

Platform-specific implementations reside in adapters.

## Native graphics, display and input

The Kernel API is an architectural interface, not a
requirement that every capability use one programming
language, library or communication transport.

Nord Compositor provides existing native C++ interfaces
for performance-sensitive hardware capabilities.

| Capability | Native interface |
| --- | --- |
| Display configuration | display/native_display_delegate.h |
| Rendering | render/renderer.h |
| Device sessions | backend/session/session.h |
| Hardware presentation | backend/drm/drm_device_api.h |
| Input delivery | input/event_sink.h |

The Linux implementation uses DRM, EGL, libseat and libinput.

The compositor also supports headless operation for testing
without physical display hardware.

The compositor remains Application Space infrastructure.
Its platform-facing interfaces and backend implementations
form part of the native system capability boundary.

Applications ordinarily use the window system and toolkit,
rather than directly managing display hardware or input devices.

## Performance

Graphics buffers, synchronization primitives and input
events must not be routed through unnecessary Python or
serialized service calls.

Native rendering paths remain available.

## Kernel independence

Existing native interfaces are reusable foundations.

Some currently expose Linux-specific concepts, including
DRM, DMA-BUF and evdev identifiers. Their eventual
replacement or generalization will follow the requirements
of additional kernel implementations.

## Security

An interface alone does not enforce isolation.

Existing operating-system permissions and authorization
mechanisms remain authoritative.

The Python interfaces currently execute within the caller's
existing privileges.

The distribution enforces root ownership of Application
Space and denies ordinary users access to the KernelSpace
directory.

Individual User Space home directories are private to their
owners.

Distribution construction verifies these permissions using
an unprivileged account and rejects writable system payloads.

These filesystem protections do not yet confine applications
within an isolated runtime. Direct system calls, device
access and application access to user-owned content require
additional enforcement.

Privileged destructive storage operations remain under
the authority of the installation service.

## Application runtime confinement

The Linux adapter implements an isolated application
execution capability using Bubblewrap.

The initial profile provides a read-only application
payload, read-only system runtime, private writable data,
isolated process and network namespaces, restricted
devices and prevention of privilege escalation.

Confinement failure never falls back to unrestricted
application execution.

The initial profile is intended for isolated test
applications. Desktop integration, authorized document
access, GPU access and network permissions remain pending.

The existing Nord Write launch path is unchanged.

## Confined application communication

A trusted launcher can establish a private connected socket
for a confined application.

The User API session broker binds requests to the application
identity selected by the launcher. Applications cannot replace
that identity through request fields.

The initial broker permits document directory discovery and
text exports. Both remain subject to User API authorization.

Ordinary requests and responses are bounded to 64 KiB.

Larger requests may be transferred through a sealed memory file
using SCM_RIGHTS on the existing private session socket.

The broker accepts exactly one sealed descriptor with the
NORD-USER-API-FD/1 packet marker. Write, growth and shrink seals
are mandatory, along with the seal lock.

The encoded JSON request limit is 32 MiB. Existing document
content limits and authorization policies remain unchanged.

Support is advertised through
NORD_USER_API_LARGE_REQUESTS=sealed-memfd-v1.

Other operations are denied.

The broker has no public listening socket and runs without
additional operating-system privileges.

This prototype authenticates possession of a session channel,
not arbitrary host processes or individual executable files.

The runtime advertises an inherited connected session channel
using NORD_USER_API_CHANNEL=stdin-seqpacket-v1.

File descriptor zero carries the connected Unix SOCK_SEQPACKET
socket. Each request and response occupies one packet containing
UTF-8 JSON.

The transport marker is not an authentication credential.
Authorization derives from the broker's private session.

Native clients must not fall back to the legacy command-line
transport when an advertised session channel fails.

Production launcher integration and native application clients
remain pending.

## Native application execution profiles

The authoritative installed application manifest may specify
NordOSRuntimeProfile as isolated-v1.

The User API routes registered applications with this profile
through private persistent application data allocation,
session-bound API communication and kernel-enforced
runtime confinement.

User Space application references cannot override the
installed execution profile.

Isolation failures never trigger unrestricted execution.

The initial profile deliberately denies direct document
imports, host networking, GPU devices and graphical session
access. Authorized document exports use the session broker.

Applications without an explicit profile retain legacy
execution for compatibility during development. This is
a transitional profile, not an isolated runtime.

## Native SDK integration testing

The native UserApiClient in Nord Toolkit supports the
private session transport without changing its public
request interface.

The cross-repository integration probe compiles against
the actual Toolkit base library and executes through the
registered native application runtime inside Bubblewrap.

The probe verifies directory requests, authorized document
exports, denied document exports, restricted operations
and broker-bound application identity.

Run the integration suite with:

    bash system/kernel-api/tests/run-native-sdk-probe

The probe uses temporary application payloads and documents.

## Graphical session capability

Trusted runtime components can request graphical access
through the Kernel API.

The Linux adapter validates the session directory and
Wayland socket, then exposes only that socket inside the
confined runtime.

The application receives a private XDG runtime directory
and a Wayland display name.

The host session directory, session D-Bus, GPU devices
and host network remain unexposed by this capability.

The socket connection is not itself a Wayland protocol
permission filter. Compositor-side restrictions require
separate validation before enabling graphical access for
untrusted production applications.

This capability is not yet enabled in registered
application execution profiles.

## Compositor protocol isolation

Nord Compositor provides existing privileged-client
tracking, executable authorization and Wayland global
filtering.

The live compositor security probe connects from within
the confined runtime and enumerates its Wayland registry.

Ordinary window creation, shared-memory rendering and
seat protocols must remain available.

Privileged shell, screen capture, global clipboard,
virtual keyboard, computer control, foreign window
enumeration and window placement protocols must not
be advertised to the confined test application.

This is a registry visibility regression test, not a
complete compositor security audit. Request-level
authorization, executable identity and additional public
protocol behavior require separate consideration.

## GPU render capability

Trusted runtime components may independently request GPU
rendering access through the Kernel API.

The Linux adapter validates a DRM render character device,
checks ordinary user permissions and exposes only the
selected device within the confined runtime.

GPU-only workloads receive the selected render node.

Graphical GPU workloads additionally receive the associated
primary DRM device identity through a read-only nodev
mount. The primary device cannot be opened for hardware
operations.

Only selected PCI GPU discovery metadata is exposed.
The complete host sysfs tree is not mounted.

Input devices and unrelated hardware remain unexposed.

The host runtime may select a specific render device using
NORD_RENDER_NODE. Otherwise the first accessible render
node in sorted order is selected.

GPU access is denied by default. Invalid explicit
selections fail closed.

The live regression test verifies that the confined process
can open the selected render device and communicate with
its kernel driver through libdrm.

EGL, OpenGL and Skia rendering validation is separate.
This capability is not yet enabled in registered
application execution profiles.

## GPU discovery and display-control isolation

The Linux graphics adapter separates device discovery
from device access. Mesa and libdrm can identify the
compositor GPU while primary DRM device access remains
prohibited by the kernel's nodev mount enforcement.

Graphical regression tests verify the primary mount flags,
denied device opens, limited sysfs visibility and actual
hardware-accelerated frame presentation.

## Native graphical runtime validation

The native graphical integration probe builds against
the actual Nord Toolkit UI and base libraries.

It runs a native Wayland window inside the confined
runtime with graphical and GPU capabilities enabled.

Validation requires rendered and presented frames,
a current EGL context, a non-software OpenGL renderer
and an open descriptor for the selected DRM render
device.

Run the test from an active Wayland session:

    bash system/kernel-api/tests/run-native-graphics-probe

No production application profile is modified by
this integration test.

## Registered graphical runtime profile

Installed native application manifests may select one
of the following runtime profiles:

- legacy: transitional unrestricted native execution.
- isolated-v1: confined execution with a private User API
  session and private application data.
- isolated-graphical-v1: isolated execution with authorized
  Wayland and GPU capabilities.

The installed manifest is authoritative. User Space
application references cannot grant runtime capabilities.

The graphical profile retains existing filesystem and
network confinement. Direct document opening remains
unavailable until the authorized import mechanism is
implemented.

Failure to establish graphical or GPU capabilities never
causes fallback to unrestricted execution.

The live integration test exercises registered application
launch, session-bound document authorization, persistent
private data and hardware-accelerated native presentation.

## Authorized document imports

The private User API session supports authorized file
enumeration and UTF-8 document imports.

documents.files returns regular filenames in an authorized
Documents folder. documents.import_text requires permission
for the requested folder and filename.

Imports are limited to 16 MiB of UTF-8 document data.
Symlinks, traversal and nonregular files are rejected.
The original document is not modified.

For large imports, clients may request:

    "response_transport": "sealed-memfd-v1"

Responses up to 64 KiB use ordinary JSON packets.
Larger negotiated responses use an immutable memory file
transferred with SCM_RIGHTS and the packet marker:

    NORD-USER-API-RESPONSE-FD/1

The serialized response limit is 32 MiB. Responses that
exceed this limit or require an unnegotiated transport
return a bounded error.

This grants access to document contents, not the original
filesystem path or continuing access to the document.

The native C++ SDK automatically negotiates sealed responses
for document imports. It validates descriptor count, file
type, seals and size before decoding with positional reads.

Malformed responses invalidate the private session without
falling back to unrestricted CLI execution.

The production permission dialog is validated separately.

## Scoped runtime service connectivity

Confined applications retain isolated network namespaces.

Trusted launchers may grant a named service capability
through the Kernel API. The Linux adapter creates a private
Unix socket and relays traffic to a fixed service endpoint.

The initial service is nordcloud, mapped to host loopback
at TCP port 8787. Applications cannot supply destination
addresses or ports.

The socket is exposed only to the granted runtime and is
removed when execution ends. Connections and relay buffers
are bounded.

This capability grants service connectivity, not network
configuration, host network namespace access or general
Internet access. It does not replace service authentication.

Installed isolated application manifests may declare
NordOSServiceCapabilities as an array of named services.

Only declarations from verified installed manifests are
authoritative. User Space references cannot add capabilities.

Each declared service requires authorization for the
verified application identity at launch. Only an explicit
True decision grants connectivity.

Denied service access preserves isolated offline execution.
Applications cannot grant themselves service access through
the private User API session.

Grants are scoped to the current execution and are not
persisted automatically.

The production permission dialog, NordCloud client integration
and distribution packaging are separate integration steps.

## General outbound network connectivity

The Kernel API supports an optional outbound boolean
capability for confined runtime execution.

Outbound access is disabled by default and independent
of named service connectivity.

The Linux adapter creates a dedicated root-mapped user
and network namespace, configures it with slirp4netns,
and starts Bubblewrap only after the TAP device is ready.

The application runs with its original non-root identity,
zero effective capabilities and existing filesystem and
process isolation restrictions.

The network helper uses its sandbox and seccomp options.
Host loopback forwarding is disabled. DNS configuration
and certificate trust data are mounted read-only.

Initialization failure never permits unrestricted execution.

Network helpers are scoped to application execution and
are cleaned up when execution ends.

This is general outbound connectivity, potentially including
LAN destinations. It does not guarantee Internet-only
destination filtering or eliminate all network risks.

Installed isolated application manifests may declare
NordOSOutboundNetwork as a boolean property.

The default is false. User Space references cannot
override the installed declaration.

The User API requires explicit per-launch authorization
for network.outbound using the verified application
identity. Denied access preserves offline execution.

Outbound and named service permissions are independent.
Neither permission implies the other.

Confined applications cannot authorize their own network
capabilities through the private User API session.

Production permission dialogs must clearly distinguish
named service access from general outbound connectivity.

## Trusted application registration

Native application references in User Space must match the
authoritative manifest installed in Application Space.

The native runtime verifies payload path ownership, file
types and write permissions before registering an application.

Application names and versions originate from the protected
manifest rather than writable user references.

This verifies installed application identity, not the
identity of a process making a User API request.

Runtime confinement and authenticated caller identity
remain separate security requirements.

## Native validation

Validated compositor revision: 154b3a67d3d9

All 28 selected CTest entries passed across two runs,
including the isolation fixtures.

The DRM output suite completed successfully in 81.62
seconds after temporarily increasing its test timeout.

No compositor source modifications were required.

## Scope

The Kernel API serves NordOS requirements.

Existing components are retained where useful, but upstream
compatibility does not govern the architecture.

No additional abstraction is required solely to consolidate
interfaces into one library.
