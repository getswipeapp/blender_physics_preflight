# SPDX-License-Identifier: GPL-3.0-or-later
"""Opt-in render of the last saved project, never a save of the current session.
Render in a read-only copy with auto-run disabled. Only the pre-created frame
and the inherited log stream are outputs. No compositor file exports.
"""
import json
import os
import sys
import subprocess
import time

# The script the child Blender runs before rendering. It reads its settings from
# the environment so nothing user-controlled is spliced into code.
_CHILD = r'''
import json, os, shutil, sys, time, traceback
import bpy

out_dir = os.environ["FS_TR_OUT"]
output = os.environ["FS_TR_PNG"]
frame = os.environ.get("FS_TR_FRAME", "")
res = {"stage": "opened", "redirected": []}

def save():
    print("\n<<FAILSAFE_FRAME>>" + json.dumps(res, ensure_ascii=True) +
          "<<END_FRAME>>", flush=True)

try:
    hook = os.environ.get("FS_TR_TEST_HOOK", "")
    sc = bpy.context.scene
    tmp = os.path.join(out_dir, "tmp")
    bpy.context.preferences.filepaths.temporary_directory = tmp + os.sep
    sc.render.filepath = output
    sc.render.use_file_extension = False
    res["redirected"].append("render output")
    if getattr(sc.render, "is_movie_format", False):
        # a single frame can't be written in a movie format
        ims = sc.render.image_settings
        if hasattr(ims, "media_type"):
            ims.media_type = "IMAGE"
        ims.file_format = "PNG"
        res["redirected"].append("movie output written as one PNG frame")
    trees = []
    ct = getattr(sc, "compositing_node_group", None)
    if ct is None and getattr(sc, "use_nodes", False):
        ct = getattr(sc, "node_tree", None)
    if ct is not None:
        trees.append(ct)
    trees.extend(g for g in bpy.data.node_groups if g.bl_idname == "CompositorNodeTree")
    seen = set()
    for t in trees:
        if t.as_pointer() in seen:
            continue
        seen.add(t.as_pointer())
        for n in t.nodes:
            if n.bl_idname != "CompositorNodeOutputFile":
                continue
            n.mute = True
            if not n.mute:
                raise RuntimeError("couldn't isolate a compositor file output")
            res["redirected"].append("File Output '%s' disabled" % n.name)
    # 3. Only now change frame: nothing above wrote outside the throwaway folder.
    if frame:
        sc.frame_set(int(frame))
    res["frame"] = sc.frame_current
    if hook == "crash":
        # Test hook only: die with no result, like a crash. os._exit, not
        # os.abort, so macOS doesn't open a crash-report dialog for a test.
        os._exit(134)
    if hook == "sleep":
        time.sleep(3600)
    res["stage"] = "rendering"
    save()
    t0 = time.perf_counter()
    if "FINISHED" not in bpy.ops.render.render(write_still=False):
        raise RuntimeError("the render did not finish")
    ims = sc.render.image_settings
    ims.file_format = "PNG"
    bpy.data.images["Render Result"].save_render(filepath=output, scene=sc)
    res["seconds"] = round(time.perf_counter() - t0, 3)
    res["stage"] = "rendered"
    try:
        res["addons"] = sorted(bpy.context.preferences.addons.keys())
    except Exception:
        res["addons"] = None
    res["scripts_blocked"] = bool(getattr(bpy.app, "autoexec_fail", False))
    res["written"] = ["frame_.png"]
    res["ok"] = True
except Exception as exc:
    res["ok"] = False
    res["error"] = "%s: %s" % (type(exc).__name__, exc)
    res["trace"] = traceback.format_exc()[-2000:]
save()
'''


def _point_caches(objects):
    for o in objects:
        for md in o.modifiers:
            pc = getattr(md, "point_cache", None)
            if pc is None and getattr(md, "type", "") == "PARTICLE_SYSTEM":
                pc = md.particle_system.point_cache
            if pc is not None:
                yield o, md, pc


