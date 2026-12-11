"""R53: run the REAL gate CLI (tests/gate_check.py) in a separate Python process under
a NON-UTF-8 locale encoding, for the locale-independence regressions in BOTH test
layers (tests/run_tests.py and certification/ci/win_acceptance.py).

The child is ``sys.executable -I`` (Blender's bundled Python inside Blender; any
Python 3 outside it). ``-I`` ignores every PYTHON* variable, so a runner's
PYTHONUTF8=1 cannot switch the child into UTF-8 mode. The locale encoding then comes
from the OS:
  * POSIX: the first of ``_POSIX_LOCALES`` the child actually reports as non-UTF-8
    (set through LC_ALL / LANG);
  * Windows: the process ANSI code page (cp1252 on the CI runners); no variable
    changes it.
``child_locale_encoding()`` reports what the child really used, so a regression can
REQUIRE a non-UTF-8 encoding as a precondition rather than assume it."""
import os
import subprocess
import sys
import tempfile

GATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gate_check.py")
_POSIX_LOCALES = ("en_US.ISO8859-1", "en_US.ISO-8859-1", "de_DE.ISO8859-1",
                  "fr_FR.ISO8859-1", "en_US.ISO8859-15", "C.ISO-8859-1")
_ENC_PROBE = "import locale; print(locale.getpreferredencoding(False))"
_env_cache = []


def _base_env():
    env = dict(os.environ)
    for k in ("PYTHONUTF8", "PYTHONIOENCODING"):
        env.pop(k, None)
    return env


def _probe(env):
    p = subprocess.run([sys.executable, "-I", "-c", _ENC_PROBE], env=env,
                       capture_output=True, timeout=60)
    return p.stdout.decode("ascii", "replace").strip()


def _is_utf8(enc):
    return enc.lower().replace("-", "").replace("_", "") in ("utf8", "")


def non_utf8_env():
    """(env, encoding): an environment whose child Python uses a NON-UTF-8 locale
    encoding, or the best available (the caller checks ``encoding``)."""
    if _env_cache:
        return _env_cache[0]
    env = _base_env()
    best = (env, _probe(env))
    if os.name != "nt" and _is_utf8(best[1]):
        for loc in _POSIX_LOCALES:
            e = dict(env, LC_ALL=loc, LANG=loc)
            enc = _probe(e)
            if not _is_utf8(enc):
                best = (e, enc)
                break
    _env_cache.append(best)
    return best


def child_locale_encoding():
    return non_utf8_env()[1]


def locale_is_non_utf8():
    return not _is_utf8(child_locale_encoding())


def run_gate(log_bytes, *args):
    """Write ``log_bytes`` to a temp file and run the gate CLI on it under the
    non-UTF-8 environment. Returns (returncode, stdout_text). The gate writes its
    verdict as UTF-8 (R53-2); stdout is decoded STRICTLY, so a non-UTF-8 verdict
    raises instead of passing unnoticed."""
    env, _enc = non_utf8_env()
    fd, path = tempfile.mkstemp(prefix="r53_", suffix=".log")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(log_bytes)
        p = subprocess.run([sys.executable, "-I", GATE, path] + list(args), env=env,
                           capture_output=True, timeout=120)
        return p.returncode, p.stdout.decode("utf-8", errors="strict")
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


CAPTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "capture_raw.py")


def capture(cmd):
    """R54: run ``cmd`` through the REAL raw-byte capture wrapper (tests/capture_raw.py,
    the same boundary the CI workflow uses). Returns (wrapper_returncode, log_bytes)."""
    fd, path = tempfile.mkstemp(prefix="r54_", suffix=".log")
    os.close(fd)
    try:
        p = subprocess.run([sys.executable, "-I", CAPTURE, "--log", path, "--"]
                           + list(cmd), capture_output=True, timeout=300)
        with open(path, "rb") as fh:
            return p.returncode, fh.read()
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def py_emitter(out=b"", err=b"", rc=0):
    """A Python producer command that writes ``out`` to stdout then ``err`` to stderr
    as RAW BYTES and exits ``rc``."""
    code = ("import sys; o=sys.stdout.buffer; o.write(%r); o.flush(); "
            "e=sys.stderr.buffer; e.write(%r); e.flush(); sys.exit(%d)" % (out, err, rc))
    return [sys.executable, "-I", "-c", code]
