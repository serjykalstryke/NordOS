// SPDX-License-Identifier: BSD-3-Clause
#include "library.h"
#include "projects.h"
#include "projectpanel.h"
#include "workspace_controls.h"
#include "emphasis.h"
#include "versions.h"
#include "writing_header.h"
#include "appliance_files.h"
#include <cmath>
#include <string_view>
#include "base/settings.h"
#include "ui/combo_box.h"
#include "ui/scroll_view.h"
#include "cloud_panel.h"
#include "base/file.h"
#include "base/paths.h"
#include "base/strings.h"
#include "base/timer.h"
#include "ui/application.h"
#include "ui/button.h"
#include "writing_dialog.h"
#include "ui/file_chooser.h"
#include "ui/icon_image.h"
#include "ui/keys.h"
#include "ui/layout.h"
#include "ui/label.h"
#include "ui/list_view.h"
#include "ui/menu.h"
#include "ui/painter.h"
#include "ui/text_area.h"
#include "ui/text_field.h"
#include "ui/theme.h"
#include "ui/window.h"
#include "ui/window_header.h"

#include <algorithm>
#include <chrono>
#include <cwctype>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <string>

namespace nordwrite {
namespace ui = cutefish::ui;
namespace base = cutefish::base;
namespace fs = std::filesystem;
using namespace std::chrono_literals;

namespace {

std::string displayTitle(const std::string& title)
{
    return base::strings::trimmed(title).empty() ? "Untitled" : title;
}

std::string exportName(std::string title)
{
    // Treat a title as one filename even if it contains a slash or begins with a dot.
    for (char& c : title) {
        if (c == '/' || c == '\\' || static_cast<unsigned char>(c) < 32)
            c = '-';
    }
    if (title.empty() || title.front() == '.')
        title = "Draft" + title;
    if (title.size() > 160) {
        title.resize(160);
        while (!base::strings::isValidUtf8(title))
            title.pop_back();
    }
    return title + ".md";
}

std::string normalizeText(std::string text)
{
    if (text.find('\0') != std::string::npos || !base::strings::isValidUtf8(text))
        throw std::runtime_error("Choose a UTF-8 text or Markdown file.");
    if (text.starts_with("\xef\xbb\xbf"))
        text.erase(0, 3);
    size_t used = 0;
    for (size_t i = 0; i < text.size(); ++i) {
        if (text[i] == '\r') {
            if (i + 1 < text.size() && text[i + 1] == '\n') ++i;
            text[used++] = '\n';
        } else {
            text[used++] = text[i];
        }
    }
    text.resize(used);
    return text;
}

std::string readText(const fs::path& path)
{
    constexpr std::uintmax_t limit = 16 * 1024 * 1024;
    if (!fs::is_regular_file(path))
        throw std::runtime_error("Choose a regular text or Markdown file.");
    if (fs::file_size(path) > limit)
        throw std::runtime_error("Choose a text file of 16 MiB or less.");
    std::ifstream in(path, std::ios::binary);
    if (!in)
        throw std::runtime_error("The file could not be opened.");
    std::string text;
    char buffer[8192];
    while (in.read(buffer, sizeof(buffer)) || in.gcount()) {
        text.append(buffer, static_cast<size_t>(in.gcount()));
        if (text.size() > limit)
            throw std::runtime_error("Choose a text file of 16 MiB or less.");
    }
    if (!in.eof())
        throw std::runtime_error("The file could not be read.");
    return normalizeText(std::move(text));
}

size_t wordCount(const std::string& body)
{
    size_t words = 0;
    bool inWord = false;
    for (auto c : base::strings::utf8ToUtf32(body)) {
        if (std::iswalnum(c)) {
            if (!inWord)
                ++words;
            inWord = true;
        } else if (c != '\'' && c != U'’' && c != '-') {
            inWord = false;
        }
    }
    return words;
}

class Manuscript : public ui::TextArea {
public:
    void insert(const std::string& text)
    {
        ui::TextInputEvent event;
        event.commit = text;
        textInput(event);
    }

    std::pair<size_t,size_t> selectionRange() const
    {
        const size_t cursor=cursorPosition();
        if (!hasSelection()) return {cursor,cursor};
        const auto input=textInputState();
        const size_t anchor=cursor-input.cursor+input.anchor;
        return std::minmax(cursor,anchor);
    }

    bool marked(size_t width) const
    {
        const auto [begin,end]=selectionRange();
        return surroundingMark(text(),begin,end,width).has_value();
    }

    void wrap(const std::string& mark)
    {
        const auto [begin,end]=selectionRange();
        const auto enclosing=surroundingMark(text(),begin,end,mark.size());
        if (enclosing) {
            // Remove just this style. Keep both the text and nested emphasis intact.
            const auto contents=text().substr(enclosing->open+mark.size(),enclosing->close-enclosing->open-mark.size());
            select(enclosing->open,enclosing->close+mark.size());
            if (contents.empty()) eraseSelection(); else insert(contents);
            select(begin-mark.size(),end-mark.size());
        } else {
            insert(mark + selectedText() + mark);
            select(begin+mark.size(),end+mark.size());
        }
        setFocus();
        if (onCaretChanged) onCaretChanged();
    }

    std::function<void()> onCaretChanged;
    bool keyPress(const ui::KeyEvent& e) override {
        bool used=ui::TextArea::keyPress(e); if (onCaretChanged) onCaretChanged(); return used;
    }
    void pointerPress(const ui::PointerEvent& e) override {
        ui::TextArea::pointerPress(e); if (onCaretChanged) onCaretChanged();
    }
    void pointerRelease(const ui::PointerEvent& e) override {
        ui::TextArea::pointerRelease(e); if (onCaretChanged) onCaretChanged();
    }
    void eraseSelection()
    {
        if (hasSelection()) {
            ui::KeyEvent event{};
            event.key = ui::key::BackSpace;
            keyPress(event);
        }
    }

