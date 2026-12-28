import os
import unittest

if os.name != "nt":
    raise unittest.SkipTest("needs Windows; there: python -B -m unittest discover -s tests/windows -t .")
