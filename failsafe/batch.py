# SPDX-License-Identifier: GPL-3.0-or-later
"""Crash- and hang-isolated batch scanning for render farms / pipelines.

The in-process batch scanner (``cli.run_batch``) opens every ``.blend`` in the
SAME Blender process. That is fast, but a single corrupt or pathological file can
crash or hang the whole process, taking every other file's result down with it.

This module runs each ``.blend`` in its OWN Blender subprocess with a timeout, so:

  * a crash in one file  -> that file is recorded as an error; the batch continues;
  * a hang in one file   -> the subprocess is killed at the timeout and recorded
                            as a timeout; the batch continues;
  * files that scanned cleanly always keep their results (partial-failure safe).

The orchestration (iterate, time out, aggregate, preserve partial results) is kept
separate from the actual subprocess spawn, so it can be tested deterministically
with a fake ``runner`` — see the batch-isolation tests. Everything here is
read-only: each child only opens and reads its file, and the worst per-file exit
code wins for the batch as a whole (a blocking FAIL or an error never hides
behind a clean file).

AUDIT-01: every file is scanned through the protected pipeline
(failsafe/protected_scan.py): Blender only ever opens a COPY, in a Blender the
operating system stops from writing anywhere but its throwaway folder. A file
the pipeline can't protect is recorded as NOT scanned (exit 2, ``refused``),
never opened. The older one-Blender-per-file runner below (``build_child_argv`` /
``subprocess_runner``) opened the original project and is kept only as a seam
for the orchestration tests: ``scan_file_isolated`` has no default runner any
more, so it never opens a project unless a test hands it one.

Modularity: this is the *pipeline* edition's crash isolation. The consumer GUI
never imports it; it's only reached from the headless CLI.
"""
import glob
import json
import os
import subprocess

from . import cli


# Markers so the parent can pull the JSON result out of a child's stdout even when
# Blender prints its own banner / info lines around it.
_MARK_START = "<<FAILSAFE_JSON_START>>"
_MARK_END = "<<FAILSAFE_JSON_END>>"

DEFAULT_TIMEOUT = 300  # seconds per file


def list_blend_files(folder):
    """Every ``.blend`` under ``folder`` (recursive), sorted."""
    return sorted(glob.glob(os.path.join(folder, "**", "*.blend"),
                            recursive=True))


def _child_import_base():
    """Package import path to use inside the child: the installed extension
    package when installed (e.g. ``bl_ext.user_default.failsafe``), else
    ``failsafe`` when running from source."""
    return __package__ or "failsafe"


def build_child_argv(blender_bin, blend_file, strict=False, source_root=None,
                     verify_hashes=False):
    """Command line that scans ONE ``.blend`` in a fresh, isolated Blender and
    prints its JSON result between markers.

    ``source_root`` (running from source / tests) is put on the child's
    ``sys.path`` with ``--factory-startup`` so ``import failsafe`` resolves to our
    source; otherwise the installed extension is imported (the render-farm case).

    ``verify_hashes`` makes the child actually run the on-demand cache-hash
    verification against that file's own baseline and floor its exit code when the
    verification couldn't complete — so ``--batch --verify-hashes`` is honoured
    per file instead of being silently ignored (review B1)."""
    base = _child_import_base()
    strict_py = "True" if strict else "False"
    verify_py = "True" if verify_hashes else "False"
    path_inject = ("import sys; sys.path.insert(0, %r)\n" % source_root
                   if source_root else "")
    expr = (
        "%s"
        "import json\n"
        "import bpy\n"
        "from %s import engine as _e, report as _r, cli as _c, "
        "cache_inspect as _ci, cachehash as _ch\n"
        "_verify = %s\n"
        "_hr = _ch.build_report(list(bpy.data.scenes)) if _verify else None\n"
        "_res = _e.run_all(bpy.context, hash_verify=_hr)\n"
        "try:\n"
        "    _entries = _ci.enumerate_caches(bpy.context.scene)\n"
        "    _cok = True\n"
        "except Exception:\n"
        "    _entries = []\n"
        "    _cok = False\n"
        "_code = _c.aggregate_exit([_c.verdict_exit_code(_res, %s), "
        "_c.verify_floor(_hr, _verify)])\n"
        "_data = json.loads(_r.build_json_report(_res, entries=_entries, cache_ok=_cok))\n"
        "_data['exit'] = _code\n"
        "print(%r + json.dumps(_data) + %r)\n"
        % (path_inject, base, verify_py, strict_py, _MARK_START, _MARK_END)
    )
    # SEC-01: ``-Y`` (--disable-autoexec) BEFORE the file, so Blender never runs
    # the scanned file's registered text blocks or Python drivers, even when the
    # user's preferences turn "Auto Run Python Scripts" on. Scanning is
    # read-only and never needs them.
    argv = [blender_bin, "-b", "-Y", blend_file]
    if source_root:
        argv.append("--factory-startup")
    argv += ["--python-expr", expr]
    return argv