def start_test_render(frame=None, timeout=900, binary=None, extra_args=(), keep=False,
                      _test_hook=""):
    """Render a frame of a saved project. Never serialize the live Blender session."""
    import bpy
    from . import protect
    if binary is None:
        binary = bpy.app.binary_path

    # Taken first: the containment check's own probe folder counts too (AUDIT-01
    # round 10: a leftover probe folder was never reported).
    mark0 = list(protect.CLEANUP_LEFT)

    def not_run(msg):
        res = {"status": "not run", "written": [], "redirected": [], "message": msg}
        left = protect.left_since(mark0)
        if left:
            res["cleanup_left"] = left
        return res
    try:
        from . import scene_eval
        protect.check_work_base(scene_eval.session_cache_dirs() +
                                [os.path.dirname(bpy.data.filepath)])
        protect.require(binary, tuple(bpy.app.version[:3]))
    except protect.Refused as exc:
        return not_run("Not run: the test render couldn't be protected from changing "
                       "your project (%s)." % exc.reason)
    except Exception as exc:
        return not_run("Not run: couldn't check working storage (%s)." % exc)
    risky = ["%s: %s" % (o.name, md.name) for o, md, pc in _point_caches(bpy.data.objects)
             if getattr(pc, "use_external", False) and not pc.is_baked]
    if risky:
        return not_run("Not run: unbaked external caches (%s) would be written at "
                       "their own path, which the test render can't redirect "
                       "safely. Bake them or turn off External." % ", ".join(risky))
    touched = scene_eval.snapshot_would_touch_project()
    if touched:
        return not_run("Not run: Blender %s can rewrite unbaked disk-cache files "
                       "in your project (%s). This setup is unsupported. Bake them or turn off Disk Cache."
                       % ("%d.%d" % tuple(bpy.app.version[:2]), ", ".join(touched[:5])))
    # Keep the pending-cache guard even for the saved-file operation.
    blk = scene_eval.eval_block(getattr(bpy.context, "scene", None), active=True)
    if blk:
        return not_run("Not run: %s." % blk)
    if not bpy.data.filepath:
        return not_run("Not run: save your project first. The test renders "
                       "only the last saved project.")
    if list(extra_args) not in ([], ["--factory-startup"]):
        return not_run("Not run: unsupported Blender launch options.")
    try:
        work = protect.new_workdir("testrender")
    except Exception as exc:
        return not_run("Not run: no throwaway folder could be made (%s)." % exc)
    mark = mark0

    def drop(res):
        # From the moment the throwaway folder exists until a running job owns it,
        # every way out removes it, and says what (if anything) had to stay
        # (AUDIT-01 round 9: a failed cache copy left the session copy, the
        # ownership record and read-only cache copies behind).
        if not protect.rmtree_force(work):
            left = [x for x in protect.CLEANUP_LEFT if x not in mark] or [work]
            if isinstance(res, dict):
                res["cleanup_left"] = left
        return res
    try:
        job = _prepare_and_start(bpy, protect, scene_eval, work, frame, timeout,
                                 binary, extra_args, keep, _test_hook,
                                 not_run, drop)
        if not isinstance(job, dict):
            job.mark0 = mark0
        return job
    except BaseException:
        drop(None)
        raise


def _prepare_and_start(bpy, protect, scene_eval, work, frame, timeout, binary,
                       extra_args, keep, _test_hook, not_run, drop):
    from . import protected_scan
    out_dir = os.path.join(work, "out")
    src = os.path.abspath(bpy.data.filepath)
    project = protected_scan.Project(work, src)
    try:
        protect.overlap_check([src] + list(scene_eval.session_cache_dirs()), [work])
        protected_scan._build(project, src, binary, protected_scan.INSPECT_TIMEOUT,
                              None)
        copied = sum(len(files) for files in project.tree_sigs.values())
        tmp = os.path.join(out_dir, "tmp")
        protect.held_makedirs(tmp)
        png = os.path.join(out_dir, "frame_.png")
        protect.held_write(png, b"", mutable=True)
        env = dict(os.environ, TMPDIR=tmp, TEMP=tmp, TMP=tmp, FS_TR_OUT=out_dir,
                   FS_TR_PNG=png, FS_TR_TEST_HOOK=_test_hook,
                   FS_TR_FRAME=str(int(frame if frame is not None
                                       else bpy.context.scene.frame_current)))
        cmd = [binary, "-b"] + list(extra_args) + ["-Y", project.mirror_top,
                                                   "--python-expr", _CHILD]
        protect.verify_tree(work)
        if project.changed():
            raise protect.Refused("the saved project changed during preparation")
        addons = sorted(bpy.context.preferences.addons.keys())
        job = TestRenderJob(cmd, env, work, png, timeout, keep, copied, addons=addons)
        job.project = project
        return job
    except Exception as exc:
        return drop(not_run("Not run: the saved project couldn't be protected (%s)." % exc))


