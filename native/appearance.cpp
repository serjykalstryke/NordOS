#include "appearance.h"

#include <base/paths.h>
#include <base/settings.h>
#include <ui/color_provider.h>
#include "writing_dialog.h"
#include <ui/label.h>
#include <ui/image.h>
#include <ui/painter.h>
#include <ui/layout.h>
#include <ui/segmented_control.h>
#include <ui/theme.h>
#include <ui/window.h>

#include <algorithm>
#include <cmath>
#include <map>
#include <tuple>
#include <vector>
#include <array>
#include <cstdlib>
#include <filesystem>

namespace nordwrite {
namespace ui = cutefish::ui;
namespace base = cutefish::base;
using ui::Color;

namespace {
struct Palette {
    const char* name;
    unsigned light, mid, stone, dark, mainAccent, soft, earth, atmosphere;
};

// Nord HIG v0.12, §3. Roles are derived from these pigment families so
// text, selection and focus retain contrast on both sides of the palette.
constexpr std::array palettes{
    Palette{"Boreal", 0xE7E9E5, 0xCDD4CF, 0x9EA9A2, 0x343E3B, 0x526C60, 0x91A68A, 0x9C8875, 0xA5C4CB},
    Palette{"Arctic", 0xE5E9EF, 0xCDD8DF, 0x97A7B5, 0x343F4B, 0x587B91, 0xA3B5A4, 0xB4A493, 0xA5CAD7},
    Palette{"Tundra", 0xE9E6DE, 0xD5D3C9, 0xABA99C, 0x3C403C, 0x637763, 0xA2AE91, 0xA18B77, 0x9DB5BA}
};
constexpr std::array modes{"System", "Light", "Dark"};

Color mix(Color a, Color b, double t) {
    auto channel = [t](int x, int y) { return static_cast<uint8_t>(std::lround(x + (y - x) * t)); };
    return {channel(a.r,b.r), channel(a.g,b.g), channel(a.b,b.b), 255};
}
Color blend(unsigned first, unsigned second, int amount) {
    return mix(Color::rgb(first), Color::rgb(second), amount / 100.);
}

struct Roles {
    Color paper, matte, rail, border, ink, secondary, accent, selectedText;
    Color surface, well, navigation, navText, navMuted, navSelection;
    Color emission, pigment, atmosphere, engraved, focus, rim, shadow, success;
};

// Raise chroma in the active material using a pigment from each source
// palette. Inactive buttons are intentionally closer to the local housing.
Color illuminate(unsigned pigment, unsigned light) {
    auto c = Color::rgb(pigment);
    const double mean = (c.r + c.g + c.b) / 3.;
    auto channel = [mean](double v) {
        return static_cast<uint8_t>(std::clamp(std::lround(mean + (v - mean) * 2.85 + 23.), 0L, 255L));
    };
    return mix({channel(c.r),channel(c.g),channel(c.b),255}, Color::rgb(light), .105);
}

Roles colors(const Palette& p, bool dark) {
    Roles r;
    const auto light = Color::rgb(p.light), mid = Color::rgb(p.mid), darkStone = Color::rgb(p.dark);
    const auto charcoal = blend(p.dark, 0, 55);
    const auto pigment = p.name == std::string_view("Arctic") ? p.atmosphere
                       : p.name == std::string_view("Tundra") ? p.earth : p.soft;
    r.emission = illuminate(pigment, p.light);
    // The resin absorbs a little of the main color even when its light is
    // off. Tundra's earth pigment shifts its optical body toward amber.
    const Color bodyTint = illuminate(p.name == std::string_view("Tundra") ? p.earth : p.mainAccent, p.mid);
    r.pigment = mix(bodyTint,Color::rgb(p.mainAccent),.28);
    r.atmosphere = Color::rgb(p.atmosphere);
    r.engraved = charcoal;
    r.paper = dark ? blend(p.dark, 0, 32) : mix(Color::rgb(0xFBF3E4), light, .20);
    r.matte = dark ? blend(p.dark, 0, 52) : mix(mid, Color::rgb(p.mainAccent), .08);
    r.rail = dark ? darkStone : mix(mid, light, .58);
    r.ink = dark ? light : blend(p.dark, 0, 36);
    r.secondary = dark ? blend(p.light, p.stone, 60) : blend(p.dark, p.stone, 5);
    r.border = dark ? blend(p.stone,p.dark,22) : blend(p.stone,p.dark,50);
    r.accent = dark ? mix(r.emission,light,.23) : blend(p.mainAccent,p.dark,62);
    r.selectedText = dark ? charcoal : Color::rgb(0xFAF9F4);
    r.surface = dark ? blend(p.dark,p.mainAccent,9) : mix(light,r.pigment,.16);
    r.well = dark ? mix(charcoal,darkStone,.20) : blend(p.stone,p.mid,64);
    const Color deep = mix(darkStone,r.pigment,.26);
    r.navigation = mix(deep,charcoal,dark ? .62 : .18);
    r.navSelection = mix(r.navigation,r.emission,dark ? .19 : .15);
    r.navText = mix(light,Color::rgb(0xFFFFFC),.65);
    r.navMuted = mix(light, mid, .34);
    r.focus = dark ? blend(p.atmosphere,p.light,26) : blend(p.dark,p.atmosphere,7);
    r.rim = dark ? blend(p.atmosphere,p.mid,35) : mix(light,Color::rgb(0xFFFFFF),.45);
    r.shadow = charcoal;
    r.success = dark ? blend(p.soft,p.light,55) : blend(p.soft,p.dark,75);
    return r;
}

Color resinFace(Material kind, const Roles& roles, bool dark) {
    switch (kind) {
    case Material::Engaged: return roles.emission;
    case Material::NavEngaged: return roles.navSelection;
    case Material::Pressed: return mix(roles.surface,roles.well,.46);
    case Material::Inset: return mix(mix(roles.paper,roles.surface,.43),roles.pigment,dark ? .08 : .12);
    case Material::Disabled: return mix(roles.rail,roles.matte,.46);
    default: return mix(roles.surface,roles.pigment,dark ? .17 : .46);
    }
}

// A signed-distance bevel supplies a surface normal at every rounded edge.
// The rim reflects one upper-left light, and the transmitted tint deepens
// toward the thick shoulder. Only engaged controls get an internal emitter.
ui::Image resinImage(int width, int height, int radius, Material kind, const Roles& r, bool dark) {
    ui::Image image(width,height);
    const double halfW = width * .5, halfH = height * .5;
    const double rad = std::clamp<double>(radius, 1., std::min(halfW,halfH));
    const double bevel = std::max(2.4,std::min(rad * 1.16,halfH * .72));
    const bool hollow = kind == Material::Inset || kind == Material::Pressed;
    const bool lit = kind == Material::Engaged || kind == Material::NavEngaged;
    const auto face = resinFace(kind,r,dark);
    const auto low = mix(face,mix(r.shadow,r.pigment,.3),lit ? .61 : .54);
    const auto high = mix(face,mix(r.rim,r.atmosphere,.28),lit ? .60 : .63);
    auto* pixels = image.bits();
    for (int y=0; y<height; ++y) {
        const double v=(y+.5)/height, py=y+.5-halfH;
        for (int x=0; x<width; ++x) {
            const double u=(x+.5)/width, px=x+.5-halfW;
            const double qx=std::abs(px)-(halfW-rad), qy=std::abs(py)-(halfH-rad);
            const double cx=std::max(qx,0.), cy=std::max(qy,0.), length=std::hypot(cx,cy);
            const double inside=rad-length-std::min(0.,std::max(qx,qy));
            if (inside<=-.5) { *pixels++ = 0; continue; }
            double nx = length > 0 ? cx/length : (qx>qy ? 1. : 0.);
            double ny = length > 0 ? cy/length : (qx>qy ? 0. : 1.);
            nx=std::copysign(nx,px); ny=std::copysign(ny,py);
            const double incidence=(nx * -.56 + ny * -.83) * (hollow ? -1. : 1.);
            const double shoulder=std::clamp(1.-inside/bevel,0.,1.);
            const double perimeter=std::max(0.,1.-std::abs(inside-.85)/1.5);
            // A diffused housing is seen through the body. A diagonal
            // catch and a weaker return at the lower opposite corner give
            // it a directional appearance, including on very wide controls.
            const double slope = v-.18-.42*u;
            const double catchLight=std::exp(-6.5*(u-.20)*(u-.20)-12.*slope*slope);
            const double returnLight=std::exp(-15.*(u-.86)*(u-.86)-19.*(v-.76)*(v-.76));
            const double pool=std::exp(-4.*(u-.47)*(u-.47)-3.6*(v-.62)*(v-.62));
            const double light = .065-.14*v-.08*u + .52*catchLight+.21*returnLight
                                 + incidence*shoulder*(.12+.57*catchLight+.18*returnLight);
            Color tone = light>=0 ? mix(face,high,std::min(1.,light*(dark && !lit ? .63 : 1.))) : mix(face,low,std::min(1.,-light));
            tone=mix(tone,low,shoulder*(1.-perimeter)*(.17+.18*(1.-catchLight)));
            tone=mix(tone,high,perimeter*std::max(0.,incidence)*(.14+.64*catchLight));
            if (lit) {
                const bool navigation = kind == Material::NavEngaged;
                const auto emitted = navigation ? mix(face,r.emission,.15) : mix(r.emission,r.rim,.16);
                if (!navigation) {
                    const double absorption=std::min(.93,(1.-pool)*.76+shoulder*.36);
                    tone=mix(tone,low,absorption);
                }
                tone=mix(tone,emitted,(.70*pool+.18*returnLight)*(1.-shoulder));
            }
            const double coverage=std::clamp(inside+.5,0.,1.);
            tone.a=static_cast<uint8_t>(std::lround(coverage*(lit ? 251. : 244.)));
            *pixels++=tone.argb();
        }
    }
    return image;
}

std::string settingsFile() {
    const char* xdg = std::getenv("XDG_CONFIG_HOME");
    const auto config = xdg && std::filesystem::path(xdg).is_absolute()
        ? std::filesystem::path(xdg) : std::filesystem::path(base::paths::configHome());
    return (config / "nord-write" / "appearance.conf").string();
}

void configureControlColors() {
    // Several stock controls assume bright saturated accents with white lettering.
    // Give them the same legible on-accent role as selections in the document.
    static const bool added = [] {
        ui::ColorProvider::addMixer([](ui::ColorMixer& mixer, const ui::Theme&) {
            using Id = ui::ColorId;
            mixer[Id::DialogButtonProminentText] = Id::HighlightedText;
            mixer[Id::TextFieldPlaceholder] = Id::DisabledText;
            mixer[Id::TextFieldFocusRing] = Id::Highlight;
            mixer[Id::DialogButtonFocusRing] = Id::Highlight;
            mixer[Id::SegmentedControlPlate] = Id::SecondBackground;
        });
        return true;
    }();
    (void)added;
}
} // namespace

struct Appearance::State {
    ui::Window& window;
    base::Settings preferences{settingsFile()};
    ui::Theme desktop = ui::Theme::current();
    int paletteIndex = 0;
    int modeIndex = 0;
    bool dark = false;
    bool applying = false;
    bool reduceMotion = false, reduceTransparency = false;
    using Shape = std::tuple<int,int,int,Material>;
    std::map<Shape,ui::Image> resinCache;
    size_t cacheBytes{};
    Roles roles{};
    base::Subscription desktopChanges;
    std::function<void()> changed;
    std::unique_ptr<ui::DialogWindow> panel;