def decode_child_output(raw):
    """Decode a worker's captured stdout/stderr bytes as UTF-8, independent of the
    machine's locale (AUTO-05).

    Blender writes UTF-8 (its paths and its embedded Python's UTF-8 mode) on every
    platform. Decoding with the OS locale codec instead (``text=True``) turned a
    worker's non-ASCII output into mojibake, or — for bytes the locale codec cannot
    map (e.g. cp1252 0x81/0x8D/0x8F/0x90/0x9D, or any non-ASCII byte under a C/POSIX
    locale) — raised UnicodeDecodeError, which recorded a CLEAN file as "could not
    run Blender". Invalid UTF-8 is replaced (U+FFFD) here because banner/diagnostic
    text is informational only; the RESULT payload is validated strictly by
    ``_extract_json`` (ASCII-only), so a replacement can never certify a result."""
    if raw is None:
        return ""
    if isinstance(raw, str):
        return raw
    return bytes(raw).decode("utf-8", errors="replace")


def subprocess_runner(argv, timeout):
    """Real runner: run the child, return ``(returncode, stdout, stderr)`` as text
    decoded as UTF-8 (never the locale codec — AUTO-05).

    Raises ``subprocess.TimeoutExpired`` (the process is killed) if it runs longer
    than ``timeout`` seconds."""
    proc = subprocess.run(argv, capture_output=True, timeout=timeout)
    return (proc.returncode, decode_child_output(proc.stdout),
            decode_child_output(proc.stderr))