    void prefixLine(const std::string& prefix)
    {
        const size_t cursor = cursorPosition();
        const size_t start = cursor ? text().rfind('\n', cursor - 1) : std::string::npos;
        setCursorPosition(start == std::string::npos ? 0 : start + 1);
        insert(prefix);
        setCursorPosition(cursor + prefix.size());
        setFocus();
    }
};

} // namespace

class Editor : public ui::View {
public:
    Editor(ui::Window& window, Library& library, bool appliance)
        : window_(window), library_(library), projects_(library), appliance_(appliance), appearance_(window),
          preferences_((library.path().parent_path() / "workspace.ini").string()), chooser_(&window),
          applianceFiles_(window, appearance_), confirm_(&window, "Delete writing?"), projectPanel_(window, appearance_, projects_,
            [this] { return flush(); }, [this](const WritingPlace& place) { switchPlace(place); }),
          versions_(window,appearance_,library,[this] { return flush(); },[this] { refresh(); }),
          cloud_(window, appearance_, library.path(), [this] { return flush(); },
                 [this] { return current_.id; }, [this] { refresh(); })
    {
        navigator_ = preferences_.boolValue("Workspace/Navigator", true);
        header_ = addChild<WritingHeader>(window_, appearance_);
        logo_ = addChild<ui::IconImage>("/Applications/Nord Write.app/Contents/Resources/icon.svg", 72);
        logo_->setFallbackName("nord-write");
        brand_ = label("Nord Write", 17, 600);
        navigation_ = button("Navigator", [this] { toggleNavigator(); });
        projectChoice_ = combo({}, "Current project", [this](int n) {
            if (n < 0 || static_cast<size_t>(n) >= allProjects_.size()) return;
            const auto id = allProjects_[n].id;
            switchPlace({id, ""});
        });
        writingChoice_ = combo({}, "Current writing", [this](int n) {
            if (n >= 0 && static_cast<size_t>(n) < writings_.size()) selectWriting(writings_[n].id);
        });
        focus_ = button("Focus Mode", [this] { toggleFocus(); });
        cloudButton_ = button("Nord Cloud", [this] { if (flush()) cloud_.show(); });
        appearanceButton_ = button("Appearance", [this] { appearance_.show(); });

        projectTitle_ = label("", 20, 600);
        projectTitle_->setFontFamily("Liberation Serif");
        projectTitle_->setWrap(true);
        projectTitle_->setMaximumLineCount(2);
        projectMark_ = addChild<RecessedGlyph>(23); projectMark_->setSymbol(workspaceGlyph("Current project"));
        projectKind_ = label("", 12);
        moduleList_ = list(32, [this](WorkButton* b, size_t row) {
            const auto& m = modules_.at(row);
            b->setText(m.title); b->setName(m.title); b->setToolTip(m.title); b->setGlyph(m.key);
            b->setSelected(m.key == place_.module);
            b->onClicked = [this, key = m.key] { switchPlace({place_.project, key}); };
        });
        writingLabel_ = label("Writings", 13, 600);
        writingList_ = list(30, [this](WorkButton* b, size_t row) {
            const auto& e = filtered_.at(row);
            b->setText(displayTitle(e.title)); b->setName(displayTitle(e.title)); b->setGlyph("Current writing");
            b->setSelected(e.id == current_.id);
            b->setToolTip(e.title);
            b->onClicked = [this, id = e.id] { selectWriting(id); };
        });
        moduleButton_ = button("Add / edit modules", [this] { if (flush()) projectPanel_.showModules(place_.project); });
        newProject_ = button("New project", [this] { if (flush()) projectPanel_.showNew(); });
        auto* filter = addChild<WorkField>(appearance_);
        filter->setSearchIcon();
        filter_ = filter;
        filter_->setPlaceholder("Filter writings");
        filter_->onTextChanged = [this] { filterWritings(); };
        newWriting_ = button("New writing", [this] { newDraft(); });
        up_ = button("↑", [this] { reorder(-1); });
        down_ = button("↓", [this] { reorder(1); });
        up_->setToolTip("Move writing up");
        down_->setToolTip("Move writing down");

        undo_ = button("Undo", [this] { body_->undo(); body_->setFocus(); });
        redo_ = button("Redo", [this] { body_->redo(); body_->setFocus(); });
        style_ = combo({"Paragraph", "Heading", "Subheading", "List item", "Quote"}, "Markdown paragraph style",
                       [this](int i) { lineStyle(i); });
        font_ = combo({"Liberation Serif", "Liberation Sans", "Liberation Mono", "DejaVu Serif"}, "Writing view font",
                      [this](int) { applyViewStyle(); });
        size_ = combo({"14","16","18","20","22","24","28","32"}, "Writing view font size",
                      [this](int) { applyViewStyle(); });
        bold_ = button("Bold", [this] { body_->wrap("**"); });
        italic_ = button("Italic", [this] { body_->wrap("*"); });
        align_ = combo({"Left", "Center", "Right"}, "Writing view alignment", [this](int) { applyViewStyle(); });
        indent_ = button("Indent", [this] { body_->prefixLine("    "); });
        outdent_ = button("Outdent", [this] { outdent(); });
        find_ = button("Find / Replace", [this] { openFind(); });
        history_ = button("Versions", [this] { if (flush() && !current_.id.empty()) versions_.show(current_.id); });
        previewButton_ = button("Read", [this] { toggleRead(); });
        for (auto* key : {undo_,redo_,bold_,italic_,indent_,outdent_}) key->setSymbolOnly(true);
        for (auto* control : {style_, font_, size_, align_}) control->setName(control == style_ ? "Style" :
            control == font_ ? "Font" : control == size_ ? "Size" : "Alignment");

        title_ = addChild<ui::TextField>();
        title_->setPlaceholder("Untitled writing");
        title_->setFrameVisible(false);
        title_->setFontFamily("Liberation Serif");
        title_->setFontSize(32);
        title_->setFontWeight(600);
        title_->setTextMargins(0, 0);
        title_->onTextChanged = [this] { changed(); };
        title_->onAccepted = [this] { body_->setFocus(); };
        body_ = addChild<Manuscript>();
        body_->setName("Manuscript");
        body_->setFont("Liberation Serif", 22, 400);
        body_->setFrameVisible(false);
        body_->setPadding({});
        body_->setPersistentSelection(true);
        body_->setWrapMode(ui::TextArea::WrapMode::Wrap);
        body_->setPlaceholder("Start writing…");
        body_->onTextChanged = [this] { changed(); };
        body_->onCaretChanged = [this] { updateEmphasis(); };
        preview_ = addChild<ui::ScrollView>();
        rendered_ = preview_->setContent<ui::Label>();
        rendered_->setWrap(true);

        count_ = label("", 12);
        count_->setTextAlignment(ui::Label::TextAlignment::Right);
        status_ = label("", 12);
        location_ = label("", 12, 600);
        search_ = addChild<WorkField>(appearance_);
        search_->setPlaceholder("Find text");
        search_->onAccepted = [this] { findNext(); };
        replacement_ = addChild<WorkField>(appearance_);
        replacement_->setPlaceholder("Replace with");
        replacement_->onAccepted = [this] { replaceMatch(); };
        next_ = button("Next", [this] { findNext(); });
        replace_ = button("Replace", [this] { replaceMatch(); });
        endFind_ = button("Done", [this] { showFind(false); });

        emptyNew_ = button("New writing", [this] { newDraft(); });
        section_ = label("", 28, 600);
        section_->setFontFamily("Liberation Serif");
        path_ = addChild<WorkField>(appearance_);
        path_->setPlaceholder("Full path to file");
        path_->onAccepted = [this] { submitFile(); };
        browse_ = button("Browse…", [this] { browse(); });
        submit_ = button("Export", [this] { submitFile(); });
        back_ = button("Back to writing", [this] { page(Page::Write); });
        import_ = button("Import", [this] { filePage(Page::Import); });
        export_ = button("Export", [this] { filePage(Page::Export); });
        move_ = button("Move to…", [this] { moveTo(); });
        delete_ = button("Delete…", [this] { deleteLocal(); });
        chooser_.setFilters({{"Markdown and text", {"*.md","*.markdown","*.txt"}, {}}, {"All files", {"*"}, {}}});
        chooser_.onAccepted = [this](const auto& paths, const auto&) { if (!paths.empty()) path_->setText(paths.front()); };
        chooser_.onRejected = [this] { path_->setFocus(); };
        saveTimer_.setSingleShot(true);
        saveTimer_.onTimeout = [this] { flush(); };
        appearance_.onChanged([this] { updateAppearance(); });
        updateAppearance();
        initShortcuts();
        place_ = {preferences_.stringValue("Workspace/Project", "inbox"), preferences_.stringValue("Workspace/Module", "writings")};
        reloadPlace(preferences_.stringValue("Workspace/Writing"));
        if (current_.id.empty() && library_.list().empty() && place_.project == "inbox") {
            display(projects_.createWriting(place_.project, place_.module));
            reloadPlace(current_.id);
        }
        page(Page::Write);
        window_.onCloseRequested = [this] { if (flush()) ui::Application::instance()->quit(); };
    }

