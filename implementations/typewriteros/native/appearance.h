#pragma once

#include <functional>
#include <memory>
#include <ui/geometry.h>

namespace cutefish::ui { class Painter; class Window; }

namespace nordwrite {

enum class Material { Paper, Toolbar, Rail, Resin, Inset, Pressed, Engaged, NavEngaged, Disabled };

class Appearance {
public:
    explicit Appearance(cutefish::ui::Window& window);
    ~Appearance();
    void show();
    void onChanged(std::function<void()> callback);
    void drawMaterial(cutefish::ui::Painter&, cutefish::ui::RectF, double radius, Material) const;

    cutefish::ui::Color paper() const;
    cutefish::ui::Color paperInk() const;
    cutefish::ui::Color matte() const;
    cutefish::ui::Color rail() const;
    cutefish::ui::Color navigation() const;
    cutefish::ui::Color onNavigation() const;
    cutefish::ui::Color navigationMuted() const;
    cutefish::ui::Color navigationSelection() const;
    cutefish::ui::Color surface() const;
    cutefish::ui::Color inset() const;
    cutefish::ui::Color border() const;
    cutefish::ui::Color rim() const;
    cutefish::ui::Color shadow() const;
    cutefish::ui::Color ink() const;
    cutefish::ui::Color secondaryInk() const;
    cutefish::ui::Color accent() const;
    cutefish::ui::Color onAccent() const;
    cutefish::ui::Color emission() const;
    cutefish::ui::Color focusRing() const;
    cutefish::ui::Color success() const;
    bool isDark() const;
    bool reducedEffects() const;
    bool reducedMotion() const;
    bool reducedTransparency() const;

private:
    struct State;
    std::unique_ptr<State> state_;
};

} // namespace nordwrite
