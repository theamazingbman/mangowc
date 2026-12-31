#!/usr/bin/env ruby
# frozen_string_literal: true

require 'gtk4'
require 'open3'

# ─── Backend Helper for NetworkManager (nmcli) ───────────────────────────────
module WifiBackend
  module_function

  def run(*args)
    out, err, status = Open3.capture3(*args)
    [out, err, status.success?]
  end

  def wifi_enabled?
    out, = run('nmcli', 'radio', 'wifi')
    out.strip == 'enabled'
  end

  def set_wifi(state)
    run('nmcli', 'radio', 'wifi', state ? 'on' : 'off')
  end

  def rescan
    run('nmcli', 'device', 'wifi', 'rescan')
  end

  def saved_profiles
    out, = run('nmcli', '-t', '-f', 'NAME,TYPE', 'connection', 'show')
    out.lines.each_with_object([]) do |line, acc|
      name, type = line.strip.split(':')
      acc << name if type == '802-11-wireless'
    end
  end

  def active_ip
    dev_out, = run('nmcli', '-t', '-f', 'DEVICE,TYPE', 'device')
    wifi_dev = dev_out.lines.map { |l| l.strip.split(':') }.find { |d| d[1] == 'wifi' }&.first
    return 'N/A' unless wifi_dev

    ip_out, = run('nmcli', '-t', '-f', 'IP4.ADDRESS', 'device', 'show', wifi_dev)
    line = ip_out.lines.first
    line ? line.strip.split(':', 2).last.split('/').first : 'N/A'
  end

  def scan_networks
    saved = saved_profiles
    out, = run('nmcli', '-t', '-f', 'ACTIVE,SSID,SIGNAL,FREQ,SECURITY', 'device', 'wifi', 'list')
    nets = {}

    out.lines.each do |line|
      parts = line.strip.split(/(?<!\\):/)
      next if parts.size < 5

      active = parts[0] == 'yes'
      ssid = parts[1].gsub('\:', ':')
      next if ssid.empty?

      sig = parts[2].to_i
      freq = parts[3]
      sec = parts[4]

      if !nets[ssid] || sig > nets[ssid][:signal]
        nets[ssid] = {
          ssid: ssid,
          active: active,
          signal: sig,
          band: freq.include?('5') ? '5 GHz' : '2.4 GHz',
          security: sec.empty? || sec == '--' ? 'Open' : sec,
          saved: saved.include?(ssid)
        }
      end
    end

    nets.values.sort_by { |n| [n[:active] ? 0 : 1, n[:saved] ? 0 : 1, -n[:signal]] }
  end

  def connect(ssid, password: nil, saved: false)
    if saved && password.nil?
      run('nmcli', 'connection', 'up', ssid)
    elsif password && !password.empty?
      out, err, ok = run('nmcli', 'device', 'wifi', 'connect', ssid, 'password', password)
      run('nmcli', 'connection', 'delete', ssid) unless ok
      [out, err, ok]
    else
      run('nmcli', 'device', 'wifi', 'connect', ssid)
    end
  end

  def disconnect(ssid)
    run('nmcli', 'connection', 'down', ssid)
  end

  def forget(ssid)
    run('nmcli', 'connection', 'delete', ssid)
  end
end

