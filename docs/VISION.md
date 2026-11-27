NordOS — Architectural Layer Boundaries
Core architectural principle
NordOS consists of three distinct architectural spaces. No space may access the internal resources of another by default. Cross-boundary interactions occur through defined interfaces that expose explicitly authorized capabilities.

Each space has its own responsibilities and implementation details. Those details remain independent of the other spaces wherever possible.
User Space
Personal content · Registered applications · User environment


Nord User API
Authorized access to user resources

Application Space
NordOS


Linux


Windows


macOS



Applications · Frameworks · Libraries · Services · Compatibility


Nord System API
Authorized system capabilities and kernel adapters

Kernel Space
Hardware · Drivers · Memory · Scheduling
Internal structures never exposed through the GUI



1. User Space
The human-facing environment of NordOS, containing personal content, user preferences and registered application objects.

Applications are represented independently of their underlying installation structure or execution environment.

Nord User API governs interactions between User Space and Application Space, including:
- Document and project access.
- Content discovery and organization.
- Application registration and launching.
- User preferences and notifications.
- Authorization to access personal resources.
2. Application Space
Contains the software and infrastructure necessary to operate NordOS.

The NordOS environment within Application Space contains native applications, Nord Toolkit, frameworks, libraries, system services, the desktop shell and compositor.

Additional execution environments support other application platforms.

Developer Mode explicitly exposes Application Space and permits authorized inspection and modification.

Nord System API governs access to kernel-backed capabilities, including graphics, networking, hardware management, storage and system updates.
3. Kernel Space
Responsible for low-level execution, hardware management, drivers, memory and system resources.

Kernel Space remains inaccessible through the graphical user interface, including in Developer Mode. Applications obtain authorized capabilities through the Nord System API.

Kernel-specific adapters allow the underlying kernel to be replaced without fundamentally changing the Nord application architecture.
4. Architectural enforcement
These boundaries must be enforced through actual operating system permissions, process isolation and capability authorization—not simply through hidden directories or API conventions.

The initial Linux implementation will distinguish User Space and Application Space as logical and security domains within conventional Linux userspace.
5. Implementation milestone
TypewriterOS will serve as the first complete reference implementation of this architecture.

We will establish and validate the three spaces, their APIs, their security boundaries and their system services before expanding into the full NordOS desktop environment.

The exact filesystem layout, API signatures and underlying security mechanisms remain implementation decisions.
