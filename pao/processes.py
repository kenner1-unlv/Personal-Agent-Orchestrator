"""Console-free worker children on Windows, without desktop focus or privilege changes."""

import sys


def background_options(platform=None):
    if (platform or sys.platform) == "win32":
        return {"creationflags": 0x08000000}  # CREATE_NO_WINDOW; not a GUI/login bypass.
    return {}
