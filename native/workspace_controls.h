#pragma once

#include "appearance.h"
#include "workspace_icons.h"
#include <ui/button.h>
#include <ui/combo_box.h>
#include <ui/keys.h>
#include <ui/label.h>
#include <ui/painter.h>
#include <ui/text_field.h>
#include <optional>

namespace nordwrite {
namespace ui = cutefish::ui;

// Both icon layers use the same native mask, rasterized by the toolkit at output scale.
class RecessedGlyph : public ui::View {
public:
    explicit RecessedGlyph(double size = 16)
        : rim_(addChild<ui::Icon>("", size)), face_(addChild<ui::Icon>("",size)) {}

    void setSymbol(std::string name) {
        if (name == symbol_) return;
        symbol_ = std::move(name);
        rim_->setIconName(symbol_);
        face_->setIconName(symbol_);
    }
    void setTint(ui::Color ink, ui::Color reflected) {
        if (ink_ != ink) { ink_ = ink; face_->setColor(ink); }
        if (reflected_ != reflected) { reflected_ = reflected; rim_->setColor(reflected); }
    }
    void layout() override {
        auto r = localRect();
        face_->setGeometry(r); r.y += 1; rim_->setGeometry(r);
    }
private:
    ui::Icon *rim_, *face_;
    std::string symbol_;
    std::optional<ui::Color> ink_, reflected_;
};

class WorkButton : public ui::Button {
public:
    WorkButton(Appearance& appearance, const std::string& label) : ui::Button(label), appearance_(appearance) {
        caption_ = static_cast<ui::Label*>(children().front().get());
        glyph_ = addChild<RecessedGlyph>();
        setGlyph(label);
        ui::View::setName(label);
        ui::View::setToolTip(label);
        setTracksHover(true);
    }
    void setName(std::string name) { explicitName_=true; ui::View::setName(std::move(name)); }
    void setToolTip(std::string tip) { explicitTip_=true; ui::View::setToolTip(std::move(tip)); }
    void setText(std::string text) {
        if (!explicitName_) ui::View::setName(text);
        if (!explicitTip_) ui::View::setToolTip(text);
        if (caption_->text()!=text) ui::Button::setText(std::move(text));
    }
    void setSymbolOnly(bool compact) {
        if (compact == iconOnly_) return;
        iconOnly_=compact; requestLayout(); requestPaint();
    }
    void setIconFile(std::string path, bool iconOnly=true, double iconSize=16) {
        if (iconFile_ == path && iconOnly_ == iconOnly && fileSize_ == iconSize) return;
        iconFile_ = std::move(path); iconOnly_ = iconOnly; fileSize_ = iconSize;
        requestLayout(); requestPaint();
    }
    void setGlyph(std::string_view name) {
        const auto symbol = workspaceGlyph(name);
        symbolic_ = !symbol.empty();
        glyph_->setSymbol(symbol); requestLayout();
    }
    void setNavigationRow() {
        navigation_ = true;
        caption_->setTextAlignment(ui::Label::TextAlignment::Left);
        requestLayout(); requestPaint();
    }
    void setSelected(bool selected) {
        if (selected_ == selected) return;
        selected_ = selected; requestLayout(); requestPaint();
    }
    bool isSelected() const { return selected_; }

protected:
    void layout() override {
        const auto r = localRect();
        const bool hasGlyph = symbolic_ || !iconFile_.empty();
        const double depression = !appearance_.reducedMotion() && (down_ || selected_) ? 1 : 0;
        const bool leading = !iconOnly_ && hasGlyph && r.width >= caption_->sizeHint().width + 34;
        const double gap = 5;
        const double size = iconFile_.empty() ? 16 : fileSize_;
        const double left = navigation_ ? 10 : std::max(5., (r.width - size - gap - caption_->sizeHint().width) / 2);
        const bool standalone = iconOnly_ && hasGlyph;
        iconRect_ = {standalone ? (r.width-size)/2 : left, (r.height-size)/2+depression, size, size};
        glyph_->setGeometry(iconRect_);
        glyph_->setVisible(symbolic_ && iconFile_.empty() && (leading || standalone));
        caption_->setVisible(!standalone);
        const double textX = leading ? left+size+gap : navigation_ ? 11 : 4;
        caption_->setGeometry({textX, depression, std::max(1.,r.width-textX-4),r.height});
        caption_->setTextAlignment(navigation_ || leading ? ui::Label::TextAlignment::Left : ui::Label::TextAlignment::Center);
        refreshInk();
    }
    void paint(ui::Painter& p) override {
        const bool ready = isEnabled();
        const auto rect = localRect().shrunk(ui::Margins::all(1));
        auto body = rect;
        const bool pressed = down_ && ready;
        if (pressed || selected_) { body.y += 1; body.height = std::max(1.,body.height-1); }
        const double radius = std::max(4.,std::min(9.,body.height*.29));
        if (navigation_) {
            if (selected_) appearance_.drawMaterial(p,body,radius,Material::NavEngaged);
            else if (isHovered() || pressed) p.fillRoundedRect(body,radius,appearance_.onNavigation().withAlpha(pressed ? .16 : .08));
            if (selected_) {
                const auto active = ui::RectF{body.x + 3, body.y+body.height*.31, 2, body.height*.38};
                p.fillRoundedRect(active,1,appearance_.onNavigation());
            }
        } else {
            const auto type = !ready ? Material::Disabled : pressed ? Material::Pressed :
                              selected_ ? Material::Engaged : Material::Resin;
            appearance_.drawMaterial(p,body,radius,type);
            if (ready && isHovered() && !pressed && !selected_ && !appearance_.reducedTransparency())
                p.fillRoundedRect(body.shrunk(ui::Margins::all(2)),radius-1,appearance_.rim().withAlpha(.09));
            if (selected_) {
                const auto mark = ui::RectF{body.x+5,body.y+body.height*.31,2,body.height*.38};
                p.fillRoundedRect(mark,1,appearance_.onAccent());
            }
        }
        refreshInk();
        if (!iconFile_.empty() && (iconOnly_ || rect.width > 50)) {
            auto glint = iconRect_; glint.y += 1;
            if (!appearance_.reducedTransparency()) p.drawSvg(iconFile_,glint,reflection());
            p.drawSvg(iconFile_,iconRect_,ink());
        }
        if (hasVisibleFocus()) p.strokeRoundedRect(localRect().shrunk(ui::Margins::all(.5)),radius+1,appearance_.focusRing(),2);
    }
    void pointerPress(const ui::PointerEvent& e) override {
        setDown(e.button == ui::MouseButton::Left); ui::Button::pointerPress(e);
    }
    void pointerRelease(const ui::PointerEvent& e) override {
        setDown(false); ui::Button::pointerRelease(e);
    }
    bool keyPress(const ui::KeyEvent& e) override {
        if (e.key == ui::key::Space || e.key == ui::key::Return || e.key == ui::key::KeypadEnter) setDown(true);
        return ui::Button::keyPress(e);
    }
    bool keyRelease(const ui::KeyEvent& e) override {
        setDown(false); return ui::Button::keyRelease(e);
    }
    void focusOut() override { setDown(false); ui::Button::focusOut(); }
    void enabledChanged() override { if (!isEnabled()) setDown(false); ui::Button::enabledChanged(); }
private:
    ui::Color ink() const {
        if (navigation_) return isEnabled() ? appearance_.onNavigation() : appearance_.navigationMuted();
        if (!isEnabled()) return appearance_.secondaryInk();
        return selected_ && !down_ ? appearance_.onAccent() : appearance_.ink();
    }
    ui::Color reflection() const {
        return appearance_.rim().withAlpha(appearance_.reducedTransparency() ? 0 : selected_ ? .24 : .44);
    }
    void refreshInk() {
        const auto color = ink();
        if (lastInk_ != color) { lastInk_ = color; caption_->setColor(color); }
        glyph_->setTint(color,reflection());
    }
    void setDown(bool value) {
        if (down_ == value) return;
        down_ = value; requestLayout(); requestPaint();
    }
    Appearance& appearance_;
    ui::Label* caption_;
    RecessedGlyph* glyph_;
    std::optional<ui::Color> lastInk_;
    ui::RectF iconRect_{};
    std::string iconFile_;
    double fileSize_ = 16;
    bool explicitName_=false, explicitTip_=false;
    bool symbolic_ = false, iconOnly_ = false, selected_ = false, down_ = false, navigation_ = false;
};

class WorkCombo : public ui::ComboBox {
public:
    WorkCombo(Appearance& appearance, std::vector<std::string> values={}) : ui::ComboBox(std::move(values)), appearance_(appearance) {}
    void setLeadingIcon(std::string_view name) {
        if (!glyph_) glyph_ = addChild<RecessedGlyph>();
        glyph_->setSymbol(workspaceGlyph(name));
        requestLayout();
    }
protected:
    void layout() override {
        ui::ComboBox::layout();
        if (glyph_) {
            const auto r = localRect();
            const bool fits = r.width >= 150;
            glyph_->setVisible(fits);
            glyph_->setTint(appearance_.ink(),appearance_.rim().withAlpha(appearance_.reducedTransparency() ? 0 : .45));
            glyph_->setGeometry({10,(r.height-16)/2,16,16});
            if (fits) for (const auto& child: children()) {
                if (auto* caption=dynamic_cast<ui::Label*>(child.get())) {
                    auto bounds=caption->geometry(); const auto end=bounds.right();
                    bounds.x=32; bounds.width=std::max(1.,end-bounds.x); caption->setGeometry(bounds); break;
                }
            }
        }
    }
    void paint(ui::Painter& p) override {
        const auto r = localRect().shrunk(ui::Margins::all(1));
        appearance_.drawMaterial(p,r,8,isEnabled() ? isMenuOpen() ? Material::Pressed : Material::Resin : Material::Disabled);
        if (hasVisibleFocus()) p.strokeRoundedRect(localRect().shrunk(ui::Margins::all(.5)),9,appearance_.focusRing(),2);
    }
private:
    Appearance& appearance_;
    RecessedGlyph* glyph_{};
};

class WorkField : public ui::TextField {
public:
    WorkField(Appearance& appearance, std::string text={}) : ui::TextField(std::move(text)), appearance_(appearance) {
        setFrameVisible(false);
        setTextMargins(10,10);
    }
    void setSearchIcon() {
        glyph_ = addChild<RecessedGlyph>(); glyph_->setSymbol(workspaceGlyph("Filter writings"));
        setTextMargins(32,9);
    }
protected:
    void layout() override {
        ui::TextField::layout();
        if (glyph_) {
            glyph_->setGeometry({10,(geometry().height-16)/2,16,16});
            glyph_->setTint(appearance_.secondaryInk(),appearance_.rim().withAlpha(.35));
        }
    }
    void paint(ui::Painter& p) override {
        appearance_.drawMaterial(p,localRect().shrunk(ui::Margins::all(1)),8,Material::Inset);
        ui::TextField::paint(p);
        if (hasVisibleFocus()) p.strokeRoundedRect(localRect().shrunk(ui::Margins::all(.5)),9,appearance_.focusRing(),2);
    }
private:
    Appearance& appearance_;
    RecessedGlyph* glyph_{};
};
} // namespace nordwrite
