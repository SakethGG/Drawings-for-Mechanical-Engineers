"""mechdraw: STEP assembly in, manufacturing drawing set out."""
import os
import sys

__version__ = "1.1.0"

if sys.platform == "win32":                       # numba needs Microsoft's C++ runtime; the package msvc-runtime puts it here
    os.add_dll_directory(sys.prefix)