    void start(const fs::path& input)
    {
        if (!current_.id.empty()) body_->setFocus();
        if (!input.empty()) guard([&] { import(input); });
    }

    bool flush()
    {
        saveTimer_.stop();
        if (!dirty_ || current_.id.empty()) return true;
        try {
            Draft updated = current_;
            updated.title = title_->text();
            updated.body = body_->text();
            bool refreshList = current_.title != updated.title;
            try {
                library_.save(updated);
                current_ = std::move(updated);
                message(savedMessage());
            } catch (const StaleDraft&) {
                display(library_.recover(current_, displayTitle(updated.title) + " (recovered)", updated.body));
                refreshList = true;
                remember();
                message("Saved edits in a recovered writing.");
            }
            dirty_ = false;
            updateCount();
            if (refreshList) updateTitles();
            return true;
        } catch (const std::exception& error) {
            message(std::string("Changes pending · ") + error.what());
            return false;
        }
    }

protected:
    void layout() override
    {
        const double w = geometry().width, h = geometry().height;
        const bool compact = w < 900;
        const double header = appliance_ || fullFocus_ ? 0 : 31;
        header_->setGeometry({0, 0, w, header});
        const double gap = 4;
        double x = 12, y = header + 7;
        auto place = [&](ui::View* v, double width) {
            v->setGeometry({x,y,width,31});
            x += width + gap;
        };
        logo_->setVisible(!compact); brand_->setVisible(!compact);
        if (!compact) { place(logo_,30); place(brand_,90); }
        place(navigation_,compact ? 77 : 99);
        const double trailing = compact ? 63+66+66 : 101+108+108;
        const double selectors = std::max(100., w - x - trailing - 5*gap - 12);
        place(projectChoice_,std::floor(selectors*.46));
        place(writingChoice_,std::floor(selectors*.54));
        place(cloudButton_,compact ? 63 : 101); place(appearanceButton_,compact ? 66 : 108);
        place(focus_,compact ? 66 : 108);
        cloudButton_->setText(compact ? "Cloud" : "Nord Cloud");
        appearanceButton_->setText(compact ? "Theme" : "Appearance");
        focus_->setText(fullFocus_ ? "Exit Focus" : compact ? "Focus" : "Focus Mode");
        railTop_ = header + 49;
        railWidth_ = navigator_ ? std::clamp(w*.183,156.,214.) : 0;
        const double left = railWidth_ + 11, right = w - 9;
        const double pane = right - left;
        x=left+6; y=railTop_+5;
        toolbarGroups_.clear();
        using Cell = std::pair<ui::View*,double>;
        auto group = [&](std::initializer_list<Cell> cells) {
            double width=6;
            for (auto [view,cellWidth] : cells) width+=cellWidth+2;
            if (x+width > right-4 && x>left+6) {x=left+6; y+=37;}
            const double start=x;
            x+=3;
            for (auto [view,cellWidth] : cells) {
                view->setGeometry({x,y,cellWidth,31});
                x+=cellWidth+2;
            }
            x+=3;
            toolbarGroups_.push_back({start,y-1,width,34});
            x+=4;
        };
        group({{undo_,34},{redo_,34}});
        group({{style_,129},{font_,151},{size_,65}});
        group({{bold_,33},{italic_,33},{align_,85}});
        group({{indent_,33},{outdent_,33}});
        group({{find_,118},{previewButton_,68},{history_,86}});
        toolbarRect_={left,railTop_,pane,y+36-railTop_};
        const double paperTop=toolbarRect_.bottom()+5;
        paperRect_ = {left,paperTop,pane,std::max(1.,h-paperTop-49)};
        if (navigator_) {
            const double rX=13, rW=railWidth_-18;
            const double start=railTop_+10;
            const bool cover = rW >= 171;
            projectMark_->setVisible(cover);
            projectMark_->setGeometry({rX+3,start+5,34,39});
            const double textX=rX+(cover ? 46 : 6);
            projectTitle_->setFontSize(cover ? 19 : 17);
            projectTitle_->setGeometry({textX,start,std::max(20.,rX+rW-textX-3),41});
            projectKind_->setGeometry({textX,start+39,rX+rW-textX,16});
            const double modulesTop=start+62;
            const double fixedBottom=h-49;
            const double reserve = 103+58+std::min(100.,std::max(33.,filtered_.size()*33.));
            const double moduleMax=std::max(33.,fixedBottom-reserve-modulesTop-6);
            const auto visibleRows=std::max(1.,std::floor(moduleMax/35));
            const double moduleHeight=std::min(modules_.size()*35.,visibleRows*35.);
            moduleList_->setGeometry({rX,modulesTop,rW,moduleHeight});
            double wy = modulesTop + moduleHeight + 8;
            writingLabel_->setGeometry({rX + 6, wy, rW - 12, 22});
            filter_->setGeometry({rX, wy + 24, rW, 28});
            writingList_->setGeometry({rX, wy + 56, rW, std::max(0., fixedBottom - 103 - wy - 56)});
            newWriting_->setText(rW < 160 ? "New" : "New writing");
            newWriting_->setToolTip("Create a writing in this module");
            newWriting_->setGeometry({rX, fixedBottom - 98, rW - 66, 29});
            up_->setGeometry({rX+rW-62, fixedBottom - 98, 28, 29});
            down_->setGeometry({rX+rW-30, fixedBottom - 98, 30, 29});
            moduleButton_->setGeometry({rX, fixedBottom - 64, rW, 29});
            newProject_->setGeometry({rX, fixedBottom - 30, rW, 29});
        }
        const double inset = std::max(compact ? 18. : 34., (pane - 702.) / 2);
        x = left + inset; y = paperRect_.y + std::clamp(h * .048, 15., 44.);
        const double wide = std::max(0., pane - 2 * inset);
        if (findVisible_ && page_ == Page::Write) {
            const double field = std::max(48., (wide - 174) / 2);
            place(search_,field); place(replacement_,field); place(next_,42); place(replace_,62); place(endFind_,48);
            x = left + inset; y += 43;
        }
        title_->setGeometry({x, y, wide, 43});
        const double documentY = y + 62;
        const ui::RectF document{x, documentY, wide, std::max(1., paperRect_.bottom() - documentY - 17)};
        body_->setGeometry(document);
        preview_->setGeometry(document);
        section_->setGeometry({x, y, wide, 46});
        const double fieldY = y + 58;
        path_->setGeometry({x, fieldY, std::max(0., wide - 96), 34});
        browse_->setGeometry({x + wide - 90, fieldY, 90, 34});
        submit_->setGeometry({x, fieldY + 50, 112, 34});
        back_->setGeometry({x + 120, fieldY + 50, 130, 34});
        emptyNew_->setGeometry({x, fieldY, 134, 34});

        x = 13; y = h - 39;
        const double available = std::max(48., w - 320);
        place(location_, std::min(railWidth_ ? railWidth_ - 12 : 125., available * .32));
        double actions=compact ? 56+56+68+68 : 76+76+86+82;
        x+=8;
        place(status_,std::max(60.,w-x-actions-78-6*gap-14));
        place(count_,78); place(import_,compact ? 56 : 76); place(export_,compact ? 56 : 76);
        place(move_,compact ? 68 : 86); place(delete_,compact ? 68 : 82);
    }

