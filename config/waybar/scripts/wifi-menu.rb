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

  # Returns active Ethernet connections with device name and IP
  def ethernet_connections
    out, = run('nmcli', '-t', '-f', 'NAME,TYPE,DEVICE', 'connection', 'show', '--active')
    out.lines.each_with_object([]) do |line, acc|
      parts = line.strip.split(/(?<!\\):/)
      next unless parts[1] == '802-3-ethernet'

      name = parts[0].gsub('\:', ':')
      dev = parts[2].to_s
      acc << { name: name, device: dev, ip: device_ip(dev) }
    end
  end

  # Detects saved NM VPN/WireGuard profiles + active external tun/wg interfaces
  def vpn_connections
    active_out, = run('nmcli', '-t', '-f', 'NAME,TYPE,DEVICE', 'connection', 'show', '--active')
    active_map = {}
    active_out.lines.each do |line|
      parts = line.strip.split(/(?<!\\):/)
      next unless %w[vpn wireguard tun].include?(parts[1])

      active_map[parts[0].gsub('\:', ':')] = parts[2].to_s
    end

    results = []

    all_out, = run('nmcli', '-t', '-f', 'NAME,TYPE', 'connection', 'show')
    all_out.lines.each do |line|
      parts = line.strip.split(/(?<!\\):/)
      next unless %w[vpn wireguard].include?(parts[1])

      name = parts[0].gsub('\:', ':')
      dev = active_map[name]
      results << {
        name: name,
        type: parts[1] == 'wireguard' ? 'WireGuard' : 'VPN',
        active: !dev.nil?,
        controllable: true,
        ip: dev && !dev.empty? ? device_ip(dev) : nil
      }
    end

    # Also catch active CLI/external VPN tunnels (e.g., tailscale0, wg0, tun0, proton0)
    dev_out, = run('nmcli', '-t', '-f', 'DEVICE,TYPE,STATE', 'device')
    dev_out.lines.each do |line|
      dev, type, state = line.strip.split(':')
      next unless state == 'connected'
      next unless %w[wireguard tun].include?(type) || dev.match?(/\A(tun|tap|wg|tailscale|proton|mullvad)\d*\z/)
      next if active_map.values.include?(dev)

      results << {
        name: dev,
        type: 'VPN Tunnel',
        active: true,
        controllable: false,
        ip: device_ip(dev)
      }
    end

    results
  end

  def toggle_vpn(name, state)
    run('nmcli', 'connection', state ? 'up' : 'down', name)
  end

  def device_ip(dev)
    return 'N/A' if dev.nil? || dev.empty? || dev == '--'

    ip_out, = run('nmcli', '-t', '-f', 'IP4.ADDRESS', 'device', 'show', dev)
    line = ip_out.lines.first
    line ? line.strip.split(':', 2).last.split('/').first : 'N/A'
  end

  # Fast single-command lookup of saved Wi-Fi profiles (avoids N+1 subprocess spawns)
  def wifi_profiles_map
    out, = run('nmcli', '-t', '-f', 'NAME,TYPE', 'connection', 'show')
    map = {}
    profile_names = []

    out.lines.each do |line|
      name, type = line.strip.split(/(?<!\\):/)
      next unless type == '802-11-wireless'

      clean_name = name.gsub('\:', ':')
      map[clean_name] = clean_name
      profile_names << clean_name
    end

    # Batch-fetch 802-11-wireless.ssid for all profiles in ONE nmcli invocation
    unless profile_names.empty?
      batch_out, = run('nmcli', '-t', '-f', 'connection.id,802-11-wireless.ssid', 'connection', 'show', *profile_names)
      current_id = nil
      batch_out.lines.each do |line|
        key, val = line.strip.split(':', 2)
        if key == 'connection.id'
          current_id = val.to_s
        elsif key == '802-11-wireless.ssid' && current_id && !val.to_s.empty?
          map[val.to_s] = current_id
        end
      end
    end

    map
  end

  # Fast single-command lookup of active Wi-Fi SSIDs
  def active_ssids
    out, = run('nmcli', '-t', '-f', 'NAME,TYPE', 'connection', 'show', '--active')
    active_profiles = out.lines.each_with_object([]) do |line, acc|
      name, type = line.strip.split(/(?<!\\):/)
      acc << name.gsub('\:', ':') if type == '802-11-wireless'
    end
    return [] if active_profiles.empty?

    batch_out, = run('nmcli', '-t', '-f', '802-11-wireless.ssid', 'connection', 'show', *active_profiles)
    ssids = batch_out.lines.map { |l| l.strip.split(':', 2).last.to_s }.reject(&:empty?)
    ssids.empty? ? active_profiles : ssids
  end

  def active_wifi_ip
    dev_out, = run('nmcli', '-t', '-f', 'DEVICE,TYPE', 'device')
    wifi_dev = dev_out.lines.map { |l| l.strip.split(':') }.find { |d| d[1] == 'wifi' }&.first
    device_ip(wifi_dev)
  end

  # Uses --rescan no by default so cached scan results return in ~30ms instead of blocking 10+ seconds
  def scan_networks(force_rescan: false)
    profiles = wifi_profiles_map
    active_list = active_ssids
    rescan_flag = force_rescan ? 'yes' : 'no'
    out, = run('nmcli', '-t', '-f', 'ACTIVE,SSID,SIGNAL,FREQ,SECURITY', 'device', 'wifi', 'list', '--rescan', rescan_flag)
    nets = {}

    out.lines.each do |line|
      parts = line.strip.split(/(?<!\\):/)
      next if parts.size < 5

      ssid = parts[1].gsub('\:', ':')
      next if ssid.empty?

      active = (parts[0] == 'yes') || active_list.include?(ssid)
      sig = parts[2].to_i
      freq = parts[3]
      sec = parts[4]
      profile_name = profiles[ssid]

      existing = nets[ssid]
      if !existing
        nets[ssid] = {
          ssid: ssid,
          profile: profile_name,
          active: active,
          signal: sig,
          band: freq.include?('5') ? '5 GHz' : '2.4 GHz',
          security: sec.empty? || sec == '--' ? 'Open' : sec,
          saved: !profile_name.nil? || active
        }
      else
        existing[:active] ||= active
        existing[:saved] ||= (!profile_name.nil? || active)
        existing[:profile] ||= profile_name
        if sig > existing[:signal]
          existing[:signal] = sig
          existing[:band] = freq.include?('5') ? '5 GHz' : '2.4 GHz'
        end
      end
    end

    nets.values.sort_by { |n| [n[:active] ? 0 : 1, n[:saved] ? 0 : 1, -n[:signal]] }
  end

  def connect(net, password: nil)
    if net[:saved] && password.nil?
      run('nmcli', 'connection', 'up', net[:profile] || net[:ssid])
    elsif password && !password.empty?
      out, err, ok = run('nmcli', 'device', 'wifi', 'connect', net[:ssid], 'password', password)
      run('nmcli', 'connection', 'delete', net[:ssid]) unless ok
      [out, err, ok]
    else
      run('nmcli', 'device', 'wifi', 'connect', net[:ssid])
    end
  end

  def connect_hidden(ssid, password: nil)
    args = ['device', 'wifi', 'connect', ssid, 'hidden', 'yes']
    args.push('password', password) if password && !password.empty?
    out, err, ok = run('nmcli', *args)
    run('nmcli', 'connection', 'delete', ssid) unless ok
    [out, err, ok]
  end

  def disconnect(net)
    run('nmcli', 'connection', 'down', net[:profile] || net[:ssid])
  end

  def forget(net)
    run('nmcli', 'connection', 'delete', net[:profile] || net[:ssid])
  end
