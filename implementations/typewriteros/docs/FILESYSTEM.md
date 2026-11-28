# NordOS Filesystem Architecture

## User Space

/UserSpace/Home/<username>

Contains personal files and user-facing application references.

Standard directories:
- Applications
- Documents
- Downloads
- Pictures
- Music
- Videos
- Games

Games are applications presented under a separate category.

## Application Space

/ApplicationSpace/NordOS

Contains native application payloads and system resources.

/ApplicationSpace/Linux

Reserved for the independent Linux application runtime.
The initial TypewriterOS implementation does not use this runtime.

User-facing .app packages resolve to application payloads
through the native execution adapter.

## Kernel Space

/KernelSpace

Reserved for the future kernel abstraction layer.
The Debian kernel and hardware infrastructure remain unchanged.

## Transitional implementation

Conventional filesystem aliases preserve Debian compatibility.

User and Kernel APIs, application lifecycle management,
dependency resolution and runtime isolation are future work.

Deleting a user-facing application reference will eventually
request managed removal of its application payload.
This behavior is not implemented yet.