    explicit State(ui::Window& parent) : window(parent) {
        configureControlColors();
        const auto config = std::filesystem::path(preferences.path()).parent_path().parent_path();
        base::Settings gtk((config / "gtk-3.0/settings.ini").string());
        reduceMotion = preferences.boolValue("ReduceMotion", !gtk.boolValue("Settings/gtk-enable-animations",true));
        reduceTransparency = preferences.boolValue("ReduceTransparency",false);
        const auto palette = preferences.stringValue("Palette");
        const auto mode = preferences.stringValue("Mode");
        for (size_t i = 0; i < palettes.size(); ++i)
            if (palette == palettes[i].name) paletteIndex = static_cast<int>(i);
        for (size_t i = 0; i < modes.size(); ++i)
            if (mode == modes[i]) modeIndex = static_cast<int>(i);
        desktopChanges = ui::Theme::changed().connect([this] {
            if (applying) return;
            desktop = ui::Theme::current();
            apply();
        });
        apply();
    }

    void apply() {
        dark = modeIndex == 2 || (modeIndex == 0 && desktop.darkMode);
        roles = colors(palettes[paletteIndex], dark);
        resinCache.clear(); cacheBytes=0;
        auto theme = desktop;
        theme.darkMode = dark;
        theme.background = roles.matte;
        theme.secondBackground = roles.paper;
        theme.alternateBackground = roles.rail;
        theme.text = roles.ink;
        theme.disabledText = roles.secondary;
        theme.highlight = roles.accent;
        theme.highlightedText = roles.selectedText;
        applying = true;
        ui::Theme::setCurrent(theme);
        applying = false;
        if (panel && panel->window()) {
            paletteSelector->updateCaptions();
            modeSelector->updateCaptions();
        }
        if (changed) changed();
    }

