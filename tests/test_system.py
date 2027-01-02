"""What autoteam/system promises: both modules offer what the package takes from it, in the same way. Read and not imported, as
each of them runs on one system only."""
import ast
import glob
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def tree(path):
    with open(path, encoding="utf-8") as f:
        return ast.parse(f.read())


def offered(module):
    """A module's names: {name: a function's arguments, as written, or None}."""
    names = {}
    for node in tree(f"{ROOT}/autoteam/system/{module}.py").body:
        if isinstance(node, ast.FunctionDef):
            names[node.name] = ast.unparse(node.args)
        elif isinstance(node, ast.Assign):
            names.update({n.id: None for target in node.targets for n in ast.walk(target) if isinstance(n, ast.Name)})
    return names


def taken():
    """What the package's modules and the scripts beside it import from system."""
    return {a.name for f in glob.glob(f"{ROOT}/autoteam/*.py") + glob.glob(f"{ROOT}/*.py") for node in ast.walk(tree(f))
            if isinstance(node, ast.ImportFrom) and node.module in ("system", "autoteam.system") for a in node.names}


class Names(unittest.TestCase):
    def test_both_systems_offer_what_the_package_takes(self):
        linux, windows, names = offered("linux"), offered("windows"), taken()
        self.assertLessEqual({"run_apart", "control_client"}, names)
        self.assertEqual((names - linux.keys(), names - windows.keys()), (set(), set()))
        shared = linux.keys() & windows.keys()
        self.assertEqual({n: windows[n] for n in shared}, {n: linux[n] for n in shared})


if __name__ == "__main__":
    unittest.main()