def _extract_json(stdout):
    """Pull the marker-delimited JSON object out of a child's stdout, or None.

    The child serialises with ``json.dumps`` (``ensure_ascii`` default), so a
    genuine payload is pure ASCII. Any non-ASCII character between the markers —
    including a U+FFFD left by decoding invalid bytes — means the payload is not
    what the child wrote, so it is rejected (None -> recorded as an error, never a
    pass). A payload that is valid JSON but not an object is rejected too."""
    if not stdout:
        return None
    i = stdout.find(_MARK_START)
    if i == -1:
        return None
    j = stdout.find(_MARK_END, i + len(_MARK_START))
    if j == -1:
        return None
    payload = stdout[i + len(_MARK_START):j]
    if any(ord(ch) > 0x7F for ch in payload):
        return None
    try:
        data = json.loads(payload)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def scan_file_isolated(blend_file, blender_bin, timeout=DEFAULT_TIMEOUT,
                       strict=False, source_root=None, runner=None,
                       verify_hashes=False):
    """Scan one ``.blend`` in its own subprocess. Returns a per-file dict that is
    always defined — a crash, a hang, or an unreadable file become a recorded
    error (exit 3), never a silent pass and never an exception that aborts the
    batch."""
    if runner is None:
        # AUDIT-01: this runner opened the ORIGINAL project; only tests use it.
        return {"file": blend_file, "exit": cli.EXIT_USAGE,
                "error": "unprotected scanning was removed (AUDIT-01)"}
    argv = build_child_argv(blender_bin, blend_file, strict=strict,
                            source_root=source_root,
                            verify_hashes=verify_hashes)
    try:
        rc, out, err = runner(argv, timeout)
    except subprocess.TimeoutExpired:
        return {"file": blend_file, "exit": cli.EXIT_USAGE,
                "error": "timed out after %ss — subprocess killed "
                         "(isolated, so the batch continues)" % timeout}
    except Exception as exc:  # could not even launch Blender on this file
        return {"file": blend_file, "exit": cli.EXIT_USAGE,
                "error": "could not run Blender on this file: %s" % exc}

    if rc != 0:
        # A nonzero exit means the worker crashed or aborted. Do NOT trust a
        # report it may have printed just before dying — a child can print clean
        # JSON and then segfault. Record an error, never a pass. (R19)
        tail = (err or out or "").strip().splitlines()
        detail = tail[-1] if tail else "exit code %s" % rc
        return {"file": blend_file, "exit": cli.EXIT_USAGE,
                "error": "worker exited abnormally (rc=%s): %s" % (rc, detail)}

    data = _extract_json(out)
    if data is None:
        # Exited 0 but produced no parseable report. Treat as an error for this
        # file — never as a pass.
        tail = (err or out or "").strip().splitlines()
        detail = tail[-1] if tail else "no report produced (rc=%s)" % rc
        return {"file": blend_file, "exit": cli.EXIT_USAGE,
                "error": "scan produced no result (%s)" % detail}

    code = data.get("exit", cli.EXIT_USAGE)
    # Preserve the actionable per-check findings (incl. exact missing frames) so a
    # farm integration keeps them, not just the summary counts. (R25)
    findings = [c for c in (data.get("checks") or [])
                if c.get("status") not in ("PASS", "NOT APPLICABLE")]
    return {"file": blend_file, "exit": code,
            "overall": data.get("overall"),
            "summary": data.get("summary"),
            "findings": findings,
            "cache_disk_usage": data.get("cache_disk_usage")}


def scan_file_protected(blend_file, opts, timeout=DEFAULT_TIMEOUT, scan=None):
    """Scan one ``.blend`` as a protected copy (AUDIT-01). Always returns a
    per-file dict: refused -> exit 2 ``not scanned``; a crash, hang or missing
    result -> exit 3 error; never a silent pass."""
    from . import protected_scan
    args = ["--json"]
    if opts.get("strict"):
        args.append("--strict")
    if opts.get("verify_hashes"):
        args.append("--verify-hashes")
    from . import protect
    mark = list(protect.CLEANUP_LEFT)
    try:
        o = (scan or protected_scan.scan)(blend_file, args, timeout=timeout)
    except Exception as exc:
        left = [x for x in protect.CLEANUP_LEFT if x not in mark]
        return dict({"file": blend_file, "exit": cli.EXIT_USAGE,
                     "error": "could not scan this file: %s" % exc},
                    **({"cleanup_left": left} if left else {}))
    # What a cleanup had to leave is reported with EVERY kind of result, not only
    # a completed scan (AUDIT-01 round 9).
    left = (getattr(o, "extra", None) or {}).get("cleanup_left")
    tail = {"cleanup_left": left} if left else {}
    if o.status == "refused":
        return dict({"file": blend_file, "exit": cli.EXIT_UNVERIFIED,
                     "error": "not scanned: %s" % o.reason, "refused": True}, **tail)
    if o.status != "scanned":
        return dict({"file": blend_file, "exit": cli.EXIT_USAGE, "error": o.reason},
                    **tail)
    try:
        data = json.loads(o.out)
    except ValueError:
        data = None
    if not isinstance(data, dict) or not isinstance(o.exit, int):
        return dict({"file": blend_file, "exit": cli.EXIT_USAGE,
                     "error": "scan produced no result"}, **tail)
    findings = [c for c in (data.get("checks") or [])
                if c.get("status") not in ("PASS", "NOT APPLICABLE")]
    return dict({"file": blend_file, "exit": o.exit,
                 "overall": data.get("overall"),
                 "summary": data.get("summary"),
                 "findings": findings,
                 "cache_disk_usage": data.get("cache_disk_usage"),
                 "protected": True}, **tail)


