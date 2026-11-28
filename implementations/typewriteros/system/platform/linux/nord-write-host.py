#!/usr/bin/python3
"""Linux window and persistent browser storage for the Nord Write application.

The application launcher supervises the local document service. Exit status 75
requests a service restart after the user chooses Try again in this window.
"""

import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlsplit

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("WebKit2", "4.1")
from gi.repository import Gio, GLib, Gtk, WebKit2


ORIGIN = "http://127.0.0.1:8787"
BUNDLE_RESOURCES = Path("/opt/nordos-cloud/applications/Nord Write.app/Contents/Resources")


def xdg_directory(variable, fallback):
    value = os.environ.get(variable)
    candidate = Path(value) if value else Path(fallback)
    return candidate if candidate.is_absolute() else Path(fallback)


def private_directory(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.chmod(0o700)
    return path


def local_uri(uri):
    try:
        parsed = urlsplit(uri)
        return (parsed.scheme == "http" and parsed.hostname == "127.0.0.1"
                and parsed.port == 8787 and not parsed.username and not parsed.password)
    except (TypeError, ValueError):
        return False


def external_uri(uri):
    try:
        parsed = urlsplit(uri)
        return (parsed.scheme in ("https", "http") and bool(parsed.hostname)
                and not parsed.username and not parsed.password)
    except (TypeError, ValueError):
        return False


def export_name(suggested):
    name = (suggested or "Untitled.md").replace("\\", "/").rsplit("/", 1)[-1]
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip(" .") or "Untitled.md"
    if not name.lower().endswith(".md"):
        name += ".md"
    # Keep enough room for WebKit's temporary download suffix on common filesystems.
    while len(name.encode("utf-8")) > 180:
        name = name[:-4] + ".md"
    return name


def available_name(directory, filename):
    candidate = directory / filename
    stem, suffix = candidate.stem, candidate.suffix
    number = 2
    while candidate.exists() or candidate.is_symlink():
        candidate = directory / f"{stem} ({number}){suffix}"
        number += 1
    return candidate.name


class NordWrite(Gtk.Application):
    def __init__(self, startup_error=None):
        super().__init__(application_id="org.nordos.write", flags=Gio.ApplicationFlags.FLAGS_NONE)
        self.startup_error = startup_error
        self.window = None
        self.view = None
        self.exit_status = 0
        self.downloads = {}

    def do_activate(self):
        if self.window:
            self.window.present()
            return
        self.window = Gtk.ApplicationWindow(application=self, title="Nord Write")
        self.window.set_wmclass("nord-write", "NordWrite")
        self.window.set_role("nord-write")
        self.window.set_default_size(1120, 760)
        self.window.set_decorated(False)
        self.window.maximize()
        self.stack = Gtk.Stack()
        self.window.add(self.stack)
        self.error_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
        self.error_box.set_halign(Gtk.Align.CENTER)
        self.error_box.set_valign(Gtk.Align.CENTER)
        self.error_box.set_margin_start(40)
        self.error_box.set_margin_end(40)
        image = Gtk.Image.new_from_file(str(BUNDLE_RESOURCES / "icon.svg"))
        image.set_pixel_size(72)
        self.error_box.pack_start(image, False, False, 4)
        heading = Gtk.Label()
        heading.set_markup('<span size="24000" weight="light">A little pause for your words.</span>')
        self.error_box.pack_start(heading, False, False, 0)
        self.error_message = Gtk.Label()
        self.error_message.set_line_wrap(True)
        self.error_message.set_max_width_chars(65)
        self.error_message.set_justify(Gtk.Justification.CENTER)
        self.error_box.pack_start(self.error_message, False, False, 0)
        retry = Gtk.Button.new_with_label("Try again")
        retry.get_style_context().add_class("suggested-action")
        retry.set_halign(Gtk.Align.CENTER)
        retry.connect("clicked", self.retry)
        self.error_box.pack_start(retry, False, False, 6)
        hint = Gtk.Label(label="F1 opens network settings and system shortcuts.")
        hint.get_style_context().add_class("dim-label")
        self.error_box.pack_start(hint, False, False, 4)
        self.stack.add_named(self.error_box, "error")

        self.page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.notice = Gtk.InfoBar()
        self.notice.set_show_close_button(True)
        self.notice.set_message_type(Gtk.MessageType.INFO)
        self.notice_label = Gtk.Label()
        self.notice_label.set_line_wrap(True)
        self.notice_label.set_selectable(True)
        self.notice.get_content_area().add(self.notice_label)
        self.notice.connect("response", lambda *_: self.notice.hide())
        self.page.pack_start(self.notice, False, False, 0)
        self.stack.add_named(self.page, "page")
        self.window.show_all()
        self.notice.hide()
        if self.startup_error:
            self.show_error(self.startup_error)
            return
        try:
            self.create_web_view()
        except Exception:
            # Detailed Python diagnostics go to the private session log, never
            # into the writing surface or a terminal window.
            import traceback
            traceback.print_exc()
            self.show_error("Nord Write could not open its writing window. Your saved documents remain on this device. Choose Try again to reopen it.")

    def create_web_view(self):
        home = Path.home()
        data = private_directory(xdg_directory("XDG_DATA_HOME", home / ".local/share") / "nord-write")
        cache = private_directory(xdg_directory("XDG_CACHE_HOME", home / ".cache") / "nord-write")
        manager = WebKit2.WebsiteDataManager(base_data_directory=str(data), base_cache_directory=str(cache))
        context = WebKit2.WebContext.new_with_website_data_manager(manager)
        # This must precede WebView creation. No sandbox-disabling environment
        # override or command-line option is used by the application.
        context.set_sandbox_enabled(True)
        if not context.get_sandbox_enabled():
            raise RuntimeError("The writing window sandbox could not be enabled.")
        context.get_cookie_manager().set_persistent_storage(str(data / "cookies.sqlite"), WebKit2.CookiePersistentStorage.SQLITE)
        context.set_spell_checking_enabled(True)
        context.connect("download-started", self.download_started)
        self.context = context
        self.view = WebKit2.WebView.new_with_context(context)
        settings = self.view.get_settings()
        settings.set_enable_developer_extras(False)
        settings.set_enable_write_console_messages_to_stdout(False)
        settings.set_media_playback_requires_user_gesture(True)
        settings.set_allow_file_access_from_file_urls(False)
        settings.set_allow_universal_access_from_file_urls(False)
        self.view.connect("decide-policy", self.decide_policy)
        self.view.connect("permission-request", self.deny_permission)
        self.view.connect("context-menu", lambda *_: True)
        self.view.connect("load-failed", self.load_failed)
        self.view.connect("web-process-terminated", self.process_terminated)
        self.view.connect("close", lambda *_: self.window.close())
        self.page.pack_start(self.view, True, True, 0)
        self.view.show()
        self.stack.set_visible_child_name("page")
        self.view.load_uri(ORIGIN + "/")

    def show_error(self, message):
        self.error_message.set_text(message)
        self.stack.set_visible_child_name("error")

    def retry(self, _button):
        self.exit_status = 75
        self.quit()

    def show_notice(self, message):
        self.notice_label.set_text(message)
        self.notice.show_all()

    def deny_permission(self, _view, request):
        request.deny()
        return True

    def decide_policy(self, view, decision, kind):
        if kind == WebKit2.PolicyDecisionType.RESPONSE:
            return False
        uri = decision.get_navigation_action().get_request().get_uri() or ""
        # Blob URLs are used only for the editor's explicit Markdown exports.
        if local_uri(uri) or uri.startswith("blob:" + ORIGIN + "/"):
            if kind == WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION:
                decision.ignore()
                if local_uri(uri):
                    view.load_uri(uri)
                return True
            return False
        decision.ignore()
        if external_uri(uri):
            try:
                subprocess.Popen(["/usr/local/bin/typewriter-web-page", uri], close_fds=True,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                self.show_notice("This web page could not be opened. Your writing is still here.")
        return True

    def load_failed(self, _view, _event, uri, error):
        if local_uri(uri):
            # WebKit emits cancellation errors during intentional navigation.
            if error.matches(WebKit2.NetworkError.quark(), WebKit2.NetworkError.CANCELLED):
                return True
            self.show_error("The writing service is unavailable. Your saved drafts remain on this device. Choose Try again to restart it.")
            return True
        return False

    def process_terminated(self, _view, _reason):
        self.show_error("The writing window stopped. Your saved drafts remain on this device. Choose Try again to reopen it.")

    def download_started(self, _context, download):
        uri = download.get_request().get_uri() or ""
        if not uri.startswith("blob:" + ORIGIN + "/"):
            download.cancel()
            self.show_notice("Only document exports can be saved from the writing window.")
            return
        self.downloads[download] = {"cancelled": False, "failed": False, "path": None}
        download.connect("decide-destination", self.decide_destination)
        download.connect("failed", self.download_failed)
        download.connect("finished", self.download_finished)

    def decide_destination(self, download, suggested_filename):
        details = self.downloads[download]
        try:
            documents = Path(GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOCUMENTS) or Path.home() / "Documents")
            documents.mkdir(mode=0o700, parents=True, exist_ok=True)
            filename = available_name(documents, export_name(suggested_filename))
        except OSError:
            details["cancelled"] = True
            download.cancel()
            self.show_notice("Your Documents folder could not be opened. Your draft remains saved in Nord Write.")
            return True
        chooser = Gtk.FileChooserDialog(title="Export document", transient_for=self.window,
                                        action=Gtk.FileChooserAction.SAVE)
        chooser.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Save document", Gtk.ResponseType.ACCEPT)
        chooser.set_default_response(Gtk.ResponseType.ACCEPT)
        chooser.set_do_overwrite_confirmation(True)
        chooser.set_create_folders(True)
        chooser.set_current_folder(str(documents))
        chooser.set_current_name(filename)
        file_filter = Gtk.FileFilter()
        file_filter.set_name("Markdown document (.md)")
        file_filter.add_pattern("*.md")
        chooser.add_filter(file_filter)
        accepted = chooser.run() == Gtk.ResponseType.ACCEPT
        selected = chooser.get_filename() if accepted else None
        chooser.destroy()
        if not selected:
            details["cancelled"] = True
            download.cancel()
            return True
        destination = Path(selected)
        details["path"] = destination
        # Replacing an existing path is possible only after the standard Save
        # dialog's explicit confirmation. Default suggestions never collide.
        download.set_allow_overwrite(destination.exists())
        download.set_destination(destination.as_uri())
        return True

    def download_failed(self, download, _error):
        details = self.downloads.get(download, {})
        details["failed"] = True
        if not details.get("cancelled"):
            self.show_notice("The export could not be saved. Your draft remains in Nord Write. Try exporting to another folder.")

    def download_finished(self, download):
        details = self.downloads.pop(download, {})
        if not details.get("cancelled") and not details.get("failed") and details.get("path"):
            self.show_notice(f"Export saved to {details['path']}")


def main():
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--startup-error")
    args, _ = parser.parse_known_args()
    GLib.set_application_name("Nord Write")
    GLib.set_prgname("nord-write")
    application = NordWrite(args.startup_error)
    status = application.run([sys.argv[0]])
    return application.exit_status or status


if __name__ == "__main__":
    sys.exit(main())
