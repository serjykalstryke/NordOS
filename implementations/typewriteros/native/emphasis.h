#pragma once
#include <algorithm>
#include <optional>
#include <string_view>

namespace nordwrite {

// The editor's supported inline styles use matching asterisk delimiters.
// Positions, like Cutefish TextArea's, are UTF-8 byte offsets.
struct MarkedRange { size_t open, close; };

inline std::optional<MarkedRange> surroundingMark(std::string_view text, size_t begin, size_t end, size_t width) {
    size_t left=begin, right=end;
    while (left && text[left-1]=='*') --left;
    while (right<text.size() && text[right]=='*') ++right;
    auto hasMark=[width](size_t n){return width==1 ? n%2==1 : n>=2;};
    // Also handles a new, empty formatted range while the caret sits between its marks.
    if (hasMark(begin-left) && hasMark(right-end) && (!left || text[left-1]!='\\'))
        return MarkedRange{begin-width,end};

    size_t start=begin ? text.rfind('\n',begin-1) : std::string_view::npos;
    start=start==std::string_view::npos ? 0 : start+1;
    const auto stop=std::min(text.find('\n',end),text.size());
    std::optional<size_t> opener;
    for (auto i=text.find('*',start); i<stop; i=text.find('*',i)) {
        size_t j=i+1;
        while(j<stop && text[j]=='*') ++j;
        size_t n=j-i;
        bool escaped=i && text[i-1]=='\\';
        // For a triple run the inner delimiter is italic on the opening side.
        if (!escaped && n<=3 && hasMark(n)) {
            if (opener) {
                size_t close=i+(width==2 && n==3 ? 1 : 0);
                if (*opener+width<=begin && end<=close) return MarkedRange{*opener,close};
                opener.reset();
            } else opener=i+(width==1 && n==3 ? 2 : 0);
        }
        i=j;
    }
    return {};
}
} // namespace nordwrite