end

# ─── GTK4 Application UI ─────────────────────────────────────────────────────
class WifiPopupApp < Gtk::Application
  def initialize
    super('org.mangowc.wifipopup', :flags_none)
    @monitor_pid = nil
    @refresh_pending = false
    @loading = false
    signal_connect('activate') { build_ui }
    signal_connect('shutdown') { stop_nm_monitor }
  end

  def build_ui
    apply_css

    @window = Gtk::ApplicationWindow.new(self)
    @window.title = 'Network Manager'
    @window.set_default_size(410, 560)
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

    # HeaderBar with Wi-Fi Toggle Switch, Hidden Network Button, & Rescan Button
    header = Gtk::HeaderBar.new
    @window.titlebar = header

    @toggle = Gtk::Switch.new
    @toggle.valign = :center
    @toggle.tooltip_text = 'Toggle Wi-Fi Radio'
    @toggle.signal_connect('state-set') do |_sw, state|
      WifiBackend.set_wifi(state)
      @hidden_box.visible = false unless state
      false
    end
    header.pack_start(@toggle)

    rescan_btn = Gtk::Button.new(icon_name: 'view-refresh-symbolic')
    rescan_btn.tooltip_text = 'Rescan Networks'
    rescan_btn.signal_connect('clicked') do
      @status_label.text = 'Scanning for networks...'
      refresh_async(force_rescan: true)
    end
    header.pack_end(rescan_btn)

    hidden_btn = Gtk::Button.new(icon_name: 'list-add-symbolic')
    hidden_btn.tooltip_text = 'Join Hidden Network'
    hidden_btn.signal_connect('clicked') do
      next unless @toggle.active?

      @hidden_box.visible = !@hidden_box.visible?
      @hidden_ssid_entry.grab_focus if @hidden_box.visible?
    end
    header.pack_end(hidden_btn)

    # Main Layout Container
    main_box = Gtk::Box.new(:vertical, 8)
    main_box.margin_top = 10
    main_box.margin_bottom = 12
    main_box.margin_start = 12
    main_box.margin_end = 12
    @window.child = main_box

    # Ethernet & VPN Status Container
    @system_net_box = Gtk::Box.new(:vertical, 6)
    @system_net_box.visible = false
    main_box.append(@system_net_box)

    @status_label = Gtk::Label.new('Loading networks...')
    @status_label.add_css_class('status-banner')
    @status_label.halign = :start
    main_box.append(@status_label)

    # Collapsible Hidden Network Form
    main_box.append(build_hidden_network_panel)

    # Scrollable Wi-Fi Network List
    scrolled = Gtk::ScrolledWindow.new
    scrolled.vexpand = true
    scrolled.set_policy(:never, :automatic)
    main_box.append(scrolled)

    @list_box = Gtk::ListBox.new
    @list_box.selection_mode = :none
    @list_box.add_css_class('network-list')
    scrolled.child = @list_box

    # Present window IMMEDIATELY before running any nmcli queries
    @window.present

    # Load cached network state asynchronously right after window opens
    refresh_async(force_rescan: false)
    start_nm_monitor
  end

  def refresh_async(force_rescan: false)
    return if @loading

    @loading = true
    Thread.new do
      enabled = WifiBackend.wifi_enabled?
      eths = WifiBackend.ethernet_connections
      vpns = WifiBackend.vpn_connections
      networks = enabled ? WifiBackend.scan_networks(force_rescan: force_rescan) : []
      wifi_ip = enabled && networks.any? { |n| n[:active] } ? WifiBackend.active_wifi_ip : 'N/A'

      GLib::Idle.add do
        @loading = false
        @toggle.active = enabled
        render_system_indicators(eths, vpns)
        render_network_list(enabled, networks, wifi_ip)
        false
      end
    end
  end

  def start_nm_monitor
    Thread.new do
      Open3.popen2('nmcli', 'monitor') do |_stdin, stdout, wait_thr|
        @monitor_pid = wait_thr.pid
        stdout.each_line do |line|
          next unless line.match?(/connected|disconnected|using connection|wifi/i)

          schedule_debounced_refresh
        end
      end
    rescue StandardError
      nil
    end
  end

  def stop_nm_monitor
    Process.kill('TERM', @monitor_pid) if @monitor_pid
  rescue StandardError
    nil
  end

  def schedule_debounced_refresh
    return if @refresh_pending

    @refresh_pending = true
    GLib::Timeout.add(350) do
      @refresh_pending = false
      refresh_async(force_rescan: false)
      false
    end
  end

  def render_system_indicators(eths, vpns)
    while (child = @system_net_box.first_child)
      @system_net_box.remove(child)
    end

    @system_net_box.visible = !(eths.empty? && vpns.empty?)

    eths.each do |eth|
      row = Gtk::Box.new(:horizontal, 8)
      row.add_css_class('sys-card')
      row.add_css_class('eth-card')

      info = Gtk::Box.new(:vertical, 2)
      info.hexpand = true

      title = Gtk::Label.new("    Ethernet Connected (#{eth[:device]})")
      title.halign = :start
      title.add_css_class('sys-title')
      info.append(title)

      meta = Gtk::Label.new("#{eth[:name]}  •  IP: #{eth[:ip]}")
      meta.halign = :start
      meta.add_css_class('ssid-meta')
      info.append(meta)

      row.append(info)
      @system_net_box.append(row)
    end

    vpns.each do |vpn|
      row = Gtk::Box.new(:horizontal, 8)
      row.add_css_class('sys-card')
      row.add_css_class('vpn-active') if vpn[:active]

      info = Gtk::Box.new(:vertical, 2)
      info.hexpand = true

      icon = vpn[:active] ? '  ' : '  '
      title = Gtk::Label.new("#{icon}  #{vpn[:name]}")
      title.halign = :start
      title.add_css_class('sys-title')
      info.append(title)

      sub_text = vpn[:active] ? "#{vpn[:type]} Active • IP: #{vpn[:ip]}" : "#{vpn[:type]} • Disconnected"
      meta = Gtk::Label.new(sub_text)
      meta.halign = :start
      meta.add_css_class('ssid-meta')
      info.append(meta)
      row.append(info)

      if vpn[:controllable]
        sw = Gtk::Switch.new
        sw.active = vpn[:active]
        sw.valign = :center
        sw.signal_connect('state-set') do |_widget, target_state|
          @status_label.text = "#{target_state ? 'Connecting' : 'Disconnecting'} #{vpn[:name]}..."
          Thread.new do
            _out, err, ok = WifiBackend.toggle_vpn(vpn[:name], target_state)
            GLib::Idle.add do
              if ok
                refresh_async(force_rescan: false)
              else
                @status_label.text = "VPN Error: #{err.lines.first&.strip || 'Failed'}"
                refresh_async(force_rescan: false)
              end
              false
            end
          end
          false
        end
        row.append(sw)
      end

      @system_net_box.append(row)
    end
  end

  def build_hidden_network_panel
    @hidden_box = Gtk::Box.new(:vertical, 8)
    @hidden_box.add_css_class('hidden-panel')
    @hidden_box.visible = false

    heading = Gtk::Label.new('Join Hidden Network')
    heading.halign = :start
    heading.add_css_class('ssid-title')
    @hidden_box.append(heading)

    @hidden_ssid_entry = Gtk::Entry.new
    @hidden_ssid_entry.placeholder_text = 'Network name (SSID)...'
    @hidden_box.append(@hidden_ssid_entry)

    pw_row = Gtk::Box.new(:horizontal, 6)
    @hidden_pw_entry = Gtk::PasswordEntry.new
    @hidden_pw_entry.placeholder_text = 'Password (leave blank if open)...'
    @hidden_pw_entry.show_peek_icon = true
    @hidden_pw_entry.hexpand = true

    join_btn = Gtk::Button.new(label: 'Join')
    join_btn.add_css_class('suggested-action')

    submit_hidden = proc do
      ssid = @hidden_ssid_entry.text.strip
      pw = @hidden_pw_entry.text
      next if ssid.empty?

      @hidden_box.visible = false
      @hidden_ssid_entry.text = ''
      @hidden_pw_entry.text = ''
      connect_hidden_async(ssid, password: pw)
    end

    @hidden_ssid_entry.signal_connect('activate') { @hidden_pw_entry.grab_focus }
    @hidden_pw_entry.signal_connect('activate', &submit_hidden)
    join_btn.signal_connect('clicked', &submit_hidden)

    pw_row.append(@hidden_pw_entry)
    pw_row.append(join_btn)
    @hidden_box.append(pw_row)

    @hidden_box
  end

  def render_network_list(enabled, networks, wifi_ip)
    while (child = @list_box.first_child)
      @list_box.remove(child)
    end

    unless enabled
      @status_label.text = 'Wi-Fi radio is turned off.'
      return
    end

    active = networks.find { |n| n[:active] }
    @status_label.text = if active
                           "Wi-Fi: #{active[:ssid]}  •  IP: #{wifi_ip}"
                         else
                           'Wi-Fi: Disconnected'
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

    if net[:active]
      disc_btn = Gtk::Button.new(label: 'Disconnect')
      disc_btn.add_css_class('destructive-action')
      disc_btn.signal_connect('clicked') do
        Thread.new do
          WifiBackend.disconnect(net)
          GLib::Idle.add do
            refresh_async(force_rescan: false)
            false
          end
        end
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
        Thread.new do
          WifiBackend.forget(net)
          GLib::Idle.add do
            refresh_async(force_rescan: false)
            false
          end
        end
      end
      top_row.append(forget_btn)
    end

    outer
  end

  def handle_connect_click(net, container)
    if net[:saved] || net[:security] == 'Open'
      connect_async(net)
      return
    end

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
      connect_async(net, password: pw) unless pw.empty?
    end

    entry.signal_connect('activate', &do_join)
    submit_btn.signal_connect('clicked', &do_join)

    pw_box.append(entry)
    pw_box.append(submit_btn)
    container.append(pw_box)
    entry.grab_focus
  end

  def connect_async(net, password: nil)
    @status_label.text = "Connecting to #{net[:ssid]}..."
    Thread.new do
      _out, err, ok = WifiBackend.connect(net, password: password)
      GLib::Idle.add do
        if ok
          refresh_async(force_rescan: false)
        else
          @status_label.text = "Failed: #{err.lines.first&.strip || 'Authentication error'}"
        end
        false
      end
    end
  end

  def connect_hidden_async(ssid, password: nil)
    @status_label.text = "Connecting to hidden network #{ssid}..."
    Thread.new do
      _out, err, ok = WifiBackend.connect_hidden(ssid, password: password)
      GLib::Idle.add do
        if ok
          refresh_async(force_rescan: false)
        else
          @status_label.text = "Failed: #{err.lines.first&.strip || 'Could not join hidden network'}"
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
    CSS
    Gtk::StyleContext.add_provider_for_display(
      Gdk::Display.default,
      provider,
      Gtk::StyleProvider::PRIORITY_APPLICATION
    )
  end
end

WifiPopupApp.new.run