    void material(ui::Painter& p, ui::RectF rect, double radius, Material kind) {
        if (rect.width < 2 || rect.height < 2) return;
        if (kind == Material::Paper) {
            p.drawRoundedRect(rect,{radius},roles.paper,1,mix(roles.well,roles.border,.26));
            return;
        }
        if (kind == Material::Rail || kind == Material::Toolbar) {
            const bool rail = kind == Material::Rail;
            const auto base = rail ? roles.navigation : roles.surface;
            if (reduceTransparency) {
                p.drawRoundedRect(rect,{radius},base,1,roles.border);
                return;
            }
            const auto diffuse = rail ? mix(base,roles.rim,.085) : mix(base,roles.rim,.30);
            const auto bottom = mix(base,roles.shadow,rail ? .20 : .13);
            ui::LinearGradient mineral{rect.topLeft(), {rect.right(),rect.bottom()},
                {{0,diffuse.withAlpha(.95)},{.46,base.withAlpha(.96)},{1,bottom.withAlpha(.97)}}};
            p.fillRoundedRect(rect,radius,mineral);
            p.strokeRoundedRect(rect,radius,mix(base,roles.rim,rail ? .25 : .50));
            return;
        }
        if (reduceTransparency || kind == Material::Disabled) {
            p.drawRoundedRect(rect,{radius},resinFace(kind,roles,dark),1,roles.border);
            return;
        }
        const bool down=kind==Material::Inset || kind==Material::Pressed ||
                        kind==Material::Engaged || kind==Material::NavEngaged;
        const double seam=1./p.scale();
        p.drawRoundedRect(rect,{radius},mix(roles.well,roles.shadow,.41));
        const auto body=rect.adjusted(seam,down ? seam*1.7 : seam*.3,-seam,down ? -seam*.5 : -seam*1.7);
        if (body.width < 2 || body.height < 2) return;
        // Generate at device scale once per geometry, then reuse across frames.
        const int width=std::clamp(p.toDevice(body.width),2,2048);
        const int height=std::clamp(p.toDevice(body.height),2,256);
        Shape key{width,height,std::max(1,p.toDevice(radius-seam)),kind};
        auto it=resinCache.find(key);
        if (it==resinCache.end()) {
            if (resinCache.size()>=96 || cacheBytes+size_t(width)*height*4>12*1024*1024) {
                resinCache.clear(); cacheBytes=0;
            }
            it=resinCache.emplace(key,resinImage(width,height,std::get<2>(key),kind,roles,dark)).first;
            cacheBytes+=size_t(width)*height*4;
        }
        p.drawImage(it->second,body);
    }

