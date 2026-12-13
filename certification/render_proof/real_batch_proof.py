# SPDX-License-Identifier: GPL-3.0-or-later
"""REAL multi-process batch proof (not the fake-runner unit test).

Run as the PARENT under Blender; it spawns actual child Blender processes via
failsafe.batch.run_isolated_batch and proves, end to end:
  * a good .blend is scanned cleanly in its own process (exit 0),
  * a corrupt .blend is an ACTUAL failed worker, isolated as a per-file error,
  * partial recovery: the good file's result survives the bad one,
  * a REAL timeout kills a genuinely hanging child process,
  * (AUTO-05) a real worker with a non-ASCII file name that writes invalid UTF-8
    bytes to stdout is still scanned clean (output decoded as UTF-8, never the locale).

Usage:
  blender -b --factory-startup -P certification/render_proof/real_batch_proof.py
"""
import json
import os
import shutil
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, REPO)
# R53-2: this proof's stdout IS a certification log — explicit UTF-8, locale-independent.
sys.path.insert(0, os.path.join(REPO, "tests"))
import gate_check  # noqa: E402
gate_check.utf8_stdio()

import bpy
from failsafe import batch

BIN = bpy.app.binary_path
print("Parent Blender:", BIN)
print("Blender version:", bpy.app.version_string)

fails = []

# ---- Part 1: real good + corrupt workers, partial recovery ----------------
d = tempfile.mkdtemp(prefix="failsafe_realbatch_")
bpy.ops.wm.read_factory_settings(use_empty=True)
# Render-ready baseline (checks #28-#32): "good" must mean good to render too.
_cam = bpy.data.objects.new("FS_Camera", bpy.data.cameras.new("FS_Camera"))
bpy.context.scene.collection.objects.link(_cam)
bpy.context.scene.camera = _cam
bpy.context.scene.render.filepath = os.path.join(d, "render_out", "frame_")
good = os.path.join(d, "good.blend")
bpy.ops.wm.save_as_mainfile(filepath=good)
with open(os.path.join(d, "corrupt.blend"), "wb") as fh:
    fh.write(b"this is not a blend file" * 50)

print("\n=== REAL batch: good.blend + corrupt.blend (timeout 180s) ===")
agg, txt = batch.run_isolated_batch(
    d, {"format": "json"}, blender_bin=BIN, timeout=180, source_root=REPO)
print(txt)
print("overall_exit =", agg)
data = json.loads(txt)
by = {os.path.basename(f["file"]): f for f in data["files"]}
g, c = by.get("good.blend", {}), by.get("corrupt.blend", {})
if not (g.get("exit") == 0 and "error" not in g):
    fails.append("good.blend not clean: %s" % g)
if "error" not in c:
    fails.append("corrupt.blend not recorded as an error: %s" % c)
if agg != 3:
    fails.append("overall exit should be 3 (error present), got %s" % agg)
print("partial-recovery:", "OK" if not fails else "FAIL",
      "- good scanned, corrupt isolated")

# ---- Part 2: a REAL hanging child, killed at the timeout ------------------
print("\n=== REAL timeout: a child that sleeps 60s, timeout=3s ===")
d2 = tempfile.mkdtemp(prefix="failsafe_realto_")
shutil.copy(good, os.path.join(d2, "hang.blend"))
orig = batch.build_child_argv
try:
    # Spawn a genuinely hanging child (real process) so the timeout path kills a
    # real subprocess, not a simulated one.
    batch.build_child_argv = lambda b, f, **k: [
        b, "-b", "--factory-startup", "--python-expr", "import time; time.sleep(60)"]
    agg2, txt2 = batch.run_isolated_batch(
        d2, {"format": "json"}, blender_bin=BIN, timeout=3, source_root=REPO)
finally:
    batch.build_child_argv = orig
print(txt2)
data2 = json.loads(txt2)
err = (data2["files"][0].get("error") or "") if data2.get("files") else ""
if "timed out" not in err:
    fails.append("real hang not reported as a timeout: %r" % err)
if agg2 != 3:
    fails.append("timeout overall exit should be 3, got %s" % agg2)
print("real-timeout:", "OK" if "timed out" in err else "FAIL", "-", err)

# ---- Part 3 (AUTO-05): REAL worker with non-ASCII + invalid UTF-8 output ----
# The parent used to decode worker output with text=True (strict, interpreter
# codec): an invalid byte in a worker's banner recorded a CLEAN file as "could not
# run Blender". A real child Blender scans a .blend with a non-ASCII name and first
# writes raw invalid bytes to stdout; the file must still come back clean.
print("\n=== REAL AUTO-05: non-ASCII file name + invalid UTF-8 worker output ===")
print("Parent Python utf8_mode =", sys.flags.utf8_mode)
d3 = tempfile.mkdtemp(prefix="failsafe_realenc_")
uname = "\u3041\u65e5\u672c_\u00e9.blend"
shutil.copy(good, os.path.join(d3, uname))
_orig3 = batch.build_child_argv


def _noisy_argv(b, f, **k):
    argv = _orig3(b, f, **k)
    i = argv.index("--python-expr")
    argv[i + 1] = ("import sys as _s3\n"
                   "_s3.stdout.buffer.write(b'worker noise \\xff\\x81\\x9d before the report\\n')\n"
                   "_s3.stdout.flush()\n" + argv[i + 1])
    return argv


try:
    batch.build_child_argv = _noisy_argv
    agg3, txt3 = batch.run_isolated_batch(
        d3, {"format": "json"}, blender_bin=BIN, timeout=180, source_root=REPO)
finally:
    batch.build_child_argv = _orig3
print(txt3)
data3 = json.loads(txt3)
f3 = data3["files"][0] if data3.get("files") else {}
enc_ok = (agg3 == 0 and f3.get("exit") == 0 and "error" not in f3
          and os.path.basename(f3.get("file", "")) == uname)
if not enc_ok:
    fails.append("AUTO-05: real worker with non-ASCII name + invalid output bytes "
                 "not clean: agg=%s %s" % (agg3, f3))
print("real-encoding:", "OK" if enc_ok else "FAIL",
      "- non-ASCII name + invalid worker bytes scanned clean")

print("\n" + "=" * 60)
if fails:
    print("REAL BATCH PROOF: FAILED")
    for f in fails:
        print("  -", f)
    sys.exit(1)
print("REAL BATCH PROOF: ALL CHECKS PASSED (real subprocesses)")
sys.exit(0)
