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
    if [[ "$INSTALLER_USER" != bitriver-installer || "$DEFAULT_BROWSER_CMD" != firefox ||
          ! "${DISPLAY:-}" =~ ^:[0-9]+(\.[0-9]+)?$ ]]; then
        echo "BITRIVER_ISO_DISPLAY invalid installer session" >&2
        exit 1
    fi
    BITRIVER_X11_GRANTED=0
    bitriver_revoke_x11() {
        if [[ "$BITRIVER_X11_GRANTED" == 1 ]]; then
            timeout 5 xhost -SI:localuser:bitriver-installer >/dev/null 2>&1 || true
            BITRIVER_X11_GRANTED=0
        fi
    }
    trap 'bitriver_revoke_x11; rm -rf -- "$BROWSER_HOME"' EXIT
    if ! timeout 5 runuser -u bitriver-installer -- env -u XAUTHORITY DISPLAY="$DISPLAY" xdpyinfo >/dev/null 2>&1; then
        if ! timeout 5 xhost +SI:localuser:bitriver-installer >/dev/null 2>&1; then
            echo "BITRIVER_ISO_DISPLAY scoped grant failed" >&2
            exit 1
        fi
        BITRIVER_X11_GRANTED=1
    fi
    if ! timeout 5 runuser -u bitriver-installer -- env -u XAUTHORITY DISPLAY="$DISPLAY" xdpyinfo >/dev/null 2>&1; then
        echo "BITRIVER_ISO_DISPLAY dedicated account cannot connect" >&2
        exit 1
    fi
    echo "BITRIVER_ISO_DISPLAY dedicated account verified" >&2
    HOME="$BROWSER_HOME" XDG_CURRENT_DESKTOP=GNOME \
    pkexec --user "$INSTALLER_USER" env "${user_environment[@]}" DISPLAY="$DISPLAY" MOZ_ENABLE_WAYLAND=0 "${BROWSER[@]}" http://"$WEBUI_ADDRESS""$URL_PATH" &'''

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
