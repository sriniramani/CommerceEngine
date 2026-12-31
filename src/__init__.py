"""CommerceEngine: the staff app, and the code it shares with the SafeOTC platform."""

import sys

if sys.platform == "win32":
    # CTranslate2 crashes with an access violation on the outdated msvcp140.dll that some
    # Windows installs have in System32. Load the copy from the msvc-runtime package first.
    import ctypes
    from pathlib import Path

    _dll = Path(sys.prefix) / "Scripts" / "msvcp140.dll"
    if _dll.exists():
        ctypes.CDLL(str(_dll))
