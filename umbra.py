#!/usr/bin/python3
"""Umbra, an offline LaTeX editor. Usage: umbra.py [folder or file.tex]"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import gi
for _name, _version in (("Gdk", "3.0"), ("Gtk", "3.0"), ("GtkSource", "4"), ("EvinceDocument", "3.0"),
                        ("EvinceView", "3.0")):
    gi.require_version(_name, _version)
from gi.repository import EvinceDocument, EvinceView, Gdk, GdkPixbuf, Gio, GLib, Gtk, GtkSource, Pango  # noqa: E402

import engine  # noqa: E402
import runner  # noqa: E402
import templates  # noqa: E402
import update  # noqa: E402

NAME = "Umbra"
APP = "io.github.hontonoshin.Umbra"
HOME = Path.home()
SETTINGS = Path(GLib.get_user_config_dir()) / "umbra.json"
BACKUPS = Path(GLib.get_user_data_dir()) / "umbra/backups"
CACHE = Path(GLib.get_user_cache_dir()) / "umbra"
TEXT = (".tex", ".bib", ".sty", ".cls", ".bst", ".txt", ".md", ".csv", ".dat", ".tikz", ".pgf", ".def", ".cfg", ".log")
VIEW = (".pdf", ".png", ".jpg", ".jpeg", ".svg", ".eps", ".ps", ".gif", ".webp", ".tif", ".tiff", ".odt", ".docx",
        ".xlsx", ".ods", ".html")     # opened in their usual program
PICTURE = str(Path(__file__).resolve().parent / "cat.svg")
LETTERS = {"old": {"o": "o`", "g": "g`"}, "new": {"o": "ö", "g": "ğ", "s": "ş", "c": "ç"}}      # typed with Alt
MANY = 1000     # most entries shown of one folder

CSS = b"""
window, .side treeview, .notes { background-color: #0d0f14; color: #c9ced8; }
headerbar { background: #12151c; border-color: #1d222c; box-shadow: none; }
.side treeview:selected, .notes row:selected { background-color: #263042; color: #ffffff; }
textview.code { font-family: monospace; font-size: 11.5pt; }
.bar { background-color: #12151c; padding: 3px 10px; color: #8d95a5; }
.error { color: #ff7b72; }  .warning { color: #e3b341; }  .good { color: #7ec699; }
.hint { color: #6b7385; }
.letters { background-color: #12151c; padding: 3px 8px; }
.letters button { min-width: 22px; min-height: 22px; padding: 1px 7px; }
.home { background-color: #0f1218; }
.home .kind { color: #8d95a5; font-weight: bold; }
.home button.flat { padding: 6px 12px; }
.home button.flat:hover, .home button.flat:focus { background: #1a2030; }
paned > separator { background-color: #1d222c; }
"""


class Doc:
    """An open text file. It stays in memory while another file is shown, with its own undo history."""

    def __init__(self, path):
        self.path = path
        text, stamp = engine.load(path)
        self.locked = False     # True: only to look at
        self.buffer = GtkSource.Buffer()
        self.buffer.set_highlight_matching_brackets(True)
        manager = GtkSource.LanguageManager.get_default()
        language = manager.get_language("latex") if path.endswith((".tex", ".sty", ".cls", ".tikz", ".pgf")) \
            else manager.guess_language(path, None)
        if language:
            self.buffer.set_language(language)
        schemes = GtkSource.StyleSchemeManager.get_default()
        for name in ("umbra-dark", "Adwaita-dark", "oblivion", "cobalt"):
            if schemes.get_scheme(name):
                self.buffer.set_style_scheme(schemes.get_scheme(name))
                break
        self.saved_copy = False
        self.fill(text, stamp)

    def fill(self, text, stamp):
        self.stamp = stamp
        self.buffer.begin_not_undoable_action()
        self.buffer.set_text(text)
        self.buffer.end_not_undoable_action()
        self.buffer.set_modified(False)
        self.buffer.place_cursor(self.buffer.get_start_iter())

    def line(self):
        return self.buffer.get_iter_at_mark(self.buffer.get_insert()).get_line() + 1

    def reload(self):
        line = self.line()
        self.fill(*engine.load(self.path))
        self.buffer.place_cursor(self.buffer.get_iter_at_line(min(line, self.buffer.get_line_count()) - 1))

    def text(self):
        return self.buffer.get_text(self.buffer.get_start_iter(), self.buffer.get_end_iter(), True)

    def write(self, expected):
        """Save, if the file on the disk is still the expected one."""
        if not self.saved_copy:
            engine.back_up(os.path.realpath(self.path), BACKUPS)
        self.stamp = engine.write_text(self.path, self.text(), expected)
        self.saved_copy = True
        self.buffer.set_modified(False)


def picture(path, width=-1, height=-1):
    """An image that stays sharp when the window moves to a screen with another scale."""
    image = Gtk.Image()

    def paint(*_):
        scale = image.get_scale_factor()
        try:
            pixels = GdkPixbuf.Pixbuf.new_from_file_at_size(path, *(n * scale if n > 0 else -1 for n in (width, height)))
        except GLib.Error:
            return      # without its picture the button still has a name
        image.set_from_surface(Gdk.cairo_surface_create_from_pixbuf(pixels, scale, None))
    image.connect("notify::scale-factor", paint)
    paint()
    return image


class Window(Gtk.ApplicationWindow):
    def __init__(self, app):
        screen = Gdk.Display.get_default().get_monitor(0).get_workarea()
        super().__init__(application=app, title=NAME, default_width=min(1500, screen.width - 40),
                         default_height=min(900, screen.height - 60))
        if screen.width < 1440 or screen.height < 850:
            self.maximize()
        try:
            self.settings = json.loads(SETTINGS.read_text(encoding="utf-8"))
            assert isinstance(self.settings, dict)
        except (OSError, ValueError, AssertionError):
            self.settings = {}
        recent = self.settings.get("recent", [self.settings.get("folder")])
        self.recent = [p for p in recent if isinstance(p, str)][:20] if isinstance(recent, list) else []
        self.docs, self.doc = {}, None
        self.folder = self.root = None
        self.compiler, self.busy, self.closing = engine.Compiler(), False, False
        self.again = None       # main file of a compile that waits for the running one
        self.opened, self.listing, self.filling = set(), None, False
        try:
            CACHE.mkdir(parents=True, exist_ok=True, mode=0o700)
            self.shown = tempfile.TemporaryDirectory(dir=CACHE, prefix="pdf-")
        except OSError:
            self.shown = tempfile.TemporaryDirectory(prefix="umbra-")
        self.shown_number, self.shown_root = 0, None
        self.build()
        self.connect("delete-event", self.on_close)
        self.connect("focus-in-event", self.on_focus)

    # ---- the window ----

    def build(self):
        def button(icon, tip, action):
            b = Gtk.Button.new_from_icon_name(icon, Gtk.IconSize.BUTTON)
            b.set_tooltip_text(tip)
            b.set_action_name("win." + action)
            return b

        for name, keys, run in (
                ("save", ["<Primary>s"], lambda: self.save_all() and self.compile()),
                ("save-only", ["<Primary><Shift>s"], self.save_all),
                ("stop", ["<Primary>period"], self.stop),
                ("open", ["<Primary>o"], self.ask_folder),
                ("new", ["<Primary>n"], self.ask_new),
                ("paper", ["<Primary><Shift>n"], lambda: self.turn("choose")),
                ("home", ["<Alt>Home"], lambda: self.turn("start")),
                ("letters", ["F8"], self.toggle_letters),
                ("tree", ["F9"], lambda: self.side.set_visible(not self.side.get_visible())),
                ("find", ["<Primary>f"], self.show_find),
                ("comment", ["<Primary>slash"], self.toggle_comment),
                ("show", ["<Primary>j"], self.show_in_pdf),
                ("bigger", ["<Primary>plus", "<Primary>equal", "<Primary>KP_Add"], lambda: self.zoom(True)),
                ("smaller", ["<Primary>minus", "<Primary>KP_Subtract"], lambda: self.zoom(False)),
                ("fit", ["<Primary>0", "<Primary>KP_0"], self.fit),
                ("dark", ["<Primary>d"], self.toggle_dark)):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", lambda _a, _p, f=run: f())
            self.add_action(action)
            self.get_application().set_accels_for_action("win." + name, keys)

        for key in "ogsc":
            for name, keys, large in ((key, f"<Alt>{key}", False), (key + "-large", f"<Alt><Shift>{key}", True)):
                self.letter_action("letter-" + name, keys, lambda k=key, large=large: self.letter(k, large))
        self.letter_action("letter-tutuq", "<Alt>apostrophe", lambda: self.type("'"))

        self.header = Gtk.HeaderBar(show_close_button=True, title=NAME)
        self.compile_button = Gtk.Button(label="Compile", tooltip_text="Save and compile (Ctrl+S)")
        self.compile_button.get_style_context().add_class("suggested-action")
        self.compile_button.connect("clicked", lambda _b: self.stop() if self.busy else self.lookup_action("save").activate(None))
        left = (button("go-home-symbolic", "Start page (Alt+Home)", "home"),
                button("folder-open-symbolic", "Open a folder (Ctrl+O)", "open"),
                button("document-new-symbolic", "New file (Ctrl+N)", "new"),
                button("view-list-symbolic", "Show or hide the files (F9)", "tree"),
                Gtk.Button(label="o‘", tooltip_text="Uzbek letters (F8)", action_name="win.letters"),
                self.compile_button)
        right = (button("weather-clear-night-symbolic", "Dark pages (Ctrl+D)", "dark"),
                 button("zoom-in-symbolic", "Larger pages (Ctrl+plus)", "bigger"),
                 button("zoom-out-symbolic", "Smaller pages (Ctrl+minus)", "smaller"),
                 button("go-next-symbolic", "Show this line in the PDF (Ctrl+J)", "show"))
        self.update_button = Gtk.Button(label="Update", tooltip_text=f"Umbra {update.VERSION}: look for a newer version on GitHub")
        self.update_button.connect("clicked", lambda _b: self.check_update())
        self.header.pack_end(self.update_button)
        for b in left:
            self.header.pack_start(b)
        for b in right:
            self.header.pack_end(b)
        self.work_buttons = left + right        # only of use while a paper is open
        self.header.show_all()
        self.set_titlebar(self.header)

        # files: shown name, path, is a folder, icon
        self.store = Gtk.TreeStore(str, str, bool, str)
        self.tree = Gtk.TreeView(model=self.store, headers_visible=False)
        column = Gtk.TreeViewColumn()
        icon, label = Gtk.CellRendererPixbuf(), Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.MIDDLE)
        column.pack_start(icon, False)
        column.add_attribute(icon, "icon-name", 3)
        column.pack_start(label, True)
        column.add_attribute(label, "text", 0)
        self.tree.append_column(column)
        self.tree.connect("row-activated", self.on_row)
        self.tree.connect("row-expanded", self.on_expanded)
        self.tree.connect("row-collapsed", self.on_collapsed)
        self.tree.set_activate_on_single_click(True)
        self.side = Gtk.ScrolledWindow()
        self.side.get_style_context().add_class("side")
        self.side.add(self.tree)

        # code, with the search line and the list of problems
        self.code = GtkSource.View(show_line_numbers=True, highlight_current_line=True, monospace=True, auto_indent=True,
                                   tab_width=2, insert_spaces_instead_of_tabs=True, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                                   left_margin=8, sensitive=False)
        self.code.get_style_context().add_class("code")
        code_scroll = Gtk.ScrolledWindow()
        code_scroll.add(self.code)
        nothing = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, valign=Gtk.Align.CENTER)
        nothing.add(picture(PICTURE, 200, 175))
        nothing.add(Gtk.Label(label="Choose a file"))
        nothing.get_style_context().add_class("hint")
        self.code_stack = Gtk.Stack()
        self.code_stack.add_named(nothing, "nothing")
        self.code_stack.add_named(code_scroll, "code")
        self.find_settings = GtkSource.SearchSettings(wrap_around=True)
        self.find_context = None
        self.find_entry = Gtk.SearchEntry()
        self.find_entry.connect("search-changed", lambda _e: self.find(True, False))
        self.find_entry.connect("activate", lambda _e: self.find(True, True))
        self.find_entry.connect("next-match", lambda _e: self.find(True, True))
        self.find_entry.connect("previous-match", lambda _e: self.find(False, True))
        self.find_entry.connect("stop-search", lambda _e: self.hide_find())
        self.find_bar = Gtk.Revealer()
        self.find_bar.add(self.find_entry)
        self.notes = Gtk.ListBox()
        self.notes.get_style_context().add_class("notes")
        self.notes.connect("row-activated", lambda _l, row: row.note.path and self.jump(row.note.path, row.note.line))
        self.notes_scroll = Gtk.ScrolledWindow(max_content_height=190, propagate_natural_height=True, no_show_all=True)
        self.notes_scroll.add(self.notes)
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        left.pack_start(self.find_bar, False, False, 0)
        self.letters = Gtk.Box(spacing=3, no_show_all=True)
        self.letters.get_style_context().add_class("letters")
        left.pack_start(self.letters, False, False, 0)
        self.fill_letters()
        self.letters.set_visible(self.settings.get("letters") is True)
        left.pack_start(self.code_stack, True, True, 0)
        left.pack_start(self.notes_scroll, False, False, 0)

        # pages
        self.model = None
        self.pages, self.framed = None, False       # framed: Ctrl+J has drawn its frame
        self.pages_scroll = Gtk.ScrolledWindow()
        self.new_view()
        self.empty = Gtk.Label(label="The PDF appears here after Ctrl+S")
        self.empty.get_style_context().add_class("hint")
        self.right = Gtk.Stack()
        self.right.add_named(self.empty, "empty")
        self.right.add_named(self.pages_scroll, "pages")

        self.inner = Gtk.Paned()
        self.inner.pack1(left, True, False)
        self.inner.pack2(self.right, True, False)
        self.outer = Gtk.Paned()
        self.outer.pack1(self.side, False, False)
        self.outer.pack2(self.inner, True, False)
        self.outer.set_position(self.number("files_width", 220))
        self.inner.set_position(self.number("code_width", 640))
        self.status = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END)
        self.status.get_style_context().add_class("bar")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.stack = Gtk.Stack()
        self.stack.add_named(self.build_start(), "start")
        self.stack.add_named(self.build_choose(), "choose")
        self.stack.add_named(self.outer, "work")
        box.pack_start(self.stack, True, True, 0)
        box.pack_start(self.status, False, False, 0)
        self.add(box)
        self.notes.show()
        box.show_all()
        self.connect("key-press-event", self.on_key)
        self.turn("start")

    # ---- the start page and the choice of a new paper ----

    def build_start(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER)
        page.add(picture(PICTURE, 320, 280))
        row = Gtk.Box(spacing=10, halign=Gtk.Align.CENTER)
        for words, action, tip in (("New paper", "paper", "Ctrl+Shift+N"), ("Open a folder", "open", "Ctrl+O")):
            b = Gtk.Button(label=words, action_name="win." + action, tooltip_text=tip)
            row.add(b)
            if action == "paper":
                b.get_style_context().add_class("suggested-action")
                self.first_button = b
        page.add(row)
        self.recent_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.add(self.recent_box)
        return self.home(page)

    def build_choose(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=22, valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER,
                       margin=20)
        kinds = {}
        for t in templates.ALL:
            kinds.setdefault(t.kind, []).append(t)
        rows = [["Presentation"], [k for k in kinds if k != "Presentation"]]
        for row in rows:
            line = Gtk.Box(spacing=40, halign=Gtk.Align.CENTER)
            for kind in row:
                group = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
                title = Gtk.Label(label=kind, xalign=0, margin_start=12)
                title.get_style_context().add_class("kind")
                group.add(title)
                cards = Gtk.Box(spacing=6)
                for t in kinds[kind]:
                    face = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
                    face.add(picture(templates.picture(t), height=200))
                    face.add(Gtk.Label(label=t.name))
                    card = Gtk.Button(relief=Gtk.ReliefStyle.NONE)
                    card.add(face)
                    card.connect("clicked", lambda _b, t=t: self.new_paper(t))
                    cards.add(card)
                group.add(cards)
                line.add(group)
            page.add(line)
        return self.home(page)

    @staticmethod
    def home(page):
        scroll = Gtk.ScrolledWindow()
        scroll.add(page)
        scroll.get_child().get_style_context().add_class("home")
        return scroll

    def turn(self, name):
        """Show the start page, the choice of a new paper, or the paper that is open."""
        if name == "start":
            for b in self.recent_box.get_children():
                self.recent_box.remove(b)
            for path in [p for p in self.recent if os.path.isdir(p)][:5]:
                b = Gtk.Button(relief=Gtk.ReliefStyle.NONE)
                words = Gtk.Label(ellipsize=Pango.EllipsizeMode.MIDDLE, max_width_chars=70)
                shown = [GLib.markup_escape_text(GLib.filename_display_name(w)) for w in
                         (os.path.basename(path) or path, os.path.dirname(path).replace(str(HOME), "~", 1))]
                words.set_markup(f'{shown[0]}   <span foreground="#6b7385">{shown[1]}</span>')
                b.add(words)
                b.connect("clicked", lambda _b, p=path: self.open_path(p))
                self.recent_box.add(b)
            self.recent_box.show_all()
        self.stack.set_visible_child_name(name)
        work = name == "work"
        for b in self.work_buttons:
            b.set_visible(work)
        for action in ("save", "save-only", "stop", "new", "home", "tree", "letters", "find", "comment", "show", "bigger", "smaller",
                       "fit", "dark"):
            self.lookup_action(action).set_enabled(work or action == "home")
        if work:
            self.refresh_title()
        else:
            self.header.set_title(NAME if name == "start" else "New paper")
            self.header.set_subtitle(None)
            self.say("")
            self.first_button.grab_focus()

    def on_key(self, _window, event):
        """Escape leads back: from the choice to the start page, from there to the paper that is open."""
        page = self.stack.get_visible_child_name()
        if event.keyval != Gdk.KEY_Escape or page == "work":
            return False
        if self.folder:
            self.turn("work")
        elif page == "choose":
            self.turn("start")
        return True

    def new_paper(self, template):
        if self.busy:
            self.say("Wait for the compile to end first", "warning")
            return
        d = Gtk.FileChooserNative.new("Name of the new folder", self, Gtk.FileChooserAction.SAVE, "Create", "Cancel")
        near = os.path.dirname(self.recent[0]) if self.recent else ""
        folder = near if os.path.isdir(near) else str(HOME)
        d.set_current_folder(folder)
        name = {"Presentation": "talk", "Blank": "text", "Article": "article"}.get(template.kind, "kurs-ishi")
        names = (name, *(f"{name}-{i}" for i in range(2, 1000)))
        d.set_current_name(next((n for n in names if not os.path.lexists(os.path.join(folder, n))), name))
        path = d.get_filename() if d.run() == Gtk.ResponseType.ACCEPT else None
        d.destroy()
        if not path:
            return
        try:
            templates.create(template, path)
        except OSError as e:
            self.say(e.args[0] if len(e.args) == 1 else str(e), "error")
            return
        self.open_path(path)
        if self.folder == path:
            self.compile()

    # ---- update ----

    def in_background(self, work, done):
        """Run work() in a thread, then done(result, error) in the window."""
        def finish(result, error):
            if not self.closing:
                self.update_button.set_sensitive(True)
                done(result, error)

        def run():
            try:
                result, error = work(), None
            except Exception as e:
                result, error = None, e
            GLib.idle_add(finish, result, error)
        self.update_button.set_sensitive(False)
        threading.Thread(target=run, daemon=True).start()

    def check_update(self):
        self.say("Looking for a newer version …")
        self.in_background(update.check, self.offer_update)

    def offer_update(self, release, error):
        if error:
            none_yet = getattr(error, "code", None) == 404
            self.say("There is no release yet" if none_yet else f"Could not reach GitHub: {error}", "warning")
            return
        if not release:
            self.say(f"Umbra {update.VERSION} is the newest version", "good")
            return
        self.say("")
        way = update.way(release)
        if self.ask(f"Umbra {release.version} is available", f"This is version {update.VERSION}.", "Not now",
                    "Open the page" if way == "page" else "Install") != 1:
            return
        if way == "page":
            Gtk.show_uri_on_window(self, release.page, Gdk.CURRENT_TIME)
        elif way == "git":
            self.in_background(lambda: update.pull(release), self.pulled)
        else:
            self.in_background(lambda: update.download(release, CACHE, lambda n: GLib.idle_add(self.say, f"Downloading: {n} %")),
                               self.downloaded)

    def pulled(self, _result, error):
        if error:
            self.say(f"Not updated: {error}", "error")
        else:
            self.say("Updated. Close Umbra and open it again", "good")

    def downloaded(self, setup, error):
        if error:
            self.say(f"Not updated: {error}", "error")
        elif self.on_close():
            self.say("Not updated: there is unsaved text", "warning")
        else:
            update.install(setup)
            self.destroy()

    # ---- Uzbek letters ----

    def letter_action(self, name, keys, run):
        action = Gio.SimpleAction.new(name, None)
        action.connect("activate", lambda *_: run())
        self.add_action(action)
        self.get_application().set_accels_for_action("win." + name, [keys])

    def spelling(self):
        return "new" if self.settings.get("spelling") == "new" else "old"

    def fill_letters(self):
        """Fill the bar with the letters of the chosen spelling."""
        for b in self.letters.get_children():
            self.letters.remove(b)

        def button(words, run, tip=None):
            b = Gtk.Button(label=words, relief=Gtk.ReliefStyle.NONE, focus_on_click=False, tooltip_text=tip)
            b.connect("clicked", lambda _b: run())
            b.show()
            return b
        for key, small in LETTERS[self.spelling()].items():
            for large in (False, True):
                self.letters.pack_start(button(small.capitalize() if large else small, lambda k=key, x=large: self.letter(k, x),
                                               f"Alt+{'Shift+' if large else ''}{key.upper()}"), False, False, 0)
        self.letters.pack_start(button("'", lambda: self.type("'"), "Alt+'"), False, False, 0)
        other = {"old": "new", "new": "old"}[self.spelling()]
        self.letters.pack_end(button({"old": "sh → ş", "new": "ş → sh"}[self.spelling()], lambda: self.change_spelling(other),
                                     f"Letters of the {other} spelling"), False, False, 0)

    def change_spelling(self, name):
        self.settings["spelling"] = name
        self.fill_letters()
        self.keep_settings()

    def toggle_letters(self):
        self.settings["letters"] = not self.letters.get_visible()
        self.letters.set_visible(self.settings["letters"])
        self.keep_settings()

    def letter(self, key, large):
        small = LETTERS[self.spelling()].get(key)
        if small:
            self.type(small.capitalize() if large else small)

    def type(self, words):
        if self.stack.get_visible_child_name() == "work" and self.doc and not self.doc.locked:
            b = self.doc.buffer
            b.begin_user_action()
            b.delete_selection(True, True)
            b.insert_at_cursor(words)
            b.end_user_action()
            self.code.scroll_mark_onscreen(b.get_insert())

    def number(self, key, default):
        value = self.settings.get(key)
        return value if type(value) is int and 50 <= value <= 5000 else default

    def say(self, words, kind=None):
        style = self.status.get_style_context()
        for name in ("error", "warning", "good"):
            style.remove_class(name)
        if kind:
            style.add_class(kind)
        self.status.set_text(words)

    def ask(self, title, words, *choices):
        """Show a question; returns the number of the chosen button, or None."""
        d = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.QUESTION, text=title,
                              secondary_text=words)
        for n, choice in enumerate(choices):
            d.add_button(choice, n)
        answer = d.run()
        d.destroy()
        return answer if answer >= 0 else None

    def refresh_title(self, *_):
        if self.stack.get_visible_child_name() != "work":
            return
        if not self.doc:
            self.header.set_title(os.path.basename(self.folder or "") or NAME)
            self.header.set_subtitle(None)
            return
        mark = "● " if self.doc.buffer.get_modified() else ""
        self.header.set_title(mark + os.path.basename(self.doc.path))
        self.header.set_subtitle(os.path.dirname(self.doc.path).replace(str(HOME), "~", 1))

    # ---- files ----

    def ask_folder(self):
        d = Gtk.FileChooserNative.new("Folder of the paper", self, Gtk.FileChooserAction.SELECT_FOLDER, "Open", "Cancel")
        if self.folder:
            d.set_current_folder(self.folder)
        path = d.get_filename() if d.run() == Gtk.ResponseType.ACCEPT else None
        d.destroy()
        if path:
            self.open_path(path)

    def open_path(self, path):
        path = os.path.abspath(path)
        if os.path.isdir(path):
            folder, file = path, None
        elif os.path.isfile(path):
            folder, file = os.path.dirname(path), path
        else:
            self.say(f"Not found: {path}", "error")
            return
        fresh = None
        if folder != self.folder:
            if file:        # first see whether it can be opened, before anything is closed
                try:
                    fresh = Doc(file)
                except (OSError, ValueError) as e:
                    self.say(f"{os.path.basename(file)}: {e}", "error")
                    return
            if self.busy:
                self.say("Wait for the compile to end, or stop it, before you open another folder", "warning")
                return
            if not self.settle():
                return
            self.docs, self.doc, self.root = {}, None, None
            self.show_doc(None)
            self.folder, self.opened, self.listing = folder, set(), None
            self.recent = [folder, *(p for p in self.recent if p != folder)][:20]
            self.keep_settings()
            self.right.set_visible_child_name("empty")
            self.shown_root = None
            self.fill_tree()
            self.say(folder)
        self.turn("work")
        file = file or (engine.find_root(None, folder) if not self.doc else None)
        if file:
            self.go(file, doc=fresh)
            self.root = engine.find_root(file, folder)
            if self.root and self.shown_root != self.root:
                self.right.set_visible_child_name("empty")
                self.shown_root = None
                if os.path.isfile(self.root[:-4] + ".pdf"):
                    self.show_pdf(self.root[:-4] + ".pdf", self.root)

    def entries(self, folder):
        found = []
        try:
            with os.scandir(folder) as entries:
                for e in entries:
                    if e.name.startswith(".") or e.name.endswith(engine.JUNK):
                        continue
                    found.append((not e.is_dir(), e.name.lower(), e.name, e.path))
        except OSError:
            pass
        found.sort()
        return [(name, path, not is_file) for is_file, _l, name, path in found[:MANY]]

    def fill_tree(self):
        """Rebuild the list only if something in the folders that are open in it has changed."""
        if not self.folder:
            return
        folders = [self.folder, *sorted(self.opened)]
        listing = {f: self.entries(f) for f in folders}
        if listing == self.listing:
            return
        self.listing, self.filling = listing, True
        self.store.clear()

        def add(parent, folder):
            for name, path, is_folder in listing[folder]:
                icon = "folder-symbolic" if is_folder else "text-x-generic-symbolic" if path.endswith(TEXT) \
                    else "image-x-generic-symbolic"
                row = self.store.append(parent, [GLib.filename_display_name(name), path, is_folder, icon])
                if is_folder:
                    if path in listing:
                        add(row, path)
                        if self.store.iter_has_child(row):
                            self.tree.expand_row(self.store.get_path(row), False)
                    else:
                        self.store.append(row, ["…", "", False, ""])
        add(None, self.folder)
        self.filling = False

    def on_expanded(self, _tree, row, _where):
        if not self.filling:
            self.opened.add(self.store[row][1])
            GLib.idle_add(self.fill_tree)

    def on_collapsed(self, _tree, row, _where):
        if not self.filling:
            path = self.store[row][1]
            self.opened = {p for p in self.opened if p != path and not p.startswith(path + os.sep)}

    def on_row(self, _tree, where, _column):
        _name, path, is_folder, _icon = self.store[where]
        if not path:
            return
        if is_folder:
            if self.tree.row_expanded(where):
                self.tree.collapse_row(where)
            else:
                self.tree.expand_row(where, False)
        elif path.lower().endswith(TEXT):
            self.go(path)
        elif not path.lower().endswith(VIEW) or not os.path.isfile(path):
            self.say(f"{os.path.basename(path)}: this kind of file is not opened from here", "warning")
        else:
            try:
                Gio.AppInfo.launch_default_for_uri(Gio.File.new_for_path(path).get_uri(), None)
            except GLib.Error as e:
                self.say(e.message, "error")

    def ask_new(self):
        if not self.folder:
            self.say("Open a folder first (Ctrl+O)", "warning")
            return
        d = Gtk.FileChooserNative.new("New file", self, Gtk.FileChooserAction.SAVE, "Create", "Cancel")
        d.set_current_folder(os.path.dirname(self.doc.path) if self.doc else self.folder)
        d.set_current_name("section.tex")
        path = d.get_filename() if d.run() == Gtk.ResponseType.ACCEPT else None
        d.destroy()
        if not path:
            return
        if not os.path.splitext(path)[1]:
            path += ".tex"
        try:
            open(path, "x").close()     # "x": never empties a file that exists
        except FileExistsError:
            self.say("This file exists already; opened it", "warning")
        except OSError as e:
            self.say(str(e), "error")
            return
        self.fill_tree()
        self.go(path)

    def show_doc(self, doc):
        self.hide_find()
        self.doc = doc
        self.code_stack.set_visible_child_name("code" if doc else "nothing")
        self.code.set_sensitive(doc is not None)
        self.code.set_editable(doc is not None and not doc.locked)
        self.code.set_buffer(doc.buffer if doc else GtkSource.Buffer())
        self.refresh_title()

    def jump(self, path, line):
        """Go where an error or the PDF points. Files outside of the paper's folders are only shown, not edited."""
        real = os.path.realpath(path)
        homes = [self.folder, os.path.dirname(self.root) if self.root else None]
        inside = any(h and real.startswith(os.path.realpath(h) + os.sep) for h in homes)
        if self.go(path, line, locked=not inside) and self.doc.locked:
            self.say(f"{path}: outside of this paper, only to look at", "warning")

    def go(self, path, line=None, doc=None, locked=False):
        """Show a file, and a line of it."""
        path = os.path.normpath(path)
        known = self.docs.get(path)
        if known:
            doc = known
            self.renew(doc)
        else:
            try:
                doc = doc or Doc(path)
            except (OSError, ValueError) as e:
                self.say(f"{os.path.basename(path)}: {e}", "error")
                return False
            doc.locked = locked
            doc.buffer.connect("modified-changed", self.refresh_title)
            self.docs[path] = doc
        if doc is not self.doc:
            self.show_doc(doc)
        if line:
            doc.buffer.place_cursor(doc.buffer.get_iter_at_line(min(line, doc.buffer.get_line_count()) - 1))
        # scrolling works only after the text has been laid out
        GLib.idle_add(lambda: self.doc is doc and self.code.scroll_to_mark(doc.buffer.get_insert(), 0, True, 0, .3)
                      and False)
        self.code.grab_focus()
        return True

    def save(self, doc):
        expected = doc.stamp
        now = engine.signature(doc.path)
        if now != expected:
            real = os.path.realpath(doc.path)
            moved = f"\nThe name now leads to: {real}" if doc.stamp and real != doc.stamp[0] else ""
            answer = self.ask(f"“{os.path.basename(doc.path)}” was changed or removed by another program",
                              "Which text do you want to keep?" + moved, "Cancel", "The one on the disk", "The one in this window")
            if answer == 1:
                try:
                    doc.reload()
                    return True
                except (OSError, ValueError) as e:
                    self.say(str(e), "error")
                    return False
            if answer != 2:
                return False
            doc.saved_copy = False      # keep a copy of the other program's text too
            expected = now              # if it changes once more while the question is open, ask again
        try:
            doc.write(expected)
        except OSError as e:
            self.say(f"NOT SAVED: {e}", "error")
            return False
        return True

    def save_all(self):
        changed = [d for d in self.docs.values() if d.buffer.get_modified() and not d.locked]
        for doc in changed:
            if not self.save(doc):
                return False
        for doc in self.docs.values():
            self.renew(doc)
        if changed:
            self.say("Saved")
        return True

    def settle(self):
        """Before files are closed: ask what to do with unsaved text. False = stay."""
        changed = [os.path.basename(d.path) for d in self.docs.values() if d.buffer.get_modified() and not d.locked]
        if not changed:
            return True
        answer = self.ask("Save your changes?", ", ".join(changed), "Cancel", "Do not save", "Save")
        return answer == 1 or (answer == 2 and self.save_all())

    def renew(self, doc):
        """Take over what another program changed in this file, if nothing here is unsaved."""
        if doc.buffer.get_modified():
            return
        now = engine.signature(doc.path)
        if now is None:
            doc.buffer.set_modified(True)       # the only copy left is the one in this window
            self.say(f"{os.path.basename(doc.path)} was removed from the disk; the text is still here", "warning")
        elif now != doc.stamp:
            try:
                doc.reload()
            except (OSError, ValueError) as e:
                self.say(f"{os.path.basename(doc.path)}: {e}", "error")

    def on_focus(self, *_):
        for doc in self.docs.values():
            self.renew(doc)
        self.fill_tree()
        return False

    def on_close(self, *_):
        if not self.settle():
            return True
        self.again, self.closing = None, True
        self.compiler.stop()
        self.settings.update(files_width=self.outer.get_position(), code_width=self.inner.get_position(),
                             dark=bool(self.settings.get("dark")))
        self.keep_settings()
        self.shown.cleanup()
        return False

    def keep_settings(self):
        for old in ("folder", "file"):      # the first version reopened the last paper
            self.settings.pop(old, None)
        self.settings["recent"] = self.recent
        try:
            SETTINGS.parent.mkdir(parents=True, exist_ok=True)
            engine.write_text(SETTINGS, json.dumps(self.settings, indent=1))
        except (OSError, UnicodeEncodeError):
            pass

    # ---- editing ----

    def toggle_comment(self):
        if not self.doc or self.doc.locked:
            return
        b = self.doc.buffer
        marked = b.get_selection_bounds()
        first, last = marked if marked else (b.get_iter_at_mark(b.get_insert()),) * 2
        a, z = first.get_line(), last.get_line()
        if marked and z > a and last.starts_line():
            z -= 1

        def content(n):
            start = b.get_iter_at_line(n)
            end = start.copy()
            if not end.ends_line():
                end.forward_to_line_end()
            return b.get_text(start, end, True)

        rows = [n for n in range(a, z + 1) if content(n).strip()]
        remove = bool(rows) and all(content(n).lstrip().startswith("%") for n in rows)
        b.begin_user_action()
        for n in rows:
            if remove:
                text = content(n)
                at = text.index("%")
                size = 2 if text[at + 1:at + 2] == " " else 1
                b.delete(b.get_iter_at_line_offset(n, at), b.get_iter_at_line_offset(n, at + size))
            else:
                b.insert(b.get_iter_at_line(n), "% ")
        b.end_user_action()

    def show_find(self):
        if self.doc:
            self.find_context = GtkSource.SearchContext.new(self.doc.buffer, self.find_settings)
            self.find_bar.set_reveal_child(True)
            self.find_entry.grab_focus()

    def hide_find(self):
        if self.find_context:
            self.find_context.set_highlight(False)
            self.find_context = None
            self.code.grab_focus()
        self.find_bar.set_reveal_child(False)

    def find(self, forward, move_on):
        self.find_settings.set_search_text(self.find_entry.get_text() or None)
        if not self.find_context or not self.find_entry.get_text():
            return
        b = self.doc.buffer
        marked = b.get_selection_bounds()
        here = b.get_iter_at_mark(b.get_insert())
        start, end = marked if marked else (here, here)
        found = self.find_context.forward(end if move_on else start) if forward else self.find_context.backward(start)
        if found[0]:
            b.select_range(found[1], found[2])
            self.code.scroll_to_mark(b.get_insert(), .1, False, 0, 0)

    # ---- compiling ----

    def progress(self, words):
        if not self.closing:
            self.say(words)

    def compile(self, root=None):
        lost = engine.lost_root(self.doc.path) if self.doc and not root else None
        if lost:
            self.say(f"The main file named in the first lines, “{lost}”, does not exist", "error")
            return
        root = root or engine.find_root(self.doc.path if self.doc and not self.doc.locked else None, self.folder, self.root)
        if not root:
            self.say("Which file is the main one? Open the .tex file with \\documentclass and press Ctrl+S there", "warning")
            return
        if self.busy:
            self.again = root
            return
        self.busy, self.root = True, root
        self.compile_button.set_label("Stop")
        self.compiler.reset()

        def work():
            try:
                result = self.compiler.compile(root, lambda w: GLib.idle_add(self.progress, f"{os.path.basename(root)}: {w} …"))
            except Exception as e:      # the window must never stay in "busy"
                result = engine.Result(False, None, [engine.Note("error", f"Compile failed: {e}", None, None)], 0, False)
            GLib.idle_add(self.compiled, root, result)
        threading.Thread(target=work, daemon=True).start()

    def stop(self):
        self.again = None
        if self.busy:
            self.compiler.stop()

    def compiled(self, root, result):
        self.busy = False
        if self.closing:
            return
        self.compile_button.set_label("Compile")
        if self.again:     # asked for after a Stop, or while this one ran
            root, self.again = self.again, None
            self.compile(root)
            return
        if result.stopped:
            self.say("Stopped", "warning")
            return
        for row in self.notes.get_children():
            self.notes.remove(row)
        for note in result.notes:
            row = Gtk.ListBoxRow()
            row.note = note
            where = f"{os.path.basename(note.path)}:{note.line}   " if note.path else ""
            label = Gtk.Label(label=where + note.text, xalign=0, margin_start=10, margin_end=10, margin_top=3,
                              margin_bottom=3, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR)
            label.get_style_context().add_class(note.level)
            row.add(label)
            row.show_all()
            self.notes.add(row)
        self.notes_scroll.set_visible(bool(result.notes))
        errors = sum(n.level == "error" for n in result.notes)
        warnings = len(result.notes) - errors
        words = f"{os.path.basename(root)}: {result.seconds:.1f} s, {errors} error(s), {warnings} warning(s)"
        self.say(words + ("" if result.pdf else "; no new PDF"), "error" if errors else "warning" if warnings else "good")
        if result.pdf:
            self.show_pdf(result.pdf, root)
        self.fill_tree()

    # ---- pages ----

    def new_view(self):
        """Replace the viewer, because it cannot remove the frame drawn by Ctrl+J."""
        if self.pages:
            self.pages.destroy()
        self.pages, self.framed = EvinceView.View(), False
        self.pages.connect("sync-source", self.on_sync)
        self.pages.connect("external-link", self.on_link)
        self.pages_scroll.add(self.pages)
        self.pages.show()

    def show_pdf(self, pdf, root):
        """Show a private copy of the PDF, unaffected by the next LaTeX run."""
        self.shown_number += 1
        folder = Path(self.shown.name) / str(self.shown_number)
        old = Path(self.shown.name) / str(self.shown_number - 1)
        try:
            folder.mkdir()
            copy = folder / os.path.basename(pdf)
            shutil.copyfile(pdf, copy)
            lines = pdf[:-4] + ".synctex.gz"
            if os.path.isfile(lines):
                shutil.copyfile(lines, str(copy)[:-4] + ".synctex.gz")
            document = EvinceDocument.Document.factory_get_document(copy.as_uri())
        except (OSError, GLib.Error) as e:
            self.say(f"Cannot show the PDF: {e}", "error")
            return
        bars = self.pages_scroll.get_vadjustment(), self.pages_scroll.get_hadjustment()
        keep = [bar.get_value() for bar in bars] if self.shown_root == root else None
        fresh = self.framed
        if fresh:
            self.new_view()
        if self.model:
            page = min(self.model.get_page(), document.get_n_pages() - 1) if keep else 0
            self.model.set_document(document)
            self.model.set_page(page)
            if fresh:
                self.pages.set_model(self.model)
        else:
            self.model = EvinceView.DocumentModel.new_with_document(document)
            self.model.set_sizing_mode(EvinceView.SizingMode.FIT_WIDTH)
            self.model.set_inverted_colors(bool(self.settings.get("dark")))
            self.pages.set_model(self.model)
        self.shown_root = root
        self.right.set_visible_child_name("pages")
        if keep:
            GLib.timeout_add(60, lambda: [bar.set_value(v) for bar, v in zip(bars, keep)] and False)
        shutil.rmtree(old, ignore_errors=True)

    def zoom(self, larger):
        if self.model:
            self.model.set_sizing_mode(EvinceView.SizingMode.FREE)
            self.pages.zoom_in() if larger else self.pages.zoom_out()

    def fit(self):
        if self.model:
            self.model.set_sizing_mode(EvinceView.SizingMode.FIT_WIDTH)

    def toggle_dark(self):
        self.settings["dark"] = not self.settings.get("dark")
        if self.model:
            self.model.set_inverted_colors(self.settings["dark"])

    def show_in_pdf(self):
        if not self.model or not self.doc or not self.shown_root:
            return
        if not self.model.get_document().has_synctex():
            self.say("Compile once with Ctrl+S first; this PDF does not know its source lines", "warning")
            return
        path, line = self.doc.path, self.doc.line()
        self.pages.highlight_forward_search(EvinceDocument.SourceLink.new(path, line, 0))
        self.framed = True
        GLib.timeout_add(80, self.centre, path, line, self.pages)

    def centre(self, path, line, view):
        """Bring the found line to the upper third of the view."""
        if view is not self.pages:
            return False
        copy = Gio.File.new_for_uri(self.model.get_document().get_uri()).get_path()
        try:
            found = subprocess.run([runner.find("synctex"), "view", "-i", f"{line}:0:{os.path.realpath(path)}", "-o", copy],
                                   capture_output=True, text=True, errors="replace", timeout=3, **runner.QUIET).stdout
        except (OSError, subprocess.TimeoutExpired):
            return False
        place = re.search(r"^Page:(\d+)$.*?^v:([\d.]+)$", found, re.M | re.S)
        if place:
            page, area, border = int(place[1]) - 1, Gdk.Rectangle(), Gtk.Border()
            view.get_page_extents(page, area, border)
            scale = (area.height - border.top - border.bottom) / self.model.get_document().get_page_size(page)[1]
            bar = self.pages_scroll.get_vadjustment()
            bar.set_value(area.y + border.top + float(place[2]) * scale - .35 * bar.get_page_size())
        return False

    def on_sync(self, _view, link):
        """Ctrl+click on a page: go to the line of the code."""
        if not self.shown_root:
            return
        path = Gio.File.new_for_uri(link.filename).get_path() if link.filename.startswith("file:///") else link.filename
        self.jump(os.path.join(os.path.dirname(self.shown_root), path), max(link.line, 1))

    def on_link(self, _view, action):
        """Only web and mail links are followed; a PDF must not start programs."""
        if action.get_action_type() != EvinceDocument.LinkActionType.EXTERNAL_URI:
            return
        uri = action.get_uri() or ""
        if uri.startswith(("https://", "http://", "mailto:")):
            try:
                Gio.AppInfo.launch_default_for_uri(uri, None)
            except GLib.Error as e:
                self.say(e.message, "error")


class App(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP, flags=Gio.ApplicationFlags.HANDLES_OPEN)
        self.window = None

    def do_startup(self):
        Gtk.Application.do_startup(self)
        EvinceDocument.init()
        if runner.WINDOWS:
            Gtk.Window.set_default_icon_from_file(str(Path(__file__).resolve().parent / "umbra.svg"))
        GtkSource.StyleSchemeManager.get_default().append_search_path(str(Path(__file__).resolve().parent))
        Gtk.Settings.get_default().set_property("gtk-application-prefer-dark-theme", True)
        style = Gtk.CssProvider()
        style.load_from_data(CSS.replace(b"monospace", b"Consolas, monospace") if runner.WINDOWS else CSS)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), style, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def show(self):
        if self.window is None:
            self.window = Window(self)
            self.window.connect("destroy", lambda _w: setattr(self, "window", None))
        self.window.present()

    def do_activate(self):
        self.show()

    def do_open(self, files, _count, _hint):
        self.show()
        if files and files[0].get_path():
            self.window.open_path(files[0].get_path())


if __name__ == "__main__":
    GLib.set_prgname(APP)       # so that the dock finds the program's own icon
    sys.exit(App().run(sys.argv))
