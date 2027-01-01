#!/usr/bin/env python3
"""
GTK4 Network Manager popup replacing the Ruby/GTK4 WifiPopupApp.
Uses NetworkManager (nmcli) via subprocess and PyGObject (gi.repository.Gtk 4.0).
Optimized for fewer subprocess spawns, profile caching, bounded timeouts,
clean child-process reaping, and skip-if-unchanged UI renders.
"""

import json
import re
import subprocess
import sys
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402


# ─── Backend Helper for NetworkManager (nmcli) ───────────────────────────────
class WifiBackend:
    """Wrapper around nmcli commands for Wi-Fi, Ethernet, and VPN management."""

    PROFILE_TTL = 45.0
    _profile_cache: Optional[Tuple[float, Dict[str, str]]] = None
    _profile_lock = threading.Lock()

    @staticmethod
    def run(*args: str, timeout: float = 8.0) -> Tuple[str, str, bool]:
        try:
            proc = subprocess.run(
                args,
                capture_output=True,
                text=True,
                check=False,
                timeout=timeout,
            )
            return proc.stdout, proc.stderr, proc.returncode == 0
        except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
            return "", str(exc), False

    @classmethod
    def invalidate_profile_cache(cls) -> None:
        with cls._profile_lock:
            cls._profile_cache = None

    @classmethod
    def wifi_enabled(cls) -> bool:
        out, _, _ = cls.run("nmcli", "radio", "wifi", timeout=4.0)
        return out.strip() == "enabled"

    @classmethod
    def set_wifi(cls, state: bool) -> Tuple[str, str, bool]:
        res = cls.run("nmcli", "radio", "wifi", "on" if state else "off", timeout=6.0)
        cls.invalidate_profile_cache()
        return res

    @classmethod
    def rescan(cls) -> Tuple[str, str, bool]:
        return cls.run("nmcli", "device", "wifi", "rescan", timeout=12.0)

    @classmethod
    def get_device_snapshots(cls) -> Tuple[List[Dict[str, Any]], Dict[str, str]]:
        """
        Fetches device list and IPv4 addresses once per refresh cycle.
        Returns (devices_list, device_ip_map).
        """
        out, _, _ = cls.run(
            "nmcli", "-t", "-f", "DEVICE,TYPE,STATE,IP4.ADDRESS", "device", "show",
            timeout=6.0,
        )
        devices: List[Dict[str, Any]] = []
        ip_map: Dict[str, str] = {}
        current: Dict[str, Any] = {}

        def flush() -> None:
            dev = current.get("DEVICE")
            if not dev:
                return
            devices.append(dict(current))
            ip_val = current.get("IP4.ADDRESS", "")
            if ip_val and dev != "--":
                ip_map[dev] = ip_val.split("/", 1)[0]

        for line in out.splitlines():
            parts = re.split(r"(?<!\\):", line.strip())
            if len(parts) < 2:
                continue
            key = parts[0].replace(r"\:", ":")
            val = ":".join(parts[1:]).replace(r"\:", ":")
            if key == "GENERAL.DEVICE":
                flush()
                current = {"DEVICE": val}
            elif key == "GENERAL.TYPE":
                current["TYPE"] = val
            elif key == "GENERAL.STATE":
                current["STATE"] = "connected" if "connected" in val else val
            elif key.startswith("IP4.ADDRESS") and val and "IP4.ADDRESS" not in current:
                current["IP4.ADDRESS"] = val

        flush()

        # Fallback if GENERAL.DEVICE wasn't emitted in this nmcli version
        if not devices:
            dev_out, _, _ = cls.run("nmcli", "-t", "-f", "DEVICE,TYPE,STATE", "device", timeout=4.0)
            for line in dev_out.splitlines():
                parts = line.strip().split(":")
                if len(parts) >= 3:
                    devices.append({"DEVICE": parts[0], "TYPE": parts[1], "STATE": parts[2]})

        return devices, ip_map

    @classmethod
    def get_active_connections(cls) -> List[Tuple[str, str, str]]:
        out, _, _ = cls.run(
            "nmcli", "-t", "-f", "NAME,TYPE,DEVICE", "connection", "show", "--active",
            timeout=5.0,
        )
        rows: List[Tuple[str, str, str]] = []
        for line in out.splitlines():
            parts = re.split(r"(?<!\\):", line.strip())
            if len(parts) < 3:
                continue
            rows.append((parts[0].replace(r"\:", ":"), parts[1], parts[2]))
        return rows

    @classmethod
    def ethernet_connections(
        cls,
        active_conns: Optional[List[Tuple[str, str, str]]] = None,
        ip_map: Optional[Dict[str, str]] = None,
    ) -> List[Dict[str, Any]]:
        rows = active_conns if active_conns is not None else cls.get_active_connections()
        ips = ip_map if ip_map is not None else {}
        results: List[Dict[str, Any]] = []
        for name, ctype, dev in rows:
            if ctype != "802-3-ethernet":
                continue
            ip = ips.get(dev) or cls.device_ip(dev)
            results.append({"name": name, "device": dev, "ip": ip})
        return results

    @classmethod
    def vpn_connections(
        cls,
        active_conns: Optional[List[Tuple[str, str, str]]] = None,
        devices: Optional[List[Dict[str, Any]]] = None,
        ip_map: Optional[Dict[str, str]] = None,
    ) -> List[Dict[str, Any]]:
        rows = active_conns if active_conns is not None else cls.get_active_connections()
        devs = devices if devices is not None else []
        ips = ip_map if ip_map is not None else {}

        active_map: Dict[str, str] = {}
        for name, ctype, dev in rows:
            if ctype in ("vpn", "wireguard", "tun"):
                active_map[name] = dev

        results: List[Dict[str, Any]] = []
        all_out, _, _ = cls.run("nmcli", "-t", "-f", "NAME,TYPE", "connection", "show", timeout=5.0)
        for line in all_out.splitlines():
            parts = re.split(r"(?<!\\):", line.strip())
            if len(parts) < 2 or parts[1] not in ("vpn", "wireguard"):
                continue
            name = parts[0].replace(r"\:", ":")
            dev = active_map.get(name)
            ip = None
            if dev and dev != "--":
                ip = ips.get(dev) or cls.device_ip(dev)
            results.append(
                {
                    "name": name,
                    "type": "WireGuard" if parts[1] == "wireguard" else "VPN",
                    "active": dev is not None,
                    "controllable": True,
                    "ip": ip,
                }
            )

        tunnel_re = re.compile(r"^(tun|tap|wg|tailscale|proton|mullvad)\d*$")
        active_devs = set(active_map.values())
        for item in devs:
            dev = item.get("DEVICE", "")
            dev_type = item.get("TYPE", "")
            state = item.get("STATE", "")
            if state != "connected" or not dev or dev in active_devs:
                continue
            if dev_type not in ("wireguard", "tun") and not tunnel_re.match(dev):
                continue
            results.append(
                {
                    "name": dev,
                    "type": "VPN Tunnel",
                    "active": True,
                    "controllable": False,
                    "ip": ips.get(dev) or cls.device_ip(dev),
                }
            )

        return results

    @classmethod
    def toggle_vpn(cls, name: str, state: bool) -> Tuple[str, str, bool]:
        return cls.run("nmcli", "connection", "up" if state else "down", name, timeout=15.0)

    @classmethod
    def device_ip(cls, dev: Optional[str]) -> str:
        if not dev or dev == "--":
            return "N/A"
        ip_out, _, _ = cls.run("nmcli", "-t", "-f", "IP4.ADDRESS", "device", "show", dev, timeout=4.0)
        lines = ip_out.splitlines()
        if not lines:
            return "N/A"
        parts = lines[0].strip().split(":", 1)
        if len(parts) < 2 or not parts[1]:
            return "N/A"
        return parts[1].split("/", 1)[0]

    @classmethod
    def wifi_profiles_map(cls, force: bool = False) -> Dict[str, str]:
        now = time.monotonic()
        with cls._profile_lock:
            if (
                not force
                and cls._profile_cache is not None
                and (now - cls._profile_cache[0]) < cls.PROFILE_TTL
            ):
                return dict(cls._profile_cache[1])

        out, _, _ = cls.run("nmcli", "-t", "-f", "NAME,TYPE", "connection", "show", timeout=5.0)
        profile_map: Dict[str, str] = {}
        profile_names: List[str] = []

        for line in out.splitlines():
            parts = re.split(r"(?<!\\):", line.strip())
            if len(parts) < 2 or parts[1] != "802-11-wireless":
                continue
            clean_name = parts[0].replace(r"\:", ":")
            profile_map[clean_name] = clean_name
            profile_names.append(clean_name)

        if profile_names:
            batch_out, _, _ = cls.run(
                "nmcli",
                "-t",
                "-f",
                "connection.id,802-11-wireless.ssid",
                "connection",
                "show",
                *profile_names,
                timeout=6.0,
            )
            current_id: Optional[str] = None
            for line in batch_out.splitlines():
                kv = line.strip().split(":", 1)
                if len(kv) < 2:
                    continue
                key, val = kv[0], kv[1]
                if key == "connection.id":
                    current_id = val
                elif key == "802-11-wireless.ssid" and current_id and val:
                    profile_map[val] = current_id

        with cls._profile_lock:
            cls._profile_cache = (time.monotonic(), dict(profile_map))
        return profile_map

    @classmethod
    def active_ssids(cls, active_conns: Optional[List[Tuple[str, str, str]]] = None) -> List[str]:
        rows = active_conns if active_conns is not None else cls.get_active_connections()
        active_profiles = [name for name, ctype, _dev in rows if ctype == "802-11-wireless"]
        if not active_profiles:
            return []

        batch_out, _, _ = cls.run(
            "nmcli",
            "-t",
            "-f",
            "802-11-wireless.ssid",
            "connection",
            "show",
            *active_profiles,
            timeout=5.0,
        )
        ssids = [
            line.strip().split(":", 1)[1]
            for line in batch_out.splitlines()
            if ":" in line and line.strip().split(":", 1)[1]
        ]
        return ssids if ssids else active_profiles

    @classmethod
    def scan_networks(
        cls,
        force_rescan: bool = False,
        active_conns: Optional[List[Tuple[str, str, str]]] = None,
        force_profile_refresh: bool = False,
    ) -> List[Dict[str, Any]]:
        profiles = cls.wifi_profiles_map(force=force_profile_refresh)
        active_list = set(cls.active_ssids(active_conns))
        rescan_flag = "yes" if force_rescan else "no"
        out, _, _ = cls.run(
            "nmcli",
            "-t",
            "-f",
            "ACTIVE,SSID,SIGNAL,FREQ,SECURITY",
            "device",
            "wifi",
            "list",
            "--rescan",
            rescan_flag,
            timeout=12.0 if force_rescan else 6.0,
        )

        nets: Dict[str, Dict[str, Any]] = {}
        for line in out.splitlines():
            parts = re.split(r"(?<!\\):", line.strip())
            if len(parts) < 5:
                continue

            ssid = parts[1].replace(r"\:", ":")
            if not ssid:
                continue

            active = (parts[0] == "yes") or (ssid in active_list)
            try:
                sig = int(parts[2])
            except ValueError:
                sig = 0
            freq = parts[3]
            sec = parts[4]
            profile_name = profiles.get(ssid)
            band = "5 GHz" if "5" in freq else "2.4 GHz"
            security = "Open" if (not sec or sec == "--") else sec

            existing = nets.get(ssid)
            if not existing:
                nets[ssid] = {
                    "ssid": ssid,
                    "profile": profile_name,
                    "active": active,
                    "signal": sig,
                    "band": band,
                    "security": security,
                    "saved": (profile_name is not None) or active,
                }
            else:
                existing["active"] = existing["active"] or active
                existing["saved"] = existing["saved"] or (profile_name is not None) or active
                existing["profile"] = existing["profile"] or profile_name
                if sig > existing["signal"]:
                    existing["signal"] = sig
                    existing["band"] = band

        return sorted(
            nets.values(),
            key=lambda n: (0 if n["active"] else 1, 0 if n["saved"] else 1, -n["signal"]),
        )

    @classmethod
    def connect(cls, net: Dict[str, Any], password: Optional[str] = None) -> Tuple[str, str, bool]:
        if net["saved"] and password is None:
            res = cls.run("nmcli", "connection", "up", net["profile"] or net["ssid"], timeout=15.0)
        elif password:
            out, err, ok = cls.run(
                "nmcli", "device", "wifi", "connect", net["ssid"], "password", password,
                timeout=20.0,
            )
            if not ok:
                cls.run("nmcli", "connection", "delete", net["ssid"], timeout=6.0)
            res = (out, err, ok)
        else:
            res = cls.run("nmcli", "device", "wifi", "connect", net["ssid"], timeout=20.0)
        cls.invalidate_profile_cache()
        return res

    @classmethod
    def connect_hidden(
        cls, ssid: str, password: Optional[str] = None
    ) -> Tuple[str, str, bool]:
        args = ["nmcli", "device", "wifi", "connect", ssid, "hidden", "yes"]
        if password:
            args.extend(["password", password])
        out, err, ok = cls.run(*args, timeout=20.0)
        if not ok:
            cls.run("nmcli", "connection", "delete", ssid, timeout=6.0)
        cls.invalidate_profile_cache()
        return out, err, ok

    @classmethod
    def disconnect(cls, net: Dict[str, Any]) -> Tuple[str, str, bool]:
        return cls.run("nmcli", "connection", "down", net["profile"] or net["ssid"], timeout=10.0)

    @classmethod
    def forget(cls, net: Dict[str, Any]) -> Tuple[str, str, bool]:
        res = cls.run("nmcli", "connection", "delete", net["profile"] or net["ssid"], timeout=8.0)
        cls.invalidate_profile_cache()
        return res