    class MaterialSelector : public ui::SegmentedControl {
    public:
        MaterialSelector(State& owner, std::vector<std::string> labels)
            : ui::SegmentedControl(labels), owner_(owner), labels_(std::move(labels)) {}
        void updateCaptions() {
            for (size_t i=0; i<children().size(); ++i) {
                auto& segment = *children()[i];
                const bool selected=static_cast<int>(i)==currentIndex();
                auto& text=static_cast<ui::Label&>(*segment.children().front());
                text.setColor(selected ? owner_.roles.engraved : owner_.roles.ink);
                segment.setName(labels_[i] + (selected ? " (selected)" : ""));
            }
        }
    protected:
        void paint(ui::Painter& p) override {
            auto rect=localRect();
            p.drawRoundedRect(rect,{9},owner_.roles.well,1,owner_.roles.border);
            for (size_t i=0; i<children().size(); ++i) {
                auto& segment=*children()[i];
                auto tile=segment.geometry().shrunk(ui::Margins::all(1.25));
                bool selected=static_cast<int>(i)==currentIndex();
                // The toolkit resets its child label tint after every Space
                // release, including when clicking the already-active choice.
                static_cast<ui::Label&>(*segment.children().front()).setColor(
                    selected ? owner_.roles.engraved : owner_.roles.ink);
                owner_.material(p,tile,7,selected ? Material::Engaged : Material::Resin);
                // Also mark selection geometrically for monochrome viewing.
                if (selected) {
                    const double x=tile.x+10, y=tile.y+tile.height*.5;
                    p.drawLine({x-3,y},{x-.5,y+2.5},owner_.roles.engraved,1.6*p.scale());
                    p.drawLine({x-.5,y+2.5},{x+4,y-3},owner_.roles.engraved,1.6*p.scale());
                }
                if (segment.hasVisibleFocus()) {
                    p.strokeRoundedRect(tile,7,owner_.roles.focus,2);
                    p.strokeRoundedRect(tile.shrunk(ui::Margins::all(2)),5,owner_.roles.rim,1);
                }
            }
        }
    private:
        State& owner_;
        std::vector<std::string> labels_;
    };
    MaterialSelector* paletteSelector{};
    MaterialSelector* modeSelector{};