_ACTIVE = set()


def stop_all():
    """Stop every running test render and clean up after it; returns the
    results (each names any throwaway files that had to stay)."""
    out = []
    for job in list(_ACTIVE):
        try:
            out.append(job.cancel())
        except Exception as exc:
            out.append({"cleanup_left": ["%s (stopping failed: %s)" % (job.work, exc)]})
    return out


def _at_exit():
    for res in stop_all():
        left = (res or {}).get("cleanup_left")
        if left:
            sys.stderr.write("Failsafe: warning: throwaway files were left in place "
                             "because they could not be removed safely: %s\n"
                             % "; ".join(left[:5]))


import atexit as _atexit  # noqa: E402
_atexit.register(_at_exit)


class TestRenderJob:
    """A running test render. ``poll()`` returns None while it runs, then the
    result dict; ``cancel()`` stops it. Output goes to a file, so a chatty child
    can never block on a full pipe."""

    def __init__(self, cmd, env, work, result, timeout, keep, copied, addons=None):
        from . import protect
        self.work, self.result, self.timeout = work, result, timeout
        self.keep, self.copied = keep, copied
        self.addons = addons
        self.log_path = os.path.join(work, "child.log")
        self.t0 = time.perf_counter()
        # AUDIT-01: contained; it may write only inside ``work``.
        self.proc = protect.Process(cmd, [work], env=env, cwd=work,
                                    log_path=self.log_path, spec={"outputs": [result]})
        self._done = None
        _ACTIVE.add(self)

    def elapsed(self):
        return time.perf_counter() - self.t0

    def cancel(self):
        """Stop the job and return its complete result, exactly once. A child
        that had already exited (Esc pressed before the next poll) gives its own
        result (AUDIT-01 round 10: this returned None and nothing was cleaned)."""
        if self._done is None:
            if self.proc.poll() is None:
                self.proc.kill()
                try:
                    self.proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    return {"status": "unverified", "message": "The child did not stop in time.",
                            "cleanup_left": [self.work]}
                self._done = self._finish(stopped="cancelled")
            else:
                self._done = self._finish()
        return self._done

    def poll(self):
        if self._done is not None:
            return self._done
        if self.proc.poll() is None:
            if self.elapsed() > self.timeout:
                self.proc.kill()
                try:
                    self.proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    return {"status": "unverified", "message": "The child did not stop in time.",
                            "cleanup_left": [self.work]}
                self._done = self._finish(stopped="timed out")
            return self._done
        self._done = self._finish()
        return self._done

    def wait(self):
        while True:
            result = self.poll()
            if result is not None:
                return result
            time.sleep(0.1)

    def _finish(self, stopped=None):
        _ACTIVE.discard(self)
        self.proc.poll()
        rc = self.proc.returncode
        wall = round(self.elapsed(), 3)
        from . import protect
        log, res = b"", {}
        try:
            protect.verify_tree(self.work)
            with open(self.log_path, "rb") as fh:
                log = fh.read()
            start, marker, payload = log.rpartition(b"<<FAILSAFE_FRAME>>")
            if marker and b"<<END_FRAME>>" in payload:
                res = json.loads(payload.partition(b"<<END_FRAME>>")[0])
            if res.get("ok"):
                if rc or self.project.changed():
                    raise OSError("the project changed or the child failed")
                with open(self.result, "rb") as fh:
                    if fh.read(8) != b"\x89PNG\r\n\x1a\n":
                        raise OSError("the test did not produce a PNG frame")
        except Exception as exc:
            res = {"error": str(exc)}
        tail = log.decode("utf-8", "replace").strip().splitlines()[-12:]
        redirected = ["the scene (a copy in a throwaway folder; disk caches resolve "
                      "there)"] + res.get("redirected", [])
        if self.copied:
            redirected.append("%d baked cache file(s) copied for reading" % self.copied)
        out = {"written": res.get("written", []), "redirected": redirected,
               "frame": res.get("frame"), "seconds": res.get("seconds"),
               "wall_seconds": wall, "returncode": None if stopped else rc,
               "log": tail}
        if stopped == "timed out":
            out["status"] = "timed out"
            out["message"] = ("The test render didn't finish within %d s and was "
                              "stopped." % self.timeout)
        elif stopped == "cancelled":
            out["status"] = "cancelled"
            out["message"] = "The test render was cancelled."
        elif res.get("stage") == "rendered" and res.get("ok") and \
                self._missing_addons(res):
            missing = self._missing_addons(res)
            out["status"] = "unverified"
            out["message"] = ("Frame %s rendered in %.1f s, but these enabled add-ons "
                              "didn't load in the protected test render: %s. A frame "
                              "that depends on them may differ." % (
                                  res.get("frame"), res.get("seconds") or 0,
                                  ", ".join(missing[:6])))
        elif res.get("stage") == "rendered" and res.get("ok"):
            out["status"] = "passed"
            out["scripts_blocked"] = bool(res.get("scripts_blocked"))
            out["message"] = "Frame %s rendered in %.1f s.%s" % (
                res.get("frame"), res.get("seconds") or 0,
                " The file's own Python (scripts, Python drivers) was not run, so "
                "a frame that depends on it may differ." if res.get("scripts_blocked")
                else "")
        elif res.get("stage") in (None, "opened", "rendering") and \
                not res.get("error"):
            out["status"] = "crashed"
            out["message"] = ("Blender stopped during the test render (exit code %s) "
                              "without finishing the frame." % rc)
        else:
            out["status"] = "failed"
            out["message"] = "The test render failed: %s" % (
                res.get("error") or "no result")
        from . import protect
        mark = getattr(self, "mark0", None)
        if mark is None:
            mark = list(protect.CLEANUP_LEFT)
        if out["status"] == "passed":
            out["message"] += " Tested the saved project only. Unsaved edits and compositor file exports were excluded."
        if self.keep:
            out["folder"] = self.work
            protect.release_work(self.work)
        elif not protect.rmtree_force(self.work):
            out["cleanup_left"] = protect.left_since(mark) or [self.work]
        left = protect.left_since(mark)
        if left and not out.get("cleanup_left"):
            out["cleanup_left"] = left       # e.g. the containment probe's folder
        return out

    def _missing_addons(self, res):
        """Enabled add-ons of the user's session that the child didn't have; a
        child that couldn't list its own counts as missing all of them."""
        if not self.addons:
            return []
        got = res.get("addons")
        if not isinstance(got, list):
            return list(self.addons)
        return [a for a in self.addons if a not in got]


