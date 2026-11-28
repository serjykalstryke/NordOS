#pragma once
#include <ui/icon.h>
#include <string>
#include <string_view>

namespace nordwrite {

// A single optical weight for the workspace. Names follow the controls or modules they identify.
inline std::string workspaceGlyph(std::string_view name) {
    struct Shape { std::string_view name, path; };
    static constexpr Shape symbols[]{
        {"Navigator","M3 4h18v16H3z M9 4v16"},
        {"Current project","M4 5h6l2 3h8v11H4z M4 9h16"},
        {"Current writing","M5 3h10l4 4v14H5z M14 3v5h5 M8 12h8 M8 16h6"},
        {"Focus Mode","M8 4H4v4 M16 4h4v4 M4 16v4h4 M20 16v4h-4 M9 12h6"},
        {"Nord Cloud","M7 18h10a4 4 0 0 0 .4-8A5.5 5.5 0 0 0 6.8 8.8 4.6 4.6 0 0 0 7 18z"},
        {"Appearance","M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z M12 3v18"},
        {"writings","M3 5q5-2 9 1 4-3 9-1v14q-5-2-9 1-4-3-9-1z M12 6v14"},
        {"outline","M5 5v13h4 M5 10h4 M11 5h9 M11 10h7 M11 18h9"},
        {"characters","M9 11a3.4 3.4 0 1 0 0-6.8 3.4 3.4 0 0 0 0 6.8z M2 20v-1c0-7 14-7 14 0v1 M15 5c5 0 5 6 0 6 M17 14q5 0 5 6"},
        {"locations","M12 21S5 14 5 9a7 7 0 1 1 14 0c0 5-7 12-7 12z M12 12a3 3 0 1 0 0-6 3 3 0 0 0 0 6z"},
        {"world","M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z M3 12h18 M12 3c-6 5-6 13 0 18 6-5 6-13 0-18z"},
        {"timeline","M3 12h18 M6 6v6 M12 12v6 M18 6v6 M4 5h4 M10 19h4 M16 5h4"},
        {"research","M10 16a6 6 0 1 0 0-12 6 6 0 0 0 0 12z M15 15l6 6"},
        {"notes","M5 4h14v12l-5 5H5z M14 21v-6h5 M8 8h8 M8 11h6"},
        {"drafts","M6 6H3v15h13v-3 M7 3h14v14H7z M10 7h7 M10 11h5"},
        {"collections","M3 4h4v16H3z M8 4h4v16H8z M14 5l3-1 5 15-4 1z"},
        {"inspiration","M9 15c-7-5-3-12 3-12s10 7 3 12v2H9z M9 20h6"},
        {"sources","M6 3h12v18l-6-4-6 4z"},
        {"Add / edit modules","M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 17h7 M17.5 14v7"},
        {"New project","M3 6h7l2 3h9v11H3z M12 11v6 M9 14h6"},
        {"New writing","M5 4h8l4 4 M5 4v16h9 M15 15h7 M18.5 11.5v7"},
        {"Undo","M9 5 3 10l6 5 M4 10h9c9 0 9 10 0 10h-2"},
        {"Redo","m15 5 6 5-6 5 M20 10h-9c-9 0-9 10 0 10h2"},
        {"Bold","M5 4h8c7 0 7 8 0 8H8 M8 4v16 M5 20h9c7 0 7-8-1-8 M10 5v14"},
        {"Italic","M11 4h9 M5 20h9 M16 4 9 20 M15 4 8 20"},
        {"Indent","M4 5h16 M11 10h9 M11 14h9 M4 19h16 M4 9l3 3-3 3"},
        {"Outdent","M4 5h16 M11 10h9 M11 14h9 M4 19h16 M7 9l-3 3 3 3"},
        {"Find / Replace","M9 14a5 5 0 1 0 0-10 5 5 0 0 0 0 10z M13 13l4 4 M8 20h12l-3-3"},
        {"Read","M3 5q5-2 9 1 4-3 9-1v14q-5-2-9 1-4-3-9-1z M12 6v14"},
        {"Versions","M4 11a8 8 0 1 1 1 8 M4 5v6h6 M12 7v5l4 2"},
        {"Import","M12 3v12 M7 10l5 5 5-5 M4 16v4h16v-4"},
        {"Export","M12 16V4 M7 9l5-5 5 5 M4 16v4h16v-4"},
        {"Move to…","M3 5h6l2 3h9v4 M3 5v14h8 M12 16h9l-3-3 M21 16l-3 3"},
        {"Delete…","M4 6h16 M9 6V3h6v3 M6 6l1 15h10l1-15 M10 10v7 M14 10v7"},
        {"Filter writings","M10 16a6 6 0 1 0 0-12 6 6 0 0 0 0 12z M15 15l6 6"},
    };
    static const bool registered = [] {
        for (const auto& s : symbols) {
            std::string svg = R"(<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="none" stroke="white" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" d=")";
            svg += s.path; svg += R"("/></svg>)";
            cutefish::ui::Icon::registerGlyph("nord-write-"+std::string(s.name), svg);
        }
        return true;
    }();
    (void)registered;
    for (const auto& s : symbols) if (s.name == name) return "nord-write-"+std::string(name);
    return {};
}
} // namespace nordwrite
