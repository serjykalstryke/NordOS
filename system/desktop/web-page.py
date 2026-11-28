#!/usr/bin/python3
import sys
from urllib.parse import urlsplit

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("WebKit2", "4.1")
from gi.repository import Gtk, WebKit2


def host_for(uri):
    try:
        url = urlsplit(uri)
        if url.scheme in ("http", "https") and not url.username and not url.password:
            return url.hostname
    except ValueError:
        pass
    return None


def main(uri):
    if not host_for(uri):
        return 2

    window = Gtk.Window(title="Web Page")
    window.set_default_size(900, 650)
    header = Gtk.HeaderBar(title=host_for(uri), show_close_button=True)
    header.set_decoration_layout(":close")
    window.set_titlebar(header)
    view = WebKit2.WebView()

    def decide(web_view, decision, kind):
        if kind == WebKit2.PolicyDecisionType.RESPONSE:
            return False
        destination = decision.get_navigation_action().get_request().get_uri()
        if not host_for(destination):
            decision.ignore()
            return True
        if kind == WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION:
            decision.ignore()
            web_view.load_uri(destination)
            return True
        return False

    def loaded(web_view, event):
        if event in (WebKit2.LoadEvent.COMMITTED, WebKit2.LoadEvent.FINISHED):
            address = web_view.get_uri() or ""
            header.set_title(host_for(address) or "Web Page")
            header.set_subtitle("Unencrypted connection" if address.startswith("http:") else None)

    view.connect("decide-policy", decide)
    view.connect("load-changed", loaded)
    window.connect("destroy", Gtk.main_quit)
    window.add(view)
    view.load_uri(uri)
    window.show_all()
    Gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]) if len(sys.argv) == 2 else 2)
