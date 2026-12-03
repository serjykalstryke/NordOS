# Nord Platform Architecture

Architecture baseline established December 3, 2026.

## Purpose

NordOS is an independently managed operating system and
universal application development platform.

The operating system defines the architectural environment
in which its components operate. Individual components
must not impose their inherited platform assumptions on
NordOS.

Implementation technologies are replaceable. Architectural
contracts define the enduring identity of the platform.

## Architectural domains

NordOS separates computing into three architectural domains.

### User Space

User Space contains personal content, source documents,
preferences and user-facing application objects.

It does not serve as an executable installation environment.

The Applications directory contains non-executable .nord
objects representing installed applications.

### Application Space

Application Space contains installed executable software,
application libraries, development environments, system
services and compatibility subsystems.

Application installations and execution are managed
through authorized system interfaces.

### Kernel Space

Kernel Space contains the privileged infrastructure
responsible for kernel operation and hardware interaction.

Ordinary users and applications do not receive unrestricted
access to this domain.

## Architectural interfaces

The Nord User API mediates authorized interactions between
User Space and Application Space.

The Nord Kernel API mediates authorized platform operations
and capabilities between Application Space and Kernel Space.

These are architectural contracts. Their enforcement must
be supported by the underlying operating-system security
and isolation mechanisms.

## Nord Application Objects

The .nord extension is reserved for non-executable
representations of registered applications.

A Nord Application Object identifies an application through
declarative information, including:

- Registered application identity.
- Display name.
- Icon reference.
- Description and discovery metadata.

Application objects do not contain executable entry points
or independently confer execution authority.

The Nord User API resolves the application identity against
the authoritative installation registry and initiates
authorized execution in the appropriate environment.

Native, Linux, Windows and macOS applications share this
user-facing representation.

Installing an application publishes its application object.

Updating an application preserves its registered identity.

Uninstalling an application removes its application object
and registration without deleting personal documents.

## Developer Mode

Developer Mode exposes appropriate Application Space
resources for authorized development and inspection.

Kernel Space remains protected.

Developer Mode does not automatically grant unrestricted
privileged execution or bypass resource authorization.

## Execution environments

Application Space distinguishes the following environments:

- Nord Native Environment.
- Nord Linux Subsystem.
- Nord Windows Subsystem.
- Nord Darwin Subsystem.

Each environment maintains its own execution requirements,
libraries and runtime compatibility contracts.

The native Nord environment remains distinct from foreign
application compatibility environments, even when the host
and a subsystem use related underlying technologies.

## Nord Platform Contract

The Nord Platform Contract is the shared, versioned,
machine-readable architectural authority consumed by
Nord installation, packaging and maintenance infrastructure.

It defines:

- Filesystem organization and resource ownership.
- Permitted installation destinations.
- Application identity and registration.
- System Library interfaces and compatibility.
- Subsystem boundaries.
- Service registration.
- Resource authorization.
- Protected platform resources.
- Boot, deployment and recovery requirements.

The concrete schema and implementation mechanisms remain
subject to engineering design.

## Infrastructure responsibilities

- Forge produces software artifacts and system compositions.
- Thor manages package installation and lifecycle.
- Heimdall maintains system integrity and coordinated updates.
- Bifrost manages compatibility environments.
- Nord Installer provides the graphical installation experience.

All infrastructure must conform to the Platform Contract.

## Technology independence

Existing open-source projects may be adopted, adapted,
forked or replaced according to NordOS requirements.

No specific kernel, compatibility engine, virtualization
technology, archive implementation or storage mechanism
is mandated by this architecture.
