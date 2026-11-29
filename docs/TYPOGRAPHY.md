# Nord Human Interface Guidelines

## Typography

Status: Approved
Date: November 29, 2026

### Brand identity

Lora is the official primary typeface of Nord Software.

Nord rejects the assumption that modern software must
use sans-serif typography. Serif typography contributes
to Nord's identity of digital naturalism, craftsmanship,
material depth and functional elegance.

### Typography hierarchy

| Role | Typeface | Weight |
|---|---|---|
| Standard interface text | Lora | 400 |
| Buttons and controls | Lora | 500 |
| Window and section titles | Lora | 600 |
| Prominent headings | Lora | 700 |
| Secondary emphasis | Lora Italic | Contextual |
| Code and technical content | Monospace | Contextual |
| User-authored documents | User's choice | User's choice |

### Implementation

Nord Toolkit defines the default interface typeface.

First-party applications inherit system typography
rather than independently specifying interface fonts.

Explicit document typography remains independent of
system typography.

Unicode fallback fonts remain available for characters
and writing systems not supported by Lora.

### Accessibility

User-selected interface fonts and font scaling must
take precedence over brand typography.

Controls must accommodate changes in text dimensions
without clipping labels or impairing functionality.

### Distribution

Lora is distributed unmodified under the SIL Open
Font License 1.1.

Nord Toolkit bundles the original typeface files,
their license and their upstream source revision.

Upstream: https://github.com/cyrealtype/Lora-Cyrillic
