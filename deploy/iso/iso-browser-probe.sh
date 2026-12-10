#!/usr/bin/bash
# Live ISO diagnostics only: no disks, credentials, external network or writes.
# Emit fixed-status fields; never dump browser arguments, URLs or stderr.
set -u
browser_uid="$(id -u bitriver-installer 2>/dev/null || printf 'missing')"
# The patched WebUI launcher uses the dedicated installer account's home.
# Check the actual expected profile, not the obsolete root runtime path.
# Detect access failures; do NOT relax directory or X11 permissions.
for sample in $(seq 1 22); do
  firefox=no
  xwayland=no
  for proc in /proc/[0-9]*; do
    [[ -r "$proc/comm" ]] || continue
    proc_name=""
    IFS= read -r proc_name < "$proc/comm" || true
    [[ "$proc_name" == Xwayland ]] && xwayland=yes
    if [[ "$proc_name" == firefox* && "$browser_uid" != missing ]]; then
      uid="$(stat -c %u "$proc" 2>/dev/null || printf unknown)"
      [[ "$uid" == "$browser_uid" ]] && firefox=yes
    fi
  done
  http_code=unavailable
  if command -v curl >/dev/null 2>&1; then
    http_code="$(curl --noproxy '*' -m 2 -s -o /dev/null -w '%{http_code}' \
      http://127.0.0.1/cockpit/@localhost/anaconda-webui/index.html 2>/dev/null || printf 'unavailable')"
  fi
  # Query Xwayland using the same unprivileged account as Firefox.
  # Do not emit window names, titles, cookies, environment or raw output.
  profile_traversable=unavailable
  root_runtime_mode=unavailable
  if [[ "$browser_uid" != missing ]] && command -v runuser >/dev/null 2>&1; then
    if [[ -d /run/user/0 ]]; then
      root_runtime_mode="$(stat -c %a /run/user/0 2>/dev/null || printf unavailable)"
    fi
    profile_traversable=no
    if runuser -u bitriver-installer -- test -x /var/lib/bitriver-installer-browser/.anaconda/firefox-profile 2>/dev/null; then
      profile_traversable=yes
    fi

  fi
  # The helper reproduces the observed Firefox environment as its own UID.
  # Only enumerated status fields and a numeric window count leave the helper.
  session_status="$(python3 /usr/libexec/bitriver/probe-browser-session.py 2>/dev/null || true)"
  if [[ ! "$session_status" =~ ^session_seen=(yes|no)\ x11_connectable=(yes|no|unavailable)\ x11_windows=([0-9]+|unavailable)\ xauth_present=(yes|no)\ xauth_readable=(yes|no|unavailable)\ wayland_present=(yes|no)\ wayland_socket_access=(yes|no|unavailable)$ ]]; then
    session_status='session_seen=no x11_connectable=unavailable x11_windows=unavailable xauth_present=no xauth_readable=unavailable wayland_present=no wayland_socket_access=unavailable'
  fi
  browser_log_errors=unavailable
  if [[ -r /tmp/webui-browser.log ]]; then
    browser_log_errors="$(grep -Eic 'error|failed|denied|sandbox' \
      /tmp/webui-browser.log 2>/dev/null || true)"
    [[ -n "$browser_log_errors" ]] || browser_log_errors=0
  fi
  printf 'BITRIVER_ISO_PROBE sample=%s firefox_unprivileged=%s xwayland=%s cockpit_http=%s browser_error_count=%s root_runtime_mode=%s firefox_profile_traversable=%s %s\n' \
    "$sample" "$firefox" "$xwayland" "$http_code" "$browser_log_errors" \
    "$root_runtime_mode" "$profile_traversable" "$session_status"
  sleep 20
done
