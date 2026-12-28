import os
import sys

# Before the package is imported: an older Python stops in it with a traceback. So this file keeps to
# what any Python 3 can read.
if sys.version_info < (3, 10):
    sys.exit("auto-team: %s is Python %d.%d.%d, and the team's commands need 3.10 or later" % ((sys.executable,) + tuple(sys.version_info[:3])))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from autoteam.cli import main  # noqa: E402

main()
