#!/usr/bin/env python3
"""
GTK4 Popup App Launcher inspired by the GNOME app grid.
Matches the dark slate/blue styling of wifi_popup.py and uses Gio.AppInfo
for fast, native desktop application discovery and launching.
"""

import sys
from typing import List

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gio", "2.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango  # noqa: E402


class AppMenuPopup(Gtk.Application):
    """Centered GTK4 app grid popup with instant search filtering."""

    CSS = """
      window {
        background-color: #161b22;
        color: #e6edf3;
      }
      .launcher-header {
        background-color: transparent;
        border-bottom: none;
        box-shadow: none;
      }
      .search-box {
        background-color: #1f2630;
        border: 1px solid #303a48;
        border-radius: 12px;
        padding: 4px 10px;
        color: #e6edf3;
        font-size: 14px;
        min-height: 36px;
      }
      .search-box:focus-within {
        border-color: #5d8bbb;
        background-color: #222d3b;
      }
      .app-grid {
        background-color: transparent;
        padding: 8px;
      }
      .app-grid flowboxchild {
        background-color: transparent;
        border-radius: 14px;
        padding: 10px 6px;
        outline: none;
      }
      .app-grid flowboxchild:hover {
        background-color: #1f2630;
      }
      .app-grid flowboxchild:selected,
      .app-grid flowboxchild:focus {
        background-color: #222d3b;
        border: 1px solid #5d8bbb;
      }
      .app-name {
        font-size: 12px;
        font-weight: 600;
        color: #e6edf3;
        margin-top: 6px;
      }
      .empty-state {
        color: #8b949e;
        font-size: 14px;
      }
    """

    def __init__(self) -> None:
        super().__init__(application_id="org.mangowc.appmenu")
        self._css_provider: Gtk.CssProvider | None = None
        self._apps: List[Gio.AppInfo] = []
        self._query: str = ""
        self.connect("activate", self.on_activate)

    def on_activate(self, _app: Gtk.Application) -> None:
        self.apply_css()

        self.window = Gtk.ApplicationWindow(application=self)
        self.window.set_title("Applications")
        self.window.set_default_size(760, 540)
        self.window.set_resizable(False)

        # Keyboard controls: Escape closes, Enter launches first match
        key_ctrl = Gtk.EventControllerKey.new()
        key_ctrl.connect("key-pressed", self.on_key_pressed)
        self.window.add_controller(key_ctrl)

        main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        main_box.set_margin_top(18)
        main_box.set_margin_bottom(18)
        main_box.set_margin_start(22)
        main_box.set_margin_end(22)
        self.window.set_child(main_box)

        # Centered GNOME-style search bar
        search_container = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        search_container.set_halign(Gtk.Align.CENTER)
        search_container.set_size_request(380, -1)

        self.search_entry = Gtk.SearchEntry()
        self.search_entry.set_hexpand(True)
        self.search_entry.add_css_class("search-box")
        self.search_entry.set_property("placeholder-text", "Type to search apps...")
        self.search_entry.connect("search-changed", self.on_search_changed)
        self.search_entry.connect("activate", self.on_search_activate)
        search_container.append(self.search_entry)
        main_box.append(search_container)

        # Scrollable grid + empty-state stack
        self.stack = Gtk.Stack()
        self.stack.set_vexpand(True)
        main_box.append(self.stack)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.stack.add_named(scrolled, "grid")

        self.flowbox = Gtk.FlowBox()
        self.flowbox.add_css_class("app-grid")
        self.flowbox.set_valign(Gtk.Align.START)
        self.flowbox.set_halign(Gtk.Align.FILL)
        self.flowbox.set_homogeneous(True)
        self.flowbox.set_min_children_per_line(5)
        self.flowbox.set_max_children_per_line(5)
        self.flowbox.set_column_spacing(10)
        self.flowbox.set_row_spacing(14)
        self.flowbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.flowbox.set_activate_on_single_click(True)
        self.flowbox.connect("child-activated", self.on_child_activated)
        self.flowbox.set_filter_func(self.filter_app)
        scrolled.set_child(self.flowbox)

        empty_label = Gtk.Label(label="No matching applications")
        empty_label.add_css_class("empty-state")
        self.stack.add_named(empty_label, "empty")

        self.load_apps()
        self.update_empty_state()

        self.window.present()
        GLib.idle_add(self.focus_search)

    def focus_search(self) -> bool:
        self.search_entry.grab_focus()
        return False

    def load_apps(self) -> None:
        apps = [
            app
            for app in Gio.AppInfo.get_all()
            if app.should_show() and app.get_name()
        ]
        apps.sort(key=lambda a: a.get_name().lower())
        self._apps = apps

        for app in self._apps:
            self.flowbox.append(self.build_app_tile(app))

    def build_app_tile(self, app: Gio.AppInfo) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.set_halign(Gtk.Align.CENTER)
        box.set_valign(Gtk.Align.CENTER)
        box.set_size_request(120, 102)
        box.app_info = app  # type: ignore[attr-defined]

        # Tooltip with app description if available
        desc = app.get_description()
        if desc:
            box.set_tooltip_text(desc)

        icon = app.get_icon()
        if icon is not None:
            image = Gtk.Image.new_from_gicon(icon)
        else:
            image = Gtk.Image.new_from_icon_name("application-x-executable")
        image.set_pixel_size(52)
        image.set_halign(Gtk.Align.CENTER)
        box.append(image)

        label = Gtk.Label(label=app.get_name())
        label.add_css_class("app-name")
        label.set_halign(Gtk.Align.CENTER)
        label.set_justify(Gtk.Justification.CENTER)
        label.set_max_width_chars(14)
        label.set_lines(2)
        label.set_wrap(True)
        label.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        label.set_ellipsize(Pango.EllipsizeMode.END)
        box.append(label)

        return box

    def app_search_blob(self, app: Gio.AppInfo) -> str:
        parts = [
            app.get_name() or "",
            app.get_display_name() or "",
            app.get_description() or "",
            app.get_executable() or "",
        ]
        if isinstance(app, Gio.DesktopAppInfo):
            keywords = app.get_keywords() or []
            parts.extend(keywords)
            categories = app.get_categories() or ""
            parts.append(categories.replace(";", " "))
        return " ".join(parts).lower()

    def filter_app(self, child: Gtk.FlowBoxChild) -> bool:
        if not self._query:
            return True
        tile = child.get_child()
        app: Gio.AppInfo = tile.app_info  # type: ignore[attr-defined]
        blob = self.app_search_blob(app)
        return all(term in blob for term in self._query.split())

    def update_empty_state(self) -> None:
        has_visible = False
        child = self.flowbox.get_first_child()
        while child is not None:
            if isinstance(child, Gtk.FlowBoxChild) and self.filter_app(child):
                has_visible = True
                break
            child = child.get_next_sibling()
        self.stack.set_visible_child_name("grid" if has_visible else "empty")

    def on_search_changed(self, entry: Gtk.SearchEntry) -> None:
        self._query = entry.get_text().strip().lower()
        self.flowbox.invalidate_filter()
        self.update_empty_state()

        # Pre-select the first visible result for quick Enter launch
        if self._query:
            child = self.flowbox.get_first_child()
            while child is not None:
                if isinstance(child, Gtk.FlowBoxChild) and self.filter_app(child):
                    self.flowbox.select_child(child)
                    return
                child = child.get_next_sibling()
        self.flowbox.unselect_all()

    def on_search_activate(self, _entry: Gtk.SearchEntry) -> None:
        child = self.flowbox.get_first_child()
        while child is not None:
            if isinstance(child, Gtk.FlowBoxChild) and self.filter_app(child):
                self.launch_app(child.get_child().app_info)  # type: ignore[attr-defined]
                return
            child = child.get_next_sibling()

    def on_child_activated(self, _flowbox: Gtk.FlowBox, child: Gtk.FlowBoxChild) -> None:
        tile = child.get_child()
        self.launch_app(tile.app_info)  # type: ignore[attr-defined]

    def launch_app(self, app: Gio.AppInfo) -> None:
        try:
            display = Gdk.Display.get_default()
            ctx = display.get_app_launch_context() if display else None
            app.launch([], ctx)
        except Exception as exc:
            print(f"Failed to launch {app.get_name()}: {exc}", file=sys.stderr)
        finally:
            self.window.close()

    def on_key_pressed(
        self,
        _ctrl: Gtk.EventControllerKey,
        keyval: int,
        _keycode: int,
        _state: Gdk.ModifierType,
    ) -> bool:
        if keyval == Gdk.KEY_Escape:
            self.window.close()
            return True
        return False

    def apply_css(self) -> None:
        if self._css_provider is None:
            self._css_provider = Gtk.CssProvider()
            self._css_provider.load_from_data(self.CSS.encode("utf-8"))
            display = Gdk.Display.get_default()
            if display is not None:
                Gtk.StyleContext.add_provider_for_display(
                    display,
                    self._css_provider,
                    Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
                )


def main() -> int:
    app = AppMenuPopup()
    return app.run(sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