# ─── GTK4 Application UI ─────────────────────────────────────────────────────
class WifiPopupApp(Gtk.Application):
    """GTK4 Popup Application for managing Wi-Fi, Ethernet, and VPN connections."""

    CSS = """
      window {
        background-color: #161b22;
        color: #e6edf3;
      }
      .sys-card {
        background-color: #1c232d;
        border-radius: 8px;
        padding: 8px 12px;
      }
      .eth-card {
        border-left: 3px solid #7fcf78;
      }
      .vpn-active {
        border-left: 3px solid #bc85ff;
        background-color: #231f30;
      }
      .sys-title {
        font-size: 13px;
        font-weight: bold;
      }
      .status-banner {
        font-size: 13px;
        font-weight: bold;
        color: #5d8bbb;
        padding: 4px 6px 2px 6px;
      }
      .hidden-panel {
        background-color: #1f2630;
        border: 1px solid #5d8bbb;
        border-radius: 8px;
        padding: 10px 12px;
      }
      .network-list {
        background-color: transparent;
      }
      .network-row {
        background-color: #1f2630;
        border-radius: 8px;
        padding: 10px 12px;
        margin-bottom: 8px;
      }
      .active-row {
        border: 1px solid #5d8bbb;
        background-color: #222d3b;
      }
      .ssid-title {
        font-size: 14px;
        font-weight: bold;
      }
      .ssid-meta {
        font-size: 11px;
        color: #8b949e;
      }
      .pw-box {
        margin-top: 6px;
      }
    """

    def __init__(self) -> None:
        super().__init__(application_id="org.mangowc.wifipopup")
        self._monitor_proc: Optional[subprocess.Popen] = None
        self._monitor_stop = threading.Event()
        self._refresh_pending = False
        self._refresh_queued = False
        self._queue_force_rescan = False
        self._loading = False
        self._syncing_toggle = False
        self._last_sys_sig: Optional[str] = None
        self._last_net_sig: Optional[str] = None
        self._css_provider: Optional[Gtk.CssProvider] = None
        self.connect("activate", self.on_activate)
        self.connect("shutdown", self.on_shutdown)

    def on_activate(self, _app: Gtk.Application) -> None:
        self.apply_css()

        self.window = Gtk.ApplicationWindow(application=self)
        self.window.set_title("Network Manager")
        self.window.set_default_size(410, 560)
        self.window.set_resizable(False)

        key_ctrl = Gtk.EventControllerKey.new()
        key_ctrl.connect("key-pressed", self.on_key_pressed)
        self.window.add_controller(key_ctrl)

        self.window.connect("notify::is-active", self.on_window_active_changed)

        header = Gtk.HeaderBar()
        self.window.set_titlebar(header)

        self.toggle = Gtk.Switch()
        self.toggle.set_valign(Gtk.Align.CENTER)
        self.toggle.set_tooltip_text("Toggle Wi-Fi Radio")
        self.toggle.connect("state-set", self.on_wifi_toggle)
        header.pack_start(self.toggle)

        rescan_btn = Gtk.Button.new_from_icon_name("view-refresh-symbolic")
        rescan_btn.set_tooltip_text("Rescan Networks")
        rescan_btn.connect("clicked", self.on_rescan_clicked)
        header.pack_end(rescan_btn)

        hidden_btn = Gtk.Button.new_from_icon_name("list-add-symbolic")
        hidden_btn.set_tooltip_text("Join Hidden Network")
        hidden_btn.connect("clicked", self.on_hidden_btn_clicked)
        header.pack_end(hidden_btn)

        main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        main_box.set_margin_top(10)
        main_box.set_margin_bottom(12)
        main_box.set_margin_start(12)
        main_box.set_margin_end(12)
        self.window.set_child(main_box)

        self.system_net_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.system_net_box.set_visible(False)
        main_box.append(self.system_net_box)

        self.status_label = Gtk.Label(label="Loading networks...")
        self.status_label.add_css_class("status-banner")
        self.status_label.set_halign(Gtk.Align.START)
        main_box.append(self.status_label)

        main_box.append(self.build_hidden_network_panel())

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        main_box.append(scrolled)

        self.list_box = Gtk.ListBox()
        self.list_box.set_selection_mode(Gtk.SelectionMode.NONE)
        self.list_box.add_css_class("network-list")
        scrolled.set_child(self.list_box)

        self.window.present()
        self.refresh_async(force_rescan=False)
        self.start_nm_monitor()

    def on_window_active_changed(self, win: Gtk.ApplicationWindow, _pspec: Any) -> None:
        if win.is_active():
            self.start_nm_monitor()
            self.refresh_async(force_rescan=False)
        else:
            self.stop_nm_monitor()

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

    def on_wifi_toggle(self, _sw: Gtk.Switch, state: bool) -> bool:
        if self._syncing_toggle:
            return False
        if not state:
            self.hidden_box.set_visible(False)

        def worker() -> None:
            WifiBackend.set_wifi(state)
            GLib.idle_add(lambda: (self.refresh_async(force_rescan=False), False)[1])

        threading.Thread(target=worker, daemon=True).start()
        return False

    def on_rescan_clicked(self, _btn: Gtk.Button) -> None:
        self.status_label.set_text("Scanning for networks...")
        self.refresh_async(force_rescan=True, force_profile_refresh=True)

    def on_hidden_btn_clicked(self, _btn: Gtk.Button) -> None:
        if not self.toggle.get_active():
            return
        new_vis = not self.hidden_box.get_visible()
        self.hidden_box.set_visible(new_vis)
        if new_vis:
            self.hidden_ssid_entry.grab_focus()

    def refresh_async(
        self,
        force_rescan: bool = False,
        force_profile_refresh: bool = False,
    ) -> None:
        if self._loading:
            self._refresh_queued = True
            self._queue_force_rescan = self._queue_force_rescan or force_rescan
            return
        self._loading = True

        def worker() -> None:
            enabled = WifiBackend.wifi_enabled()
            active_conns = WifiBackend.get_active_connections()
            devices, ip_map = WifiBackend.get_device_snapshots()
            eths = WifiBackend.ethernet_connections(active_conns, ip_map)
            vpns = WifiBackend.vpn_connections(active_conns, devices, ip_map)
            networks = (
                WifiBackend.scan_networks(
                    force_rescan=force_rescan,
                    active_conns=active_conns,
                    force_profile_refresh=force_profile_refresh,
                )
                if enabled
                else []
            )
            wifi_dev = next(
                (d.get("DEVICE") for d in devices if d.get("TYPE") == "wifi" and d.get("STATE") == "connected"),
                None,
            )
            wifi_ip = (
                ip_map.get(wifi_dev) or WifiBackend.device_ip(wifi_dev)
                if enabled and any(n["active"] for n in networks)
                else "N/A"
            )

            def update_ui() -> bool:
                self._loading = False
                self._syncing_toggle = True
                self.toggle.set_active(enabled)
                self._syncing_toggle = False
                self.render_system_indicators(eths, vpns)
                self.render_network_list(enabled, networks, wifi_ip)

                if self._refresh_queued:
                    queued_rescan = self._queue_force_rescan
                    self._refresh_queued = False
                    self._queue_force_rescan = False
                    self.refresh_async(force_rescan=queued_rescan)
                return False

            GLib.idle_add(update_ui)

        threading.Thread(target=worker, daemon=True).start()

    def start_nm_monitor(self) -> None:
        if self._monitor_proc and self._monitor_proc.poll() is None:
            return
        self._monitor_stop.clear()
        event_re = re.compile(r"connected|disconnected|using connection|wifi", re.IGNORECASE)

        def monitor_worker() -> None:
            try:
                proc = subprocess.Popen(
                    ["nmcli", "monitor"],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True,
                )
                self._monitor_proc = proc
                if proc.stdout is None:
                    return
                for line in proc.stdout:
                    if self._monitor_stop.is_set():
                        break
                    if event_re.search(line):
                        GLib.idle_add(self.schedule_debounced_refresh)
            except Exception:
                pass

        threading.Thread(target=monitor_worker, daemon=True).start()

    def stop_nm_monitor(self) -> None:
        self._monitor_stop.set()
        proc = self._monitor_proc
        self._monitor_proc = None
        if proc and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2.0)
            except Exception:
                pass

    def on_shutdown(self, _app: Gtk.Application) -> None:
        self.stop_nm_monitor()

    def schedule_debounced_refresh(self) -> bool:
        if self._refresh_pending:
            return False
        self._refresh_pending = True

        def fire() -> bool:
            self._refresh_pending = False
            self.refresh_async(force_rescan=False)
            return False

        GLib.timeout_add(350, fire)
        return False

    def render_system_indicators(self, eths: List[Dict[str, Any]], vpns: List[Dict[str, Any]]) -> None:
        sig = json.dumps({"eths": eths, "vpns": vpns}, sort_keys=True)
        if sig == self._last_sys_sig:
            return
        self._last_sys_sig = sig

        while (child := self.system_net_box.get_first_child()) is not None:
            self.system_net_box.remove(child)

        self.system_net_box.set_visible(bool(eths or vpns))

        for eth in eths:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            row.add_css_class("sys-card")
            row.add_css_class("eth-card")

            info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            info.set_hexpand(True)

            title = Gtk.Label(label=f"    Ethernet Connected ({eth['device']})")
            title.set_halign(Gtk.Align.START)
            title.add_css_class("sys-title")
            info.append(title)

            meta = Gtk.Label(label=f"{eth['name']}  •  IP: {eth['ip']}")
            meta.set_halign(Gtk.Align.START)
            meta.add_css_class("ssid-meta")
            info.append(meta)

            row.append(info)
            self.system_net_box.append(row)

        for vpn in vpns:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            row.add_css_class("sys-card")
            if vpn["active"]:
                row.add_css_class("vpn-active")

            info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            info.set_hexpand(True)

            icon = "  " if vpn["active"] else "  "
            title = Gtk.Label(label=f"{icon}  {vpn['name']}")
            title.set_halign(Gtk.Align.START)
            title.add_css_class("sys-title")
            info.append(title)

            sub_text = (
                f"{vpn['type']} Active • IP: {vpn['ip']}"
                if vpn["active"]
                else f"{vpn['type']} • Disconnected"
            )
            meta = Gtk.Label(label=sub_text)
            meta.set_halign(Gtk.Align.START)
            meta.add_css_class("ssid-meta")
            info.append(meta)
            row.append(info)

            if vpn["controllable"]:
                sw = Gtk.Switch()
                sw.set_active(vpn["active"])
                sw.set_valign(Gtk.Align.CENTER)
                vpn_name = vpn["name"]

                def on_vpn_state_set(_widget: Gtk.Switch, target_state: bool, name: str = vpn_name) -> bool:
                    action = "Connecting" if target_state else "Disconnecting"
                    self.status_label.set_text(f"{action} {name}...")

                    def vpn_worker() -> None:
                        _, err, ok = WifiBackend.toggle_vpn(name, target_state)

                        def done() -> bool:
                            if not ok:
                                first_err = err.splitlines()[0].strip() if err.strip() else "Failed"
                                self.status_label.set_text(f"VPN Error: {first_err}")
                            self._last_sys_sig = None
                            self.refresh_async(force_rescan=False)
                            return False

                        GLib.idle_add(done)

                    threading.Thread(target=vpn_worker, daemon=True).start()
                    return False

                sw.connect("state-set", on_vpn_state_set)
                row.append(sw)

            self.system_net_box.append(row)

    def build_hidden_network_panel(self) -> Gtk.Box:
        self.hidden_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.hidden_box.add_css_class("hidden-panel")
        self.hidden_box.set_visible(False)

        heading = Gtk.Label(label="Join Hidden Network")
        heading.set_halign(Gtk.Align.START)
        heading.add_css_class("ssid-title")
        self.hidden_box.append(heading)

        self.hidden_ssid_entry = Gtk.Entry()
        self.hidden_ssid_entry.set_placeholder_text("Network name (SSID)...")
        self.hidden_box.append(self.hidden_ssid_entry)

        pw_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.hidden_pw_entry = Gtk.PasswordEntry()
        self.hidden_pw_entry.set_property("placeholder-text", "Password (leave blank if open)...")
        self.hidden_pw_entry.set_show_peek_icon(True)
        self.hidden_pw_entry.set_hexpand(True)

        join_btn = Gtk.Button(label="Join")
        join_btn.add_css_class("suggested-action")

        def submit_hidden(_widget: Any = None) -> None:
            ssid = self.hidden_ssid_entry.get_text().strip()
            pw = self.hidden_pw_entry.get_text()
            if not ssid:
                return
            self.hidden_box.set_visible(False)
            self.hidden_ssid_entry.set_text("")
            self.hidden_pw_entry.set_text("")
            self.connect_hidden_async(ssid, password=pw)

        self.hidden_ssid_entry.connect("activate", lambda _w: self.hidden_pw_entry.grab_focus())
        self.hidden_pw_entry.connect("activate", submit_hidden)
        join_btn.connect("clicked", submit_hidden)

        pw_row.append(self.hidden_pw_entry)
        pw_row.append(join_btn)
        self.hidden_box.append(pw_row)

        return self.hidden_box

    def render_network_list(self, enabled: bool, networks: List[Dict[str, Any]], wifi_ip: str) -> None:
        if not enabled:
            self._last_net_sig = "disabled"
            while (child := self.list_box.get_first_child()) is not None:
                self.list_box.remove(child)
            self.status_label.set_text("Wi-Fi radio is turned off.")
            return

        active = next((n for n in networks if n["active"]), None)
        if active:
            self.status_label.set_text(f"Wi-Fi: {active['ssid']}  •  IP: {wifi_ip}")
        else:
            self.status_label.set_text("Wi-Fi: Disconnected")

        sig = json.dumps({"networks": networks, "wifi_ip": wifi_ip}, sort_keys=True)
        if sig == self._last_net_sig:
            return
        self._last_net_sig = sig

        while (child := self.list_box.get_first_child()) is not None:
            self.list_box.remove(child)

        for net in networks:
            self.list_box.append(self.build_network_row(net))

    def build_network_row(self, net: Dict[str, Any]) -> Gtk.Box:
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        outer.add_css_class("network-row")
        if net["active"]:
            outer.add_css_class("active-row")

        top_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        outer.append(top_row)

        info_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        info_box.set_hexpand(True)

        title = Gtk.Label(label=f"{self.signal_glyph(net['signal'])}  {net['ssid']}")
        title.set_halign(Gtk.Align.START)
        title.add_css_class("ssid-title")
        info_box.append(title)

        tags = [f"{net['signal']}%", net["band"], net["security"]]
        if net["saved"]:
            tags.append("Saved")
        subtitle = Gtk.Label(label=" • ".join(tags))
        subtitle.set_halign(Gtk.Align.START)
        subtitle.add_css_class("ssid-meta")
        info_box.append(subtitle)
        top_row.append(info_box)

        if net["active"]:
            disc_btn = Gtk.Button(label="Disconnect")
            disc_btn.add_css_class("destructive-action")

            def on_disconnect(_btn: Gtk.Button, n: Dict[str, Any] = net) -> None:
                def worker() -> None:
                    WifiBackend.disconnect(n)
                    GLib.idle_add(lambda: (self.refresh_async(force_rescan=False), False)[1])

                threading.Thread(target=worker, daemon=True).start()

            disc_btn.connect("clicked", on_disconnect)
            top_row.append(disc_btn)
        else:
            conn_btn = Gtk.Button(label="Connect")
            conn_btn.add_css_class("suggested-action")
            conn_btn.connect(
                "clicked", lambda _btn, n=net, c=outer: self.handle_connect_click(n, c)
            )
            top_row.append(conn_btn)

        if net["saved"]:
            forget_btn = Gtk.Button.new_from_icon_name("user-trash-symbolic")
            forget_btn.set_tooltip_text("Forget Network")

            def on_forget(_btn: Gtk.Button, n: Dict[str, Any] = net) -> None:
                def worker() -> None:
                    WifiBackend.forget(n)
                    GLib.idle_add(
                        lambda: (
                            self.refresh_async(force_rescan=False, force_profile_refresh=True),
                            False,
                        )[1]
                    )

                threading.Thread(target=worker, daemon=True).start()

            forget_btn.connect("clicked", on_forget)
            top_row.append(forget_btn)

        return outer

    def handle_connect_click(self, net: Dict[str, Any], container: Gtk.Box) -> None:
        if net["saved"] or net["security"] == "Open":
            self.connect_async(net)
            return

        last_child = container.get_last_child()
        if isinstance(last_child, Gtk.Box) and "pw-box" in last_child.get_css_classes():
            return

        pw_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        pw_box.add_css_class("pw-box")

        entry = Gtk.PasswordEntry()
        entry.set_property("placeholder-text", "Enter Wi-Fi password...")
        entry.set_show_peek_icon(True)
        entry.set_hexpand(True)

        submit_btn = Gtk.Button(label="Join")
        submit_btn.add_css_class("suggested-action")

        def do_join(_widget: Any = None) -> None:
            pw = entry.get_text()
            if pw:
                self.connect_async(net, password=pw)

        entry.connect("activate", do_join)
        submit_btn.connect("clicked", do_join)

        pw_box.append(entry)
        pw_box.append(submit_btn)
        container.append(pw_box)
        entry.grab_focus()

    def connect_async(self, net: Dict[str, Any], password: Optional[str] = None) -> None:
        self.status_label.set_text(f"Connecting to {net['ssid']}...")

        def worker() -> None:
            _, err, ok = WifiBackend.connect(net, password=password)

            def done() -> bool:
                if ok:
                    self.refresh_async(force_rescan=False, force_profile_refresh=True)
                else:
                    first_err = err.splitlines()[0].strip() if err.strip() else "Authentication error"
                    self.status_label.set_text(f"Failed: {first_err}")
                return False

            GLib.idle_add(done)

        threading.Thread(target=worker, daemon=True).start()

    def connect_hidden_async(self, ssid: str, password: Optional[str] = None) -> None:
        self.status_label.set_text(f"Connecting to hidden network {ssid}...")

        def worker() -> None:
            _, err, ok = WifiBackend.connect_hidden(ssid, password=password)

            def done() -> bool:
                if ok:
                    self.refresh_async(force_rescan=False, force_profile_refresh=True)
                else:
                    first_err = (
                        err.splitlines()[0].strip()
                        if err.strip()
                        else "Could not join hidden network"
                    )
                    self.status_label.set_text(f"Failed: {first_err}")
                return False

            GLib.idle_add(done)

        threading.Thread(target=worker, daemon=True).start()

    @staticmethod
    def signal_glyph(sig: int) -> str:
        if sig >= 80:
            return "  "
        if sig >= 60:
            return "  "
        if sig >= 40:
            return "  "
        if sig >= 20:
            return "  "
        return "  "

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
    app = WifiPopupApp()
    return app.run(sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