    void paint(ui::Painter& p) override
    {
        const auto r=localRect();
        p.fillRect(r,appearance_.matte());
        const double top=header_->isVisible() ? header_->geometry().height : 0;
        appearance_.drawMaterial(p,{4,top+1,r.width-8,44},11,Material::Toolbar);
        if (navigator_) {
            const ui::RectF rail{5,railTop_,railWidth_-1,std::max(1.,paperRect_.bottom()-railTop_)};
            appearance_.drawMaterial(p,rail,13,Material::Rail);
            if (projectMark_->isVisible()) {
                const auto mark=projectMark_->geometry();
                p.drawRoundedRect(mark,{6},appearance_.navigationSelection(),1,appearance_.navigationMuted().withAlpha(.5));
            }
            const auto heading=writingLabel_->geometry();
            p.drawHorizontalLine(rail.x+11,heading.y-4,rail.width-22,appearance_.navigationMuted().withAlpha(.38));
        }
        appearance_.drawMaterial(p,toolbarRect_,11,Material::Toolbar);
        for (const auto& g:toolbarGroups_) {
            p.fillRoundedRect(g,8,appearance_.shadow().withAlpha(appearance_.reducedTransparency() ? .08 : .15));
        }
        if (!appearance_.reducedTransparency())
            p.drawOuterShadow(paperRect_,12,ui::Corners::Circular,2.1,appearance_.shadow().withAlpha(.22),{0,1});
        appearance_.drawMaterial(p,paperRect_,12,Material::Paper);
        if (page_ == Page::Write && !current_.id.empty()) {
            const auto title=title_->geometry();
            p.drawHorizontalLine(title.x,title.bottom()+7,title.width,appearance_.paperInk().withAlpha(.32));
        }
        appearance_.drawMaterial(p,{5,r.height-44,r.width-10,40},10,Material::Toolbar);
        if (!current_.id.empty() && status_->text()==savedMessage()) {
            const auto s=status_->geometry();
            p.fillEllipse({s.x-7,s.y+s.height*.5-2.5,5,5},appearance_.success());
        }
    }

private:
    enum class Page { Write, Import, Export };
    template<typename F> void guard(F f) {
        try { f(); } catch (const std::exception& error) { message(error.what()); }
    }
    ui::Label* label(std::string text, int size, int weight = 400) {
        auto* l = addChild<ui::Label>(std::move(text));
        l->setFontSize(size); l->setWeight(weight); l->setVerticallyCentered(true);
        return l;
    }
    WorkButton* button(std::string text, std::function<void()> fn) {
        auto* b = addChild<WorkButton>(appearance_,text);
        b->onClicked = std::move(fn);
        return b;
    }
    ui::ComboBox* combo(std::vector<std::string> choices, const std::string& purpose, std::function<void(int)> fn) {
        auto* c = addChild<WorkCombo>(appearance_,std::move(choices));
        if (purpose=="Current project" || purpose=="Current writing") c->setLeadingIcon(purpose);
        c->setToolTip(purpose); c->setName(purpose); c->onActivated = std::move(fn);
        return c;
    }
    ui::ListView* list(double height, std::function<void(WorkButton*,size_t)> bind) {
        auto* v = addChild<ui::ListView>();
        v->setRowHeight(height); v->setSpacing(3);
        v->createItem = [this] {
            auto row = std::make_unique<WorkButton>(appearance_, "");
            row->setNavigationRow();
            return row;
        };
        v->bindItem = [bind=std::move(bind)](ui::View* row, size_t index) { bind(static_cast<WorkButton*>(row), index); };
        return v;
    }

