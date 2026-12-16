"""Run the whole test suite: the Python tests (serve.py helpers plus a live
server) and the client tests (the static JavaScript, through node).

usage:  python test\\run_tests.py [-v]
exits non-zero when anything fails.
"""
import faulthandler
import importlib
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
    print("=" * 72, flush=True)
    print("server: scripts\\serve.py", flush=True)
    print("=" * 72, flush=True)
    loader = unittest.TestLoader()
    # import each test module with a progress line first: if a platform
    # ever hangs during discovery (as the macOS CI jobs did), the last
    # line names the module instead of leaving a silent, dotless run
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    for filename in sorted(os.listdir(HERE)):
        if filename.startswith("test_") and filename.endswith(".py"):
            print("importing %s..." % filename[:-3], flush=True)
            importlib.import_module(filename[:-3])
    suite = loader.discover(HERE, pattern="test_*.py")
    print("discovered %d tests; running..." % suite.countTestCases(),
          flush=True)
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
    # A hung test (e.g. a live-server wait that never completes on some
    # platform) must fail loudly with a stack trace instead of eating the
    # whole CI job silently. The suite normally finishes in ~2 minutes;
    # MYFTP_TEST_WATCHDOG overrides the limit in seconds (CI sets 300).
    try:
        watchdog = int(os.environ.get("MYFTP_TEST_WATCHDOG", "600"))
    except ValueError:
        watchdog = 600
    if watchdog > 0:
        faulthandler.dump_traceback_later(watchdog, exit=True)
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
