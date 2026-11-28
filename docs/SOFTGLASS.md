# Nord SoftGlass in Nord Write

Nord Write 0.2.1 pilots the component stylesheet alongside the Nord HIG v0.12. Boreal is the initial palette. Arctic and Tundra use the same controls and layouts. The Boreal, Arctic and Tundra control sheets guided the color families, relief and illumination. The Nord Write example guided the relationship between the tool surfaces and the manuscript.

## Materials and ownership

| Part of the implementation | Where it lives | Candidate for the shared toolkit |
| --- | --- | --- |
| Eight source pigments per palette, semantic foregrounds, appearance and reduced effects | `native/appearance.cpp`, `appearance.h` | Resolve roles from the selected palette and appearance. Provide a separate foreground for illuminated controls and another for the dark navigation rail. Let system preferences provide the defaults. |
| Resin, recessed fields, frosted housing and opaque paper | `Appearance::drawMaterial` | Accept a rectangle, radius and material state. Paint the receiving well, vary the bevel with the contour, light from the upper left, and light an engaged control from within. Cache by device geometry and state. Invalidate on appearance changes. |
| Buttons, dropdowns, text fields and embedded symbols | `native/workspace_controls.h` | Preserve the native control's input, text and selection behavior. Draw the material around that behavior. Apply a crisp mask and a small offset reflection for a recessed symbol. |
| Application symbols and window actions | `native/workspace_icons.h`, `native/window-symbols/`, `native/writing_header.h` | The shared window decoration can own the standard window symbols. Keep writing-specific glyphs and action bindings in the editor. |
| Project selection, emphasis, reading and Focus Mode | `native/editor.cpp`, `native/emphasis.h` | The application owns the meaning of state. Its current selection or document content tells a control when to illuminate. |

The painter uses a local approximation of translucent resin over the window's own surfaces. Edge shading follows the rounded silhouette at the output scale. A shallow contact edge grounds each control in its housing. The rail has a diffuse tint. The manuscript has an opaque surface with a separate ink role. Compositor backdrop blur and optical sampling of other windows remain platform work.

## State and illumination

An available momentary action has a raised face. A pointer or keyboard press seats it in the well. Release returns it to rest. Hover has a softer response than a selected latch. A selected module or writing also carries a geometric marker. Focus draws an independent outline, including around an already engaged button. Selection, hover, keyboard focus, and availability must stay independent when moving these components into Cutefish.

For a future slider, fader or dial, take the current value from the underlying setting. Normalize it across the supported range, then increase emission across the **whole control body** toward maximum. Keep the position and numeric readout available. Mute brings the emission to zero while retaining the position. The writing app currently uses discrete choices for font size and alignment. A continuous-value painter and its tests belong with the first actual continuous control.

## Supplied window artwork

The five SVG masters in `native/window-symbols/` are the artwork supplied for this project. At build time `make-masks.py` keeps the original glyph paths, round joins and relative geometry. It removes the illustrated backing from the mask so the native painter can apply each palette's material once. Minimize, Maximize, Restore and Close use those masks in the windowed editor. The maximize/restore mark follows the state acknowledged by the compositor. The appliance and fullscreen Focus Mode omit the desktop title bar. The tiling mark is packaged with the other symbols for a compositor that owns window arrangement.

## Accessibility and handoff checks

Palette and appearance preferences live in `$XDG_CONFIG_HOME/nord-write/appearance.conf` with the usual fallback to `~/.config`. The renderer also recognizes `ReduceTransparency` and `ReduceMotion` in that file. Reduced transparency uses opaque faces. Reduced motion suppresses movement of the embedded mark. The existing GTK animation preference supplies a default when the app has no motion override.

To adopt the pilot in a second app, move the palette resolver, material painter and native control subclasses to the toolkit first. Keep document storage, writing glyphs and application command handlers in Nord Write. Route appearance changes through a shared preferences service, and use the same state names and keyboard paths in both clients. Before replacing the pilot, render all three palettes in light and dark at 1× and 2×, exercise focus and press using the keyboard, and compare visible glyphs against their actual composited backgrounds. Check a compact window and a restored window at the same size as its maximized state. The release source includes a regression test for the latter.