    void updateAppearance() {
        title_->setTextColor(appearance_.paperInk()); body_->setTextColor(appearance_.paperInk());
        rendered_->setColor(appearance_.paperInk());
        projectTitle_->setColor(appearance_.onNavigation()); projectKind_->setColor(appearance_.navigationMuted());
        writingLabel_->setColor(appearance_.onNavigation());
        projectMark_->setTint(appearance_.onNavigation(),appearance_.navigationMuted().withAlpha(.20));
        body_->setSelectionColors(ui::Theme::current().highlight, ui::Theme::current().highlightedText);
        requestPaint();
    }
    void message(const std::string& value) {
        status_->setText(value);
        status_->setToolTip(value);
    }
    std::string savedMessage() const {
        return current_.shared ? "Saved on device · Nord Cloud" : "Saved on this device";
    }
    void updateCount() {
        const size_t words = wordCount(body_->text());
        count_->setText(std::to_string(words) + (words == 1 ? " word" : " words"));
    }
    void updateEmphasis() {
        if (loading_ || current_.id.empty()) return;
        bold_->setSelected(body_->marked(2)); italic_->setSelected(body_->marked(1));
    }
    void changed() {
        if (loading_ || current_.id.empty()) return;
        updateEmphasis();
        dirty_ = true;
        message("Saving…");
        if (!saveTimer_.isActive()) saveTimer_.start(350ms);
    }

    void display(Draft draft) {
        const bool switching = draft.id != current_.id;
        const bool different = switching || draft.body != body_->text() || draft.title != title_->text();
        current_ = std::move(draft);
        if (different) {
            const size_t cursor = switching ? 0 : body_->cursorPosition();
            loading_ = true;
            // Widget setText leaves undo intact if the string is unchanged.
            if (switching && current_.body == body_->text()) body_->setText(current_.body.empty() ? " " : "");
            if (switching && current_.title == title_->text()) title_->setText(current_.title.empty() ? " " : "");
            body_->setText(current_.body);
            title_->setText(current_.title);
            body_->setCursorPosition(std::min(cursor, current_.body.size()));
            loading_ = false;
            updateCount();
        }
        saveTimer_.stop(); dirty_ = false;
        if (!current_.id.empty()) {
            setViewStyle(projects_.viewStyle(current_.id));
            message(savedMessage());
        } else {
            message("");
        }
        if (reading_) buildPreview();
        if (current_.id.empty()) { bold_->setSelected(false); italic_->setSelected(false); }
        else updateEmphasis();
    }

    void syncControls() {
        const bool write = page_ == Page::Write;
        const bool hasWriting = !current_.id.empty();
        const bool editing = write && hasWriting && !reading_;
        if (!write) findVisible_ = false;
        header_->setVisible(!appliance_ && !fullFocus_);
        focus_->setSelected(fullFocus_);
        navigation_->setSelected(navigator_);
        previewButton_->setSelected(reading_);
        previewButton_->setText(reading_ ? "Write" : "Read");
        for (ui::View* v : std::vector<ui::View*>{projectTitle_,projectKind_,projectMark_,moduleList_,writingLabel_,writingList_,filter_,newWriting_,up_,down_,moduleButton_,newProject_})
            v->setVisible(navigator_);
        title_->setVisible(write && hasWriting);
        title_->setReadOnly(reading_);
        body_->setVisible(editing);
        preview_->setVisible(write && hasWriting && reading_);
        count_->setVisible(hasWriting);
        for (ui::View* v : std::vector<ui::View*>{undo_,redo_,style_,bold_,italic_,indent_,outdent_,find_}) v->setEnabled(editing);
        for (ui::View* v : std::vector<ui::View*>{font_,size_,align_,previewButton_}) v->setEnabled(hasWriting && write);
        for (ui::View* v : std::vector<ui::View*>{path_,browse_,submit_,back_}) v->setVisible(!write);
        for (ui::View* v : std::vector<ui::View*>{search_,replacement_,next_,replace_,endFind_}) v->setVisible(editing && findVisible_);
        emptyNew_->setVisible(write && !hasWriting);
        section_->setVisible(!write || !hasWriting);
        section_->setText(write ? "No writings here yet" : page_ == Page::Import ? "Import a writing" : "Export Markdown");
        history_->setEnabled(hasWriting);
        move_->setEnabled(hasWriting);
        delete_->setEnabled(hasWriting && !current_.shared); export_->setEnabled(hasWriting);
        auto it = std::find_if(writings_.begin(),writings_.end(),[this](const Entry& e){ return e.id == current_.id; });
        up_->setEnabled(it != writings_.end() && it != writings_.begin());
        down_->setEnabled(it != writings_.end() && std::next(it) != writings_.end());
        requestLayout(); requestPaint();
    }
    void page(Page p) {
        page_ = p; syncControls();
        if (p != Page::Write) path_->setFocus();
        else if (current_.id.empty()) emptyNew_->setFocus();
        else if (!reading_) body_->setFocus();
    }