    void show() {
        if (panel && panel->window()) return;
        panel = std::make_unique<WritingDialog>(&window, "Writing appearance", 408);
        auto* form = panel->setContent<ui::Column>();
        form->setSpacing(10);
        form->setMargins({8, 0, 8, 6});
        ui::LayoutHints fill{};
        fill.fillWidth = true;
        form->addChild<ui::Label>("Color palette");
        auto* palette = paletteSelector = form->addChild<MaterialSelector>(*this,
            std::vector<std::string>{palettes[0].name, palettes[1].name, palettes[2].name});
        palette->setLayoutHints(fill);
        palette->setName("Color palette");
        palette->setCurrentIndex(paletteIndex);
        palette->updateCaptions();
        form->addChild<ui::Label>("Appearance");
        auto* mode = modeSelector = form->addChild<MaterialSelector>(*this,std::vector<std::string>(modes.begin(), modes.end()));
        mode->setLayoutHints(fill);
        mode->setName("Appearance");
        mode->setCurrentIndex(modeIndex);
        mode->updateCaptions();
        auto* error = form->addChild<ui::Label>("Could not save this preference. It will apply for this session.");
        error->setWrap(true);
        error->setLayoutHints(fill);
        error->setVisible(false);
        palette->onCurrentChanged = [this, error](int index) {
            paletteIndex = index;
            preferences.setValue("Palette", palettes[index].name);
            error->setVisible(!preferences.sync());
            apply();
        };
        mode->onCurrentChanged = [this, error](int index) {
            modeIndex = index;
            preferences.setValue("Mode", modes[index]);
            error->setVisible(!preferences.sync());
            apply();
        };
        auto* done = form->addChild<ui::DialogButton>("Done");
        done->onClicked = [this] { panel->close(); };
        panel->show();
    }
};

Appearance::Appearance(ui::Window& window) : state_(std::make_unique<State>(window)) {}
Appearance::~Appearance() = default;
void Appearance::onChanged(std::function<void()> callback) { state_->changed = std::move(callback); }
void Appearance::show() { state_->show(); }
Color Appearance::paper() const { return state_->roles.paper; }
Color Appearance::matte() const { return state_->roles.matte; }
Color Appearance::rail() const { return state_->roles.rail; }
Color Appearance::border() const { return state_->roles.border; }
Color Appearance::ink() const { return state_->roles.ink; }
Color Appearance::accent() const { return state_->roles.accent; }
void Appearance::drawMaterial(ui::Painter& p,ui::RectF rect,double radius,Material kind) const {
    state_->material(p,rect,radius,kind);
}
Color Appearance::paperInk() const { return state_->roles.ink; }
Color Appearance::onAccent() const { return state_->roles.engraved; }
Color Appearance::surface() const { return state_->roles.surface; }
Color Appearance::inset() const { return state_->roles.well; }
Color Appearance::navigation() const { return state_->roles.navigation; }
Color Appearance::onNavigation() const { return state_->roles.navText; }
Color Appearance::navigationMuted() const { return state_->roles.navMuted; }
Color Appearance::navigationSelection() const { return state_->roles.navSelection; }
Color Appearance::secondaryInk() const { return state_->roles.secondary; }
Color Appearance::rim() const { return state_->roles.rim; }
Color Appearance::shadow() const { return state_->roles.shadow; }
Color Appearance::emission() const { return state_->roles.emission; }
Color Appearance::focusRing() const { return state_->roles.focus; }
Color Appearance::success() const { return state_->roles.success; }
bool Appearance::reducedTransparency() const { return state_->reduceTransparency; }
bool Appearance::reducedMotion() const { return state_->reduceMotion; }
bool Appearance::reducedEffects() const { return reducedMotion() || reducedTransparency(); }
bool Appearance::isDark() const { return state_->dark; }

} // namespace nordwrite
