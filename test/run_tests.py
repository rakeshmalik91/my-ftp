"""Run the whole test suite: the Python tests (serve.py helpers plus a live
server) and the client tests (the static JavaScript, through node).

usage:  python test\run_tests.py [-v]
exits non-zero when anything fails.
"""
import os
import shutil
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
CLIENT_TESTS = os.path.join(HERE, "client")


def run_python_tests(verbose):
    print("=" * 72)
    print("server: scripts\\serve.py")
    print("=" * 72)
    loader = unittest.TestLoader()
    suite = loader.discover(HERE, pattern="test_*.py")
    result = unittest.TextTestRunner(verbosity=2 if verbose else 1).run(suite)
    return result.wasSuccessful()


def run_client_tests():
    if shutil.which("node") is None:
        print("\nclient: node not found - skipped (install node to run the "
              "JavaScript tests)")
        return True
    print()
    print("=" * 72)
    print("client: static\\*.js")
    print("=" * 72)
    ok = True
    names = sorted(f for f in os.listdir(CLIENT_TESTS)
                   if f.endswith(".test.js"))
    for name in names:
        print("-- %s" % name)
        proc = subprocess.run(["node", os.path.join(CLIENT_TESTS, name)],
                              capture_output=True, text=True)
        out = (proc.stdout or "").strip()
        if out:
            print(out)
        if proc.returncode != 0:
            ok = False
            if proc.stderr:
                print(proc.stderr.strip())
    return ok


def main(argv):
    verbose = "-v" in argv or "--verbose" in argv
    python_ok = run_python_tests(verbose)
    client_ok = run_client_tests()
    if python_ok and client_ok:
        print("\nALL TESTS PASSED")
        return 0
    print("\nTESTS FAILED")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
