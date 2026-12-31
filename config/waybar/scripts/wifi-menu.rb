#!/usr/bin/env ruby
# frozen_string_literal: true

require 'open3'

# Helper to run commands safely without shell injection
def run_cmd(*args)
  stdout, stderr, status = Open3.capture3(*args)
  [stdout, stderr, status.success?]
end

# Helper to pipe options into fuzzel and capture the user's pick
def fuzzel_prompt(items, prompt:, password: false)
  cmd = ['fuzzel', '--dmenu', '--prompt', prompt]
  cmd << '--password' if password

  stdout, _stderr, success = Open3.capture3(*cmd, stdin_data: items.join("\n"))
  return nil unless success

  choice = stdout.strip
  choice.empty? ? nil : choice
end

# Send desktop notification if notify-send (libnotify) is installed
def notify(title, body = '')
  system('notify-send', '-a', 'Wi-Fi Menu', title, body) if system('which notify-send > /dev/null 2>&1')
end

# 1. Check current Wi-Fi radio state
radio_out, = run_cmd('nmcli', 'radio', 'wifi')
wifi_enabled = radio_out.strip == 'enabled'

unless wifi_enabled
  action = fuzzel_prompt(['    Enable Wi-Fi'], prompt: 'Wi-Fi: ')
  if action
    run_cmd('nmcli', 'radio', 'wifi', 'on')
    notify('Wi-Fi Enabled', 'Scanning for networks...')
  end
  exit 0
end

# 2. Fetch saved Wi-Fi connection profiles
saved_out, = run_cmd('nmcli', '-t', '-f', 'NAME,TYPE', 'connection', 'show')
saved_ssids = saved_out.lines.each_with_object([]) do |line, acc|
  name, type = line.strip.split(':')
  acc << name if type == '802-11-wireless'
end

# 3. Scan and list visible Wi-Fi networks (ACTIVE, SSID, SIGNAL, SECURITY)
wifi_out, = run_cmd('nmcli', '-t', '-f', 'ACTIVE,SSID,SIGNAL,SECURITY', 'device', 'wifi', 'list', '--rescan', 'auto')

networks = {}
wifi_out.lines.each do |line|
  # Handle escaped colons in SSIDs (nmcli escapes ':' as '\:')
  parts = line.strip.split(/(?<!\\):/)
  next if parts.size < 4

  active = parts[0] == 'yes'
  ssid = parts[1].gsub('\:', ':')
  signal = parts[2].to_i
  security = parts[3]

  next if ssid.empty? # Skip hidden/blank SSIDs

  # Deduplicate mesh APs by keeping the strongest signal per SSID
  if !networks[ssid] || signal > networks[ssid][:signal]
    networks[ssid] = {
      ssid: ssid,
      active: active,
      signal: signal,
      security: security,
      saved: saved_ssids.include?(ssid)
    }
  end
end

# Sort: Active first, then saved networks, then strongest signal
sorted = networks.values.sort_by do |net|
  [net[:active] ? 0 : 1, net[:saved] ? 0 : 1, -net[:signal]]
end

# 4. Build Fuzzel menu items
menu_entries = {}
menu_items = sorted.map do |net|
  status_icon = if net[:active]
                  ' '
                elsif net[:saved]
                  ' '
                elsif net[:security].empty? || net[:security] == '--'
                  ' '
                else
                  ' '
                end

  label = format('%s %-28s %3d%%', status_icon, net[:ssid], net[:signal])
  menu_entries[label] = net
  label
end

menu_items << '  Rescan Networks'
menu_items << '    Disable Wi-Fi'

# 5. Show main menu
selection = fuzzel_prompt(menu_items, prompt: 'Wi-Fi: ')
exit 0 unless selection

case selection
when '    Disable Wi-Fi'
  run_cmd('nmcli', 'radio', 'wifi', 'off')
  notify('Wi-Fi Disabled')
  exit 0
when '  Rescan Networks'
  run_cmd('nmcli', 'device', 'wifi', 'rescan')
  exec(__FILE__)
end

chosen = menu_entries[selection]
exit 0 unless chosen

if chosen[:active]
  notify('Already Connected', "Connected to #{chosen[:ssid]}")
  exit 0
end

# 6. Connect: Auto-connect if saved, or prompt for password if secured
if chosen[:saved]
  notify('Connecting...', "Using saved profile for #{chosen[:ssid]}")
  _out, err, ok = run_cmd('nmcli', 'connection', 'up', chosen[:ssid])
  if ok
    notify('Connected', "Connected to #{chosen[:ssid]}")
  else
    notify('Connection Failed', err.strip)
  end
elsif chosen[:security].empty? || chosen[:security] == '--'
  notify('Connecting...', "Connecting to open network #{chosen[:ssid]}")
  _out, err, ok = run_cmd('nmcli', 'device', 'wifi', 'connect', chosen[:ssid])
  notify(ok ? 'Connected' : 'Connection Failed', ok ? chosen[:ssid] : err.strip)
else
  password = fuzzel_prompt([], prompt: "Password (#{chosen[:ssid]}): ", password: true)
  exit 0 unless password

  notify('Connecting...', "Authenticating with #{chosen[:ssid]}")
  _out, err, ok = run_cmd('nmcli', 'device', 'wifi', 'connect', chosen[:ssid], 'password', password)
  if ok
    notify('Connected', "Connected to #{chosen[:ssid]}")
  else
    # Clean up failed incomplete NetworkManager profile so future retries don't break
    run_cmd('nmcli', 'connection', 'delete', chosen[:ssid])
    notify('Connection Failed', err.strip)
  end
end