def run_test_render(frame=None, timeout=900, binary=None, extra_args=(), keep=False,
                    _test_hook=""):
    """Start a test render and wait for it; see start_test_render."""
    job = start_test_render(frame, timeout, binary, extra_args, keep, _test_hook)
    return job if isinstance(job, dict) else job.wait()


def user_message(result, scene=None):
    """The text the user sees for a test-render result: its message, the
    render-time estimate, and (never hidden) any throwaway files that had to be
    left in place because they couldn't be removed safely (AUDIT-01: the result
    records them; the panel and the status bar must say so too)."""
    text = result.get("message") or ""
    extra = estimate_line(result, scene) if scene is not None else ""
    if extra:
        text += " " + extra
    left = result.get("cleanup_left")
    if left:
        text += (" Warning: throwaway files were left in place because they could "
                 "not be removed safely: %s" % "; ".join(left[:5]))
        if len(left) > 5:
            text += " (and %d more)" % (len(left) - 5)
        text += "."
    return text


def estimate_line(result, scene):
    """The render-time extrapolation from one measured frame (RPF-18), or ''."""
    if result.get("status") != "passed" or not result.get("seconds"):
        return ""
    n = len(range(scene.frame_start, scene.frame_end + 1, max(1, scene.frame_step)))
    total = result["seconds"] * n
    h, rem = divmod(int(round(total)), 3600)
    m, sec = divmod(rem, 60)
    return ("One frame took %.1f s on this machine; %d frames would take about "
            "%dh %02dm %02ds if every frame were like it (frames differ, so this is "
            "a rough guide)." % (result["seconds"], n, h, m, sec))
