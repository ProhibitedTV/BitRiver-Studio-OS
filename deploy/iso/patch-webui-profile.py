#!/usr/bin/env python3
"""Apply a narrowly scoped workaround to the Fedora 44 WebUI 68 launcher.

Keep the Firefox profile under the dedicated, non-root installer's home.
Do not modify root runtime permissions, X11 ACLs, or browser sandboxing.
Fail on unknown launcher layouts so a new upstream version is reviewed.
"""
import pathlib
import sys


def patch(source: str) -> str:
    replacements = (
        (
            '    FIREFOX_PROFILE_PATH="${XDG_RUNTIME_DIR}/anaconda/firefox-profile"',
            '    if [[ "$INSTALLER_USER" != bitriver-installer ]]; then\n'
            '        echo "Unexpected BitRiver installer browser account" >&2\n'
            '        return 1\n'
            '    fi\n'
            '    FIREFOX_PROFILE_PATH="/var/lib/bitriver-installer-browser/.anaconda/firefox-profile"',
        ),
        (
            '        rm -rf ${FIREFOX_PROFILE_PATH}',
            '        pkexec --user "${INSTALLER_USER}" rm -rf -- "${FIREFOX_PROFILE_PATH}"',
        ),
    )
    for old, new in replacements:
        if source.count(old) != 1:
            raise ValueError("Unexpected Anaconda WebUI launcher layout; review upstream before patching")
        source = source.replace(old, new, 1)
    return source


if __name__ == "__main__":
    launcher = pathlib.Path(sys.argv[1])
    launcher.write_text(patch(launcher.read_text(encoding="utf-8")), encoding="utf-8")