# ─── GTK4 Application UI ─────────────────────────────────────────────────────
class WifiPopupApp < Gtk::Application
  def initialize
    super('org.mangowc.wifipopup', :flags_none)
    signal_connect('activate') { build_ui }
  end

  def build_ui
    apply_css

    @window = Gtk::ApplicationWindow.new(self)
    @window.title = 'Wi-Fi Manager'
    @window.set_default_size(400, 520)
    @window.resizable = false

    # Close window cleanly on Escape key
    key_ctrl = Gtk::EventControllerKey.new
    key_ctrl.signal_connect('key-pressed') do |_ctrl, keyval, _keycode, _state|
      if keyval == Gdk::Keyval::KEY_Escape
        @window.close
        true
      else
        false
      end
    end
    @window.add_controller(key_ctrl)

    # HeaderBar with Wi-Fi Toggle Switch & Rescan Button
    header = Gtk::HeaderBar.new
    @window.titlebar = header

    @toggle = Gtk::Switch.new
    @toggle.active = WifiBackend.wifi_enabled?
    @toggle.valign = :center
    @toggle.signal_connect('state-set') do |_sw, state|
      WifiBackend.set_wifi(state)
      GLib::Timeout.add(600) do
        refresh_list
        false
      end
      false
    end
    header.pack_start(@toggle)

    rescan_btn = Gtk::Button.new(icon_name: 'view-refresh-symbolic')
    rescan_btn.tooltip_text = 'Rescan Networks'
    rescan_btn.signal_connect('clicked') do
      @status_label.text = 'Scanning...'
      Thread.new do
        WifiBackend.rescan
        GLib::Idle.add do
          refresh_list
          false
        end
      end
    end
    header.pack_end(rescan_btn)

    # Main Layout Container
    main_box = Gtk::Box.new(:vertical, 10)
    main_box.margin_top = 12
    main_box.margin_bottom = 12
    main_box.margin_start = 12
    main_box.margin_end = 12
    @window.child = main_box

    @status_label = Gtk::Label.new('')
    @status_label.add_css_class('status-banner')
    @status_label.halign = :start
    main_box.append(@status_label)

    # Scrollable Network List
    scrolled = Gtk::ScrolledWindow.new
    scrolled.vexpand = true
    scrolled.set_policy(:never, :automatic)
    main_box.append(scrolled)

    @list_box = Gtk::ListBox.new
    @list_box.selection_mode = :none
    @list_box.add_css_class('network-list')
    scrolled.child = @list_box

    refresh_list
    @window.present
  end

  def refresh_list
    while (child = @list_box.first_child)
      @list_box.remove(child)
    end

    unless WifiBackend.wifi_enabled?
      @status_label.text = 'Wi-Fi radio is turned off.'
      return
    end

    networks = WifiBackend.scan_networks
    active = networks.find { |n| n[:active] }

    @status_label.text = if active
                           "Connected to #{active[:ssid]}  •  IP: #{WifiBackend.active_ip}"
                         else
                           'Disconnected'
                         end

    networks.each do |net|
      @list_box.append(build_network_row(net))
    end
  end

  def build_network_row(net)
    outer = Gtk::Box.new(:vertical, 6)
    outer.add_css_class('network-row')
    outer.add_css_class('active-row') if net[:active]

    top_row = Gtk::Box.new(:horizontal, 8)
    outer.append(top_row)

    # Left: SSID & Metadata
    info_box = Gtk::Box.new(:vertical, 2)
    info_box.hexpand = true

    title = Gtk::Label.new("#{signal_glyph(net[:signal])}  #{net[:ssid]}")
    title.halign = :start
    title.add_css_class('ssid-title')
    info_box.append(title)

    tags = ["#{net[:signal]}%", net[:band], net[:security]]
    tags << 'Saved' if net[:saved]
    subtitle = Gtk::Label.new(tags.join(' • '))
    subtitle.halign = :start
    subtitle.add_css_class('ssid-meta')
    info_box.append(subtitle)
    top_row.append(info_box)

    # Right: Action Buttons
    if net[:active]
      disc_btn = Gtk::Button.new(label: 'Disconnect')
      disc_btn.add_css_class('destructive-action')
      disc_btn.signal_connect('clicked') do
        WifiBackend.disconnect(net[:ssid])
        refresh_list
      end
      top_row.append(disc_btn)
    else
      conn_btn = Gtk::Button.new(label: 'Connect')
      conn_btn.add_css_class('suggested-action')
      conn_btn.signal_connect('clicked') do
        handle_connect_click(net, outer)
      end
      top_row.append(conn_btn)
    end

    if net[:saved]
      forget_btn = Gtk::Button.new(icon_name: 'user-trash-symbolic')
      forget_btn.tooltip_text = 'Forget Network'
      forget_btn.signal_connect('clicked') do
        WifiBackend.forget(net[:ssid])
        refresh_list
      end
      top_row.append(forget_btn)
    end

    outer
  end

  def handle_connect_click(net, container)
    if net[:saved] || net[:security] == 'Open'
      connect_async(net[:ssid], saved: net[:saved])
      return
    end

    # Reveal inline password entry for new secured networks
    return if container.last_child.is_a?(Gtk::Box) && container.last_child.css_classes.include?('pw-box')

    pw_box = Gtk::Box.new(:horizontal, 6)
    pw_box.add_css_class('pw-box')

    entry = Gtk::PasswordEntry.new
    entry.placeholder_text = 'Enter Wi-Fi password...'
    entry.show_peek_icon = true
    entry.hexpand = true

    submit_btn = Gtk::Button.new(label: 'Join')
    submit_btn.add_css_class('suggested-action')

    do_join = proc do
      pw = entry.text
      connect_async(net[:ssid], password: pw) unless pw.empty?
    end

    entry.signal_connect('activate', &do_join)
    submit_btn.signal_connect('clicked', &do_join)

    pw_box.append(entry)
    pw_box.append(submit_btn)
    container.append(pw_box)
    entry.grab_focus
  end

  def connect_async(ssid, password: nil, saved: false)
    @status_label.text = "Connecting to #{ssid}..."
    Thread.new do
      _out, err, ok = WifiBackend.connect(ssid, password: password, saved: saved)
      GLib::Idle.add do
        if ok
          refresh_list
        else
          @status_label.text = "Failed: #{err.lines.first&.strip || 'Authentication error'}"
        end
        false
      end
    end
  end

  def signal_glyph(sig)
    return '  ' if sig >= 80
    return '  ' if sig >= 60
    return '  ' if sig >= 40
    return '  ' if sig >= 20

    '  '
  end

  def apply_css
    provider = Gtk::CssProvider.new
    provider.load_from_data(<<~CSS)
      window {
        background-color: #161b22;
        color: #e6edf3;
      }
      .status-banner {
        font-size: 13px;
        font-weight: bold;
        color: #5d8bbb;
        padding: 4px 6px;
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
    CSS
    Gtk::StyleContext.add_provider_for_display(
      Gdk::Display.default,
      provider,
      Gtk::StyleProvider::PRIORITY_APPLICATION
    )
  end
end

WifiPopupApp.new.run