    void remember() {
        preferences_.setValue("Workspace/Project",place_.project);
        preferences_.setValue("Workspace/Module",place_.module);
        preferences_.setValue("Workspace/Writing",current_.id);
        preferences_.sync();
    }
    void updateTitles() {
        writings_ = projects_.writings(place_.project,place_.module);
        std::vector<std::string> titles;
        int selected = 0;
        for (const Entry& item : writings_) {
            if (item.id == current_.id) selected = static_cast<int>(titles.size());
            titles.push_back(displayTitle(item.title));
        }
        if (titles.empty()) titles.push_back("Choose a writing");
        writingChoice_->setItems(std::move(titles));
        writingChoice_->setCurrentIndex(selected);
        writingChoice_->setEnabled(!writings_.empty());
        filterWritings();
    }
    void filterWritings() {
        filtered_.clear();
        const auto query = base::strings::toAsciiLower(filter_->text());
        for (const auto& e : writings_)
            if (base::strings::toAsciiLower(e.title).find(query) != std::string::npos) filtered_.push_back(e);
        writingList_->setRowCount(filtered_.size()); writingList_->reload();
    }
    void reloadPlace(std::string wanted) {
        allProjects_ = projects_.list();
        if (allProjects_.empty()) throw std::runtime_error("No writing projects are available.");
        auto project = std::find_if(allProjects_.begin(),allProjects_.end(),[&](auto& p){return p.id == place_.project;});
        if (project == allProjects_.end()) project = allProjects_.begin();
        place_.project = project->id;
        std::vector<std::string> names;
        for (const Project& p : allProjects_) names.push_back(p.title);
        projectChoice_->setItems(std::move(names));
        projectChoice_->setCurrentIndex(int(project-allProjects_.begin()));
        projectTitle_->setText(project->title); projectKind_->setText(project->kind);
        modules_ = projects_.modules(project->id);
        std::erase_if(modules_, [](const auto& m) { return !m.visible; });
        if (modules_.empty()) throw std::runtime_error("No visible project modules.");
        auto module = std::find_if(modules_.begin(),modules_.end(),[&](auto& m){return m.key == place_.module;});
        if (module == modules_.end()) module = modules_.begin();
        place_.module = module->key;
        moduleList_->setRowCount(modules_.size()); moduleList_->reload();
        location_->setText(module->title); location_->setToolTip(project->title + " / " + module->title);
        writingLabel_->setText("Writings in " + module->title);
        writings_ = projects_.writings(place_.project,place_.module);
        auto item = std::find_if(writings_.begin(),writings_.end(),[&](auto& e){return e.id==wanted;});
        if (item == writings_.end()) item = writings_.begin();
        display(item == writings_.end() ? Draft{} : library_.load(item->id));
        updateTitles(); syncControls(); remember();
    }
    void switchPlace(WritingPlace place) {
        guard([&] {
            if (!flush()) { reloadSelectorsAfterFailedSave(); return; }
            const bool same = place.project == place_.project && place.module == place_.module;
            place_ = std::move(place); filter_->setText("");
            reloadPlace(same ? current_.id : ""); page(Page::Write);
        });
    }
    void selectWriting(const std::string& id) {
        guard([&] {
            if (!flush()) { reloadSelectorsAfterFailedSave(); return; }
            display(library_.load(id));
            updateTitles(); remember(); page(Page::Write);
        });
    }
    void reloadSelectorsAfterFailedSave() {
        for (size_t i = 0; i < allProjects_.size(); ++i)
            if (allProjects_[i].id == place_.project) projectChoice_->setCurrentIndex(int(i));
        for (size_t i = 0; i < writings_.size(); ++i)
            if (writings_[i].id == current_.id) writingChoice_->setCurrentIndex(int(i));
    }
    void refresh() { guard([&] { if (flush()) reloadPlace(current_.id); }); }
    void newDraft() {
        guard([&] {
            if (!flush()) return;
            display(projects_.createWriting(place_.project, place_.module));
            reading_ = false; filter_->setText(""); updateTitles(); remember(); page(Page::Write);
            title_->setFocus(); title_->selectAll();
        });
    }
    void reorder(int delta) {
        guard([&] { if (!flush()) return; projects_.moveWriting(current_.id,delta); updateTitles(); syncControls(); });
    }
    void moveTo() {
        if (current_.id.empty() || !flush() || (movePanel_ && movePanel_->window())) return;
        const auto id = current_.id;
        movePanel_ = std::make_unique<WritingDialog>(&window_,"Move writing",400);
        auto* form = movePanel_->setContent<ui::Column>();
        form->setSpacing(10);
        form->setMargins({8,0,8,6});
        const ui::LayoutHints full{.fillWidth = true};
        form->addChild<ui::Label>("Destination project");
        auto* projects = form->addChild<WorkCombo>(appearance_);
        projects->setLayoutHints(full);
        const auto choices = projects_.list();
        std::vector<std::string> names;
        int initial = 0;
        for (const auto& p : choices) {
            if (p.id == place_.project) initial = int(names.size());
            names.push_back(p.title);
        }
        projects->setItems(std::move(names));
        projects->setCurrentIndex(initial);
        form->addChild<ui::Label>("Destination module");
        auto* modules = form->addChild<WorkCombo>(appearance_);
        modules->setLayoutHints(full);
        auto* feedback = form->addChild<ui::Label>();
        feedback->setWrap(true);
        auto* actions = form->addChild<ui::Row>();
        actions->setSpacing(8);
        auto* move = actions->addChild<WorkButton>(appearance_,"Move writing");
        actions->addChild<WorkButton>(appearance_,"Cancel")->onClicked = [this]{movePanel_->close();};
        auto refreshModules = [this,choices,projects,modules,move,feedback,id](int i) {
            if (i < 0 || size_t(i) >= choices.size()) return;
            const auto project = choices[i].id;
            auto choices = projects_.modules(project);
            std::erase_if(choices,[](const Module& m){return !m.visible;});
            std::vector<std::string> names;
            int selected = 0;
            for (const auto& m : choices) {
                if (m.key == place_.module) selected = int(names.size());
                names.push_back(m.title);
            }
            modules->setItems(std::move(names));
            modules->setCurrentIndex(selected);
            move->onClicked = [this,choices=std::move(choices),project,modules,feedback,id] {
                try {
                    const auto i = modules->currentIndex();
                    if (i < 0 || size_t(i) >= choices.size() || !flush()) return;
                    const auto& key = choices[i].key;
                    const auto source = projects_.locate(id);
                    if (source.project != project || source.module != key)
                        projects_.relocateWriting(id,project,key);
                    movePanel_->close();
                    place_ = {project,key};
                    filter_->setText("");
                    reloadPlace(id); page(Page::Write); message("Writing moved");
                } catch (const std::exception& e) { feedback->setText(e.what()); }
            };
        };
        projects->onActivated = refreshModules;
        refreshModules(initial);
        movePanel_->show();
    }

    void toggleNavigator() {
        navigator_ = !navigator_;
        preferences_.setValue("Workspace/Navigator",navigator_); preferences_.sync();
        syncControls();
    }
    void toggleFocus() {
        if (!flush()) return;
        if (!fullFocus_) {
            previousFullscreen_ = window_.states().fullScreen;
            previousNavigator_ = navigator_;
            fullFocus_ = true;
            window_.setFullScreen(true);
        } else {
            fullFocus_ = false;
            navigator_ = previousNavigator_;
            window_.setFullScreen(appliance_ || previousFullscreen_);
            preferences_.setValue("Workspace/Navigator",navigator_); preferences_.sync();
        }
        syncControls();
        if (page_ == Page::Write && !reading_ && !current_.id.empty()) body_->setFocus();
    }

