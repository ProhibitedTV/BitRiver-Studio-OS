#!/usr/bin/env python3
"""Experimental WebUI 68 local X11 authorization workaround.

Only the disposable live installer is patched. The root compositor's
display is never opened to all users, and no Xauthority cookie is copied.
Require the dedicated installer account and a local display, verify access
before launching Firefox, and remove a grant made by this launcher on exit.
"""
import pathlib
import sys

LAUNCH = '    HOME="$BROWSER_HOME" XDG_CURRENT_DESKTOP=GNOME \\\n    pkexec --user $INSTALLER_USER env DISPLAY=$DISPLAY "${user_environment[@]}" "${BROWSER[@]}" http://"$WEBUI_ADDRESS""$URL_PATH" &'
CLEANUP = '    kill $BLOCK_ON_PID'

# Use literal shell text in the version-specific replacement.
LOCAL_LAUNCH = r'''    # BitRiver live installer: only the dedicated browser account on a local
    # XWayland display. Never use xhost +, a wildcard, or a network display.
    bitriver_display_stage() {
        logger -t bitriver-iso-display -- "BITRIVER_ISO_DISPLAY $1" || true
        echo "BITRIVER_ISO_DISPLAY $1" >&2
    }
    if [[ "$INSTALLER_USER" != bitriver-installer || "$DEFAULT_BROWSER_CMD" != firefox ||
          ! "${DISPLAY:-}" =~ ^:[0-9]+(\.[0-9]+)?$ ]]; then
        bitriver_display_stage "invalid installer session"
        exit 1
    fi
    BITRIVER_X11_GRANTED=0
    BITRIVER_ROOT_AUTH=""
    bitriver_xhost() {
        if [[ -n "$BITRIVER_ROOT_AUTH" ]]; then
            timeout 5 env XAUTHORITY="$BITRIVER_ROOT_AUTH" DISPLAY="$DISPLAY" xhost "$@"
        else
            timeout 5 xhost "$@"
        fi
    }
    bitriver_revoke_x11() {
        if [[ "$BITRIVER_X11_GRANTED" == 1 ]]; then
            if bitriver_xhost -SI:localuser:bitriver-installer >/dev/null 2>&1; then
                bitriver_display_stage "scoped grant revoked"
            else
                bitriver_display_stage "scoped grant revocation failed"
            fi
            BITRIVER_X11_GRANTED=0
        fi
    }
    trap 'bitriver_revoke_x11; rm -rf -- "$BROWSER_HOME"' EXIT
    if ! timeout 5 runuser -u bitriver-installer -- env -u XAUTHORITY DISPLAY="$DISPLAY" xdpyinfo >/dev/null 2>&1; then
        if ! bitriver_xhost >/dev/null 2>&1; then
            if ! BITRIVER_ROOT_AUTH="$(python3 /usr/libexec/bitriver/find-xwayland-authority.py "$DISPLAY")" ||
                  ! bitriver_xhost >/dev/null 2>&1; then
                bitriver_display_stage "root display authorization unavailable"
                exit 1
            fi
            bitriver_display_stage "root display authorization verified"
        fi
        if ! bitriver_xhost +SI:localuser:bitriver-installer >/dev/null 2>&1; then
            bitriver_display_stage "scoped grant failed"
            exit 1
        fi
        BITRIVER_X11_GRANTED=1
    fi
    if ! timeout 5 runuser -u bitriver-installer -- env -u XAUTHORITY DISPLAY="$DISPLAY" xdpyinfo >/dev/null 2>&1; then
        bitriver_display_stage "dedicated account cannot connect"
        exit 1
    fi
    bitriver_display_stage "dedicated account verified"
    bitriver_browser_environment=()
    for setting in "${user_environment[@]}"; do
        [[ "$setting" == XAUTHORITY=* ]] || bitriver_browser_environment+=("$setting")
    done
    HOME="$BROWSER_HOME" XDG_CURRENT_DESKTOP=GNOME \
    pkexec --user "$INSTALLER_USER" env -u XAUTHORITY "${bitriver_browser_environment[@]}" DISPLAY="$DISPLAY" MOZ_ENABLE_WAYLAND=0 "${BROWSER[@]}" http://"$WEBUI_ADDRESS""$URL_PATH" &'''

def patch(source: str) -> str:
    replacements = (
        (LAUNCH, LOCAL_LAUNCH),
        (CLEANUP, CLEANUP + '\n    if declare -F bitriver_revoke_x11 >/dev/null; then bitriver_revoke_x11; fi'),
    )
    for old, new in replacements:
        if source.count(old) != 1:
            raise ValueError("Unexpected Anaconda WebUI display launcher layout; review upstream")
        source = source.replace(old, new, 1)
    return source


if __name__ == "__main__":
    launcher = pathlib.Path(sys.argv[1])
    launcher.write_text(patch(launcher.read_text(encoding="utf-8")), encoding="utf-8")