_EXIT_WORD = {cli.EXIT_CLEAN: "clean", cli.EXIT_BLOCKING: "BLOCKING",
              cli.EXIT_UNVERIFIED: "unverified", cli.EXIT_USAGE: "error"}


def format_batch_report(folder, files_count, per_file, agg, as_json):
    """Render the batch result. Same shape as the in-process scanner's, plus an
    ``isolated`` flag so a reader knows each file ran in its own process."""
    if as_json:
        return json.dumps({"tool": "failsafe", "schema": 1, "batch": True,
                           "isolated": True, "folder": folder,
                           "overall_exit": agg, "files": per_file}, indent=2)
    lines = ["Failsafe batch report (isolated — each file scanned as a protected "
             "copy)",
             "Folder: %s" % folder,
             "Files scanned: %d" % files_count, "=" * 68]
    for pf in per_file:
        if pf.get("refused"):
            lines.append("[NOT SCANNED] %s  (%s)" % (pf["file"], pf["error"]))
        elif "error" in pf:
            lines.append("[error] %s  (%s)" % (pf["file"], pf["error"]))
        else:
            s = pf.get("summary") or {}
            lines.append("[%s] %s  (%dF %dW %dU)"
                         % (_EXIT_WORD.get(pf["exit"], "?"), pf["file"],
                            s.get("FAIL", 0), s.get("WARNING", 0),
                            s.get("UNKNOWN", 0)))
        if pf.get("cleanup_left"):
            lines.append("    warning: throwaway files left in place because they "
                         "could not be removed safely: %s"
                         % "; ".join(pf["cleanup_left"][:5]))
    lines.append("=" * 68)
    lines.append("Overall: %s" % _EXIT_WORD.get(agg, "?"))
    return "\n".join(lines)


def run_isolated_batch(folder, opts, blender_bin=None, timeout=DEFAULT_TIMEOUT,
                       source_root=None, runner=None, scan=None):
    """Scan every ``.blend`` under ``folder``, each in its own Blender subprocess
    with a per-file timeout. Returns ``(aggregate_exit_code, output_string)``.

    Crash/hang/corruption in one file is isolated to that file; every other
    file's result is preserved, and the worst exit code wins overall."""
    if runner is not None and blender_bin is None:
        import bpy
        blender_bin = bpy.app.binary_path
    if not os.path.isdir(folder):
        return cli.EXIT_USAGE, "Failsafe: not a folder: %s\n" % folder

    files = list_blend_files(folder)
    if not files:
        # Scanning zero files is NOT a clean result — an empty or wrong folder
        # must never report success. (R20)
        msg = "Failsafe: no .blend files found in %s\n" % folder
        if opts.get("format") == "json":
            msg = json.dumps({"tool": "failsafe", "schema": 1, "batch": True,
                              "isolated": True, "folder": folder,
                              "overall_exit": cli.EXIT_USAGE, "files": [],
                              "error": "no .blend files found"}, indent=2)
        return cli.EXIT_USAGE, msg

    per_file = []
    codes = []
    for f in files:
        if runner is not None:
            # Orchestration tests only (a fake runner; the real one refuses).
            pf = scan_file_isolated(f, blender_bin, timeout=timeout,
                                    strict=opts.get("strict", False),
                                    source_root=source_root, runner=runner,
                                    verify_hashes=opts.get("verify_hashes", False))
        else:
            pf = scan_file_protected(f, opts, timeout=timeout, scan=scan)
        per_file.append(pf)
        codes.append(pf["exit"])
    agg = cli.aggregate_exit(codes)
    out = format_batch_report(folder, len(files), per_file, agg,
                              opts.get("format") == "json")
    return agg, out
