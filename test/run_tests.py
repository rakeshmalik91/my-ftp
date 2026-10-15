"""Run the whole test suite: the Python tests (serve.py helpers plus a live
server) and the client tests (the static JavaScript, through node).

usage:  python test\\run_tests.py [-v]
exits non-zero when anything fails.
"""
import os
import re
import shutil
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
CLIENT_TESTS = os.path.join(HERE, "client")

# One hanging client test must not hold the whole run hostage, and it must not
# be passed off as a success either: a timeout is a failure.
NODE_TIMEOUT = 180

# every client test announces its assertions this way
OK_LINE = re.compile(r"^ok \d+")


def run_python_tests(verbose):
    print("=" * 72)
    print("server: scripts\\serve.py")
    print("=" * 72)
    loader = unittest.TestLoader()
    suite = loader.discover(HERE, pattern="test_*.py")
    result = unittest.TextTestRunner(verbosity=2 if verbose else 1).run(suite)
    print("python: %d tests, %d failures, %d errors"
          % (result.testsRun, len(result.failures), len(result.errors)))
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
    names = sorted(f for f in os.listdir(CLIENT_TESTS)
                   if f.endswith(".test.js"))
    if not names:
        print("client: no *.test.js files found")
        return False
    ok = True
    assertions = 0
    for name in names:
        print("-- %s" % name)
        try:
            proc = subprocess.run(["node", os.path.join(CLIENT_TESTS, name)],
                                  capture_output=True, text=True,
                                  timeout=NODE_TIMEOUT)
        except subprocess.TimeoutExpired:
            print("TIMED OUT after %ds - treated as a failure" % NODE_TIMEOUT)
            ok = False
            continue
        except OSError as exc:
            print("could not run node: %s" % exc)
            ok = False
            continue
        out = (proc.stdout or "").strip()
        printed = 0
        if out:
            shown = []
            for line in out.splitlines():
                shown.append(line)
                if OK_LINE.match(line):
                    printed += 1
            print("\n".join(shown))
        if proc.returncode != 0:
            ok = False
            if proc.stderr:
                print(proc.stderr.strip())
            print("FAILED (exit %d)" % proc.returncode)
        else:
            print("client: %s - %d assertions passed" % (name, printed))
            assertions += printed
    print()
    print("client: %d assertions passed across %d files"
          % (assertions, len(names)))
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