    void setViewStyle(const ViewStyle& s) {
        const auto choose = [](ui::ComboBox* c, std::string value) {
            auto items = c->items();
            auto pos = std::find(items.begin(),items.end(),value);
            if (pos != items.end()) { c->setCurrentIndex(static_cast<int>(pos - items.begin())); return; }
            items.push_back(std::move(value)); c->setItems(std::move(items)); c->setCurrentIndex(int(c->items().size()-1));
        };
        choose(font_,s.font); choose(size_,std::to_string(s.size)); align_->setCurrentIndex(s.alignment);
        body_->setFont(s.font,s.size,400);
        body_->setHorizontalAlignment(static_cast<ui::TextArea::HorizontalAlignment>(s.alignment));
        rendered_->setFontFamily(s.font); rendered_->setFontSize(s.size);
        rendered_->setTextAlignment(static_cast<ui::Label::TextAlignment>(s.alignment));
    }
    void applyViewStyle() {
        guard([&] {
            if (current_.id.empty()) return;
            ViewStyle style{font_->currentText(),std::stoi(size_->currentText()),align_->currentIndex()};
            projects_.setViewStyle(current_.id,style); setViewStyle(style);
        });
    }
    size_t lineStart() const {
        size_t cursor = body_->cursorPosition();
        if (!cursor) return 0;
        auto newline = body_->text().rfind('\n',cursor-1);
        return newline == std::string::npos ? 0 : newline + 1;
    }
    void lineStyle(int index) {
        static const std::vector<std::string> prefixes{"", "# ", "## ", "- ", "> "};
        if (index < 0 || size_t(index) >= prefixes.size()) return;
        const auto start = lineStart();
        const std::string_view line(body_->text().data()+start,body_->text().size()-start);
        size_t existing = 0;
        for (const auto& prefix : prefixes) if (!prefix.empty() && line.starts_with(prefix)) existing = prefix.size();
        body_->select(start,start+existing);
        if (prefixes[index].empty()) body_->eraseSelection();
        else body_->insert(prefixes[index]);
        body_->setFocus();
    }
    void outdent() {
        size_t start = lineStart(), end = start;
        const auto& text = body_->text();
        if (start < text.size() && text[start] == '\t') ++end;
        else while (end < text.size() && text[end] == ' ' && end - start < 4) ++end;
        if (end > start) { body_->select(start,end); body_->eraseSelection(); }
        body_->setFocus();
    }
    void showFind(bool value) {
        findVisible_ = value;
        page(Page::Write);
        if (value) { search_->setFocus(); search_->selectAll(); }
    }
    void openFind() { if (current_.id.empty()) return; reading_ = false; showFind(true); }
    bool findNext() {
        const auto& needle = search_->text();
        if (needle.empty()) { search_->setFocus(); return false; }
        const auto& text = body_->text();
        size_t pos = text.find(needle,body_->cursorPosition());
        if (pos == std::string::npos) pos = text.find(needle);
        if (pos == std::string::npos) { message("No matching text."); return false; }
        body_->select(pos,pos+needle.size());
        updateEmphasis();
        message("Match selected"); return true;
    }
    void replaceMatch() {
        if (search_->text().empty()) return;
        if (body_->selectedText() != search_->text() && !findNext()) return;
        if (replacement_->text().empty()) body_->eraseSelection(); else body_->insert(replacement_->text());
        findNext();
    }
    void buildPreview() {
        // Present the supported emphasis and heading marks. The source always stays editable.
        std::vector<ui::Label::Span> spans;
        std::string_view text(body_->text());
        bool lineStart = true;
        while (!text.empty()) {
            ui::Label::Span run{};
            size_t take = 0;
            if (lineStart && (text.starts_with("# ") || text.starts_with("## "))) {
                text.remove_prefix(text.starts_with("## ") ? 3 : 2);
                take = std::min(text.find('\n'),text.size()); run.weight = 700;
            } else if (text.starts_with("*")) {
                size_t mark = text.starts_with("**") ? 2 : 1;
                size_t end = text.find(text.substr(0,mark),mark);
                if (end != std::string_view::npos && end > mark) {
                    run.text = std::string(text.substr(mark,end-mark));
                    run.weight = mark == 2 ? 700 : 400; run.italic = mark == 1;
                    text.remove_prefix(end+mark); spans.push_back(std::move(run)); lineStart = false; continue;
                }
                take = mark;
            } else if (text.front() == '\n') take = 1;
            else take = std::min(text.find_first_of("*\n"),text.size());
            run.text = std::string(text.substr(0,take)); text.remove_prefix(take);
            lineStart = !run.text.empty() && run.text.back() == '\n';
            spans.push_back(std::move(run));
        }
        rendered_->setSpans(std::move(spans));
    }
    void toggleRead() {
        if (current_.id.empty() || !flush()) return;
        reading_ = !reading_; showFind(false);
        if (reading_) { buildPreview(); preview_->setScrollPosition({}); }
    }

