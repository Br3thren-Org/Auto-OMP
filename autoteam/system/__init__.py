"""What differs between the systems: the same functions, from the module for the one this runs on."""
import sys

if sys.platform == "win32":
    from .windows import *  # noqa: F401,F403
else:
    from .linux import *  # noqa: F401,F403