    void importBytes(const fs::path& file, std::string text) {
        if (!flush()) return;
        auto draft = projects_.createWriting(place_.project,place_.module,file.stem().string(),std::move(text));
        display(std::move(draft)); filter_->setText(""); reading_ = false;
        updateTitles(); remember(); page(Page::Write); message("Imported as a new writing");
    }
    void import(const fs::path& file) { importBytes(file,readText(file)); }
    void filePage(Page target) {
        if (!flush() || (target == Page::Export && current_.id.empty())) return;
        if (appliance_) {
            if (target == Page::Import) {
                applianceFiles_.openText([this](const fs::path& name, std::string text) {
                    guard([&] { importBytes(name,normalizeText(std::move(text))); });
                });
            } else {
                applianceFiles_.saveText(exportName(current_.title),body_->text(),
                    [this](const fs::path& name){ message("Exported " + name.filename().string()); });
            }
            return;
        }
        const bool exporting = target == Page::Export;
        fs::path dir = base::paths::userDirectory(base::paths::UserDirectory::Documents);
        path_->setText((dir / (exporting ? exportName(current_.title) : "")).string());
        submit_->setText(exporting ? "Export copy" : "Import writing"); page(target);
    }
    void browse() {
        const bool exporting = page_ == Page::Export;
        chooser_.setMode(exporting ? ui::FileChooser::Mode::SaveFile : ui::FileChooser::Mode::OpenFile);
        chooser_.setTitle(exporting ? "Export Markdown" : "Import a writing");
        chooser_.setCurrentFolder(base::paths::userDirectory(base::paths::UserDirectory::Documents));
        if (exporting) chooser_.setCurrentFile(path_->text());
        chooser_.open();
    }
    void submitFile() {
        guard([&] {
            const fs::path file(path_->text());
            if (!file.is_absolute()) throw std::runtime_error("Enter the full path to a file.");
            if (page_ == Page::Import) { import(file); return; }
            if (page_ != Page::Export || !flush()) return;
            if (fs::exists(file) && !fs::is_regular_file(file)) throw std::runtime_error("Choose a filename.");
            const auto target = fs::weakly_canonical(file);
            const auto dir = fs::weakly_canonical(library_.path().parent_path());
            const auto relative = target.lexically_relative(dir);
            if (relative.empty() || *relative.begin() != "..")
                throw std::runtime_error("Choose a file outside the writing library.");
            auto write = [this, file] {
                guard([&] {
                    if (!base::file::writeAtomically(file.string(), body_->text()))
                        throw std::runtime_error("The file could not be written.");
                    page(Page::Write); message("Exported " + file.filename().string());
                });
            };
            if (!fs::exists(file)) { write(); return; }
            confirm_.setTitle("Replace this file?"); confirm_.setText(file.string());
            confirm_.setConfirmText("Replace"); confirm_.setDestructive(true); confirm_.onAccepted = write; confirm_.show();
        });
    }
    void deleteLocal() {
        if (!flush() || current_.shared || current_.id.empty()) return;
        confirm_.setTitle("Delete this local writing?"); confirm_.setText(displayTitle(current_.title));
        confirm_.setConfirmText("Delete writing"); confirm_.setDestructive(true);
        confirm_.onAccepted = [this, id = current_.id, gen = current_.generation] {
            guard([&] { library_.removeLocal(id,gen); reloadPlace(""); page(Page::Write); });
        };
        confirm_.show();
    }
    void initShortcuts() {
        window_.addShortcut(ui::ControlModifier,'s',[this] { flush(); });
        window_.addShortcut(ui::ControlModifier,'n',[this] { newDraft(); });
        window_.addShortcut(ui::ControlModifier,'l',[this] { toggleNavigator(); });
        window_.addShortcut(ui::ControlModifier,'o',[this] { filePage(Page::Import); });
        window_.addShortcut(ui::ControlModifier,'e',[this] { filePage(Page::Export); });
        window_.addShortcut(ui::ControlModifier,'f',[this] { openFind(); });
        window_.addShortcut(ui::ControlModifier,'b',[this] { if (bold_->isEnabled()) body_->wrap("**"); });
        window_.addShortcut(ui::ControlModifier,'i',[this] { if (italic_->isEnabled()) body_->wrap("*"); });
        window_.addShortcut(ui::NoModifier,ui::key::F1+10,[this] { toggleFocus(); }); // F11
        window_.addShortcut(ui::NoModifier,ui::key::Escape,[this] {
            if (fullFocus_) toggleFocus();
            else if (findVisible_) showFind(false);
            else if (reading_) toggleRead();
            else page(Page::Write);
        });
    }

    ui::Window& window_;
    Library& library_;
    Projects projects_;
    bool appliance_, navigator_=true, fullFocus_=false, previousFullscreen_=false, previousNavigator_=true;
    bool dirty_=false, loading_=false, findVisible_=false, reading_=false;
    Page page_=Page::Write;
    WritingPlace place_;
    Draft current_{};
    std::vector<Project> allProjects_;
    std::vector<Module> modules_;
    std::vector<Entry> writings_, filtered_;
    double railTop_=0, railWidth_=0;
    ui::RectF paperRect_, toolbarRect_;
    std::vector<ui::RectF> toolbarGroups_;
    Appearance appearance_;
    base::Settings preferences_;
    ui::WindowHeader* header_;
    ui::IconImage* logo_;
    RecessedGlyph* projectMark_;
    ui::ComboBox *projectChoice_, *writingChoice_, *font_, *size_, *align_, *style_;
    ui::Label *brand_, *projectTitle_, *projectKind_, *writingLabel_, *rendered_, *count_, *status_, *location_, *section_;
    ui::ScrollView* preview_;
    ui::ListView *moduleList_, *writingList_;
    ui::TextField *title_, *search_, *replacement_, *filter_, *path_;
    Manuscript* body_;
    WorkButton *navigation_, *focus_, *cloudButton_, *appearanceButton_, *newWriting_, *moduleButton_, *newProject_, *up_, *down_;
    WorkButton *history_, *undo_, *redo_, *bold_, *italic_, *indent_, *outdent_, *find_, *previewButton_, *next_, *replace_, *endFind_;
    WorkButton *emptyNew_, *browse_, *submit_, *back_, *import_, *export_, *move_, *delete_;
    std::unique_ptr<ui::DialogWindow> movePanel_;
    ui::FileChooser chooser_;
    ApplianceFiles applianceFiles_;
    ui::ConfirmDialog confirm_;
    base::Timer saveTimer_;
    ProjectPanel projectPanel_;
    VersionPanel versions_;
    CloudPanel cloud_;
};
} // namespace nordwrite

int main(int argc, char** argv)
{
    bool appliance = false;
    std::filesystem::path input;
    for (int i=1; i<argc; ++i) {
        const std::string arg(argv[i]);
        if (arg == "--appliance") appliance = true;
        else if (arg == "--import" && i + 1 < argc && input.empty()) input = argv[++i];
        else if (!arg.starts_with('-') && input.empty()) input = arg;
        else { std::cerr << "Usage: nord-write [--appliance] [--import FILE]\n"; return 2; }
    }
    if (appliance && !input.empty()) { std::cerr << "Use Import inside the appliance.\n"; return 2; }
    try {
        cutefish::ui::Application app(argc,argv);
        app.setApplicationId("org.nordos.write");
        nordwrite::Library library;
        cutefish::ui::Window window;
        window.setTitle("Nord Write"); window.setMinimumSize({620,480}); window.resize({1200,770});
        auto editor = std::make_unique<nordwrite::Editor>(window,library,appliance);
        auto* workspace = editor.get();
        window.setContentView(std::move(editor)); window.show();
        if (appliance) window.setFullScreen(true);
        workspace->start(input);
        int result = app.run();
        return workspace->flush() ? result : 1;
    } catch (const std::exception& error) {
        std::cerr << "Nord Write: " << error.what() << '\n'; return 1;
    }
}
