# SPDX-License-Identifier: GPL-3.0-or-later
"""RPF-17: the opt-in isolated test render.

Renders ONE frame of a saved .blend in a separate Blender process, to catch what a
read-only scan can't: runtime failures (a crash, an engine error, an add-on or
driver that breaks during the render) and the real time a frame takes.

It is opt-in only: no scan, check or render handler ever starts it. Isolation:

  * the child never opens the user's .blend: it opens a copy of the session
    written into a throwaway folder (see start_test_render for why);
  * before rendering it points the render output, every compositor File Output
    node and Blender's temporary directory at a throwaway folder;
  * disk caches resolve next to the copy, so an unbaked cache written while the
    frame is simulated lands in the throwaway folder; baked cache files are copied
    there to be read; unbaked fluid domains get a throwaway cache directory. An
    unbaked cache with an External path can't be redirected safely, so the test
    render doesn't run at all;
  * the child is crash-isolated and killed after ``timeout`` seconds.

AUDIT-01: the child runs CONTAINED (failsafe/protect.py): the operating system
lets it write only inside its throwaway folder, so nothing it opens, links or
simulates can change the project, whatever the cache settings. Where that can't
be set up, the test render doesn't run ("not run", with the reason). The session
copy itself is checked: if writing it changed any of the project's cache files,
nothing more is run.

The file's own Python never runs (SEC-01): the child is started with -Y, whatever
the user's auto-run preference. A frame that depends on a Python driver or a
registered script may therefore differ from a real render; the result says when
Blender blocked any. Add-ons the user has installed still load where the
containment lets the child read them; when an enabled add-on doesn't load (on
Windows the containment can't read the user's settings folder), the result is
"unverified", naming the add-ons.
"""
import json
import os
import sys
import shutil
import subprocess
import tempfile
import time

# The script the child Blender runs before rendering. It reads its settings from
# the environment so nothing user-controlled is spliced into code.
_CHILD = r'''
import json, os, shutil, sys, time, traceback
import bpy

out_dir = os.environ["FS_TR_OUT"]
res_path = os.environ["FS_TR_RESULT"]
frame = os.environ.get("FS_TR_FRAME", "")
res = {"stage": "opened", "redirected": []}

def save():
    with open(res_path, "w", encoding="utf-8") as fh:
        json.dump(res, fh)

try:
    hook = os.environ.get("FS_TR_TEST_HOOK", "")
    sc = bpy.context.scene
    tmp = os.path.join(out_dir, "tmp")
    os.makedirs(tmp, exist_ok=True)
    bpy.context.preferences.filepaths.temporary_directory = tmp + os.sep
    sc.render.filepath = os.path.join(out_dir, "frame_")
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
            d = os.path.join(out_dir, "file_output", n.name)
            for attr in ("base_path", "directory"):
                if hasattr(n, attr):
                    setattr(n, attr, d + os.sep)
                    res["redirected"].append("File Output '%s'" % n.name)
                    break
    for o in bpy.data.objects:
        for md in o.modifiers:
            ds = getattr(md, "domain_settings", None)
            if ds is not None and getattr(md, "fluid_type", "") == "DOMAIN":
                done = any(getattr(ds, a, False) for a in (
                    "has_cache_baked_data", "has_cache_baked_noise",
                    "has_cache_baked_mesh", "has_cache_baked_particles",
                    "has_cache_baked_guides", "has_cache_baked_any"))
                if not done:
                    ds.cache_directory = os.path.join(out_dir, "fluid", o.name)
                    res["redirected"].append("fluid cache '%s'" % o.name)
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
    bpy.ops.render.render(write_still=True)
    res["seconds"] = round(time.perf_counter() - t0, 3)
    res["stage"] = "rendered"
    try:
        res["addons"] = sorted(bpy.context.preferences.addons.keys())
    except Exception:
        res["addons"] = None
    res["scripts_blocked"] = bool(getattr(bpy.app, "autoexec_fail", False))
    written = []
    for root, _dirs, files in os.walk(out_dir):
        for f in files:
            p = os.path.join(root, f)
            if not p.startswith(tmp) and os.path.getsize(p) > 0:
                written.append(os.path.relpath(p, out_dir))
    res["written"] = sorted(written)
    res["ok"] = any(w.startswith("frame_") for w in written)
    if not res["ok"]:
        res["error"] = "the render produced no output frame"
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
                      _test_hook="", _allow_scripts=False):
    """Start rendering one frame of the CURRENT session in a separate Blender.
    Returns a TestRenderJob, or a result dict when it doesn't start ("not run").

    The session is written as a copy into a throwaway folder with Blender's own
    save in copy mode (relative paths remapped so they still find the original
    assets; the session and its .blend are unchanged). Only that copy is opened:
    opening the original .blend in a second Blender deletes the frames of an
    unbaked disk cache after the current one. On a Blender where the copy itself
    would rewrite unbaked disk-cache files (5.2.3; see
    scene_eval.SAVE_COPY_SAFE) the test render doesn't run. Baked disk caches are
    copied next to the copy so they are read.

    Returns a dict: ``status`` is "passed", "failed", "crashed", "timed out" or
    "not run"; ``seconds`` the render time of the frame (when it rendered);
    ``message`` a sentence for the user; ``written`` what the render wrote (inside
    the throwaway folder); ``redirected`` what was pointed away from the project;
    ``log`` the last lines Blender printed. The throwaway folder is removed unless
    ``keep`` (then ``folder`` names it)."""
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
        protect.require(binary, tuple(bpy.app.version[:3]))
    except protect.Refused as exc:
        return not_run("Not run: the test render couldn't be protected from changing "
                       "your project (%s)." % exc.reason)
    risky = ["%s: %s" % (o.name, md.name) for o, md, pc in _point_caches(bpy.data.objects)
             if getattr(pc, "use_external", False) and not pc.is_baked]
    if risky:
        return not_run("Not run: unbaked external caches (%s) would be written at "
                       "their own path, which the test render can't redirect "
                       "safely. Bake them or turn off External." % ", ".join(risky))
    from . import scene_eval
    touched = scene_eval.snapshot_would_touch_project()
    if touched:
        return {"status": "not run", "written": [], "redirected": [],
                "message": "Not run: copying the scene would make Blender %s rewrite "
                           "unbaked disk-cache files in your project (%s). Bake them or "
                           "turn off Disk Cache, then test again." % (
                               "%d.%d" % tuple(bpy.app.version[:2]),
                               ", ".join(touched[:5]))}
    # The same rule as the isolated evaluation (AUDIT-01 round 9): in a background
    # session an edit may still be pending, and writing the session copy then makes
    # Blender rewrite the current frame of an unbaked disk cache in the project.
    # Only the interactive app is known to have none pending.
    blk = scene_eval.eval_block(getattr(bpy.context, "scene", None), active=True)
    if blk:
        return not_run("Not run: %s." % blk)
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
                                 _allow_scripts, not_run, drop)
        if not isinstance(job, dict):
            job.mark0 = mark0
        return job
    except BaseException:
        drop(None)
        raise


def _prepare_and_start(bpy, protect, scene_eval, work, frame, timeout, binary,
                       extra_args, keep, _test_hook, _allow_scripts, not_run, drop):
    out_dir = os.path.join(work, "out")
    src = bpy.data.filepath
    base = os.path.splitext(os.path.basename(src))[0] if src else "untitled"
    copy_path = os.path.join(work, base + ".blend")
    try:
        protect.held_makedirs(out_dir)
        dirs = scene_eval.session_cache_dirs()
        # The session's cache folders too (AUDIT-01 round 10): the copy may not
        # be written in, or over, any of them.
        protect.overlap_check(([src] if src else []) + list(dirs), [work])
        before = scene_eval.cache_state(dirs)
        # The same copy PHYS-04a uses: Blender's own save in copy mode, with other
        # add-ons' save handlers held back. NOT bpy.data.libraries.write: on 5.2.3
        # it crashes Blender for a scene made with bpy.data.scenes.new, which would
        # take the user's session down (reproduced, project_write_audit_tests).
        # Blender saves by NAME: the throwaway folder must still be the folder
        # made, right before and right after (round 10).
        protect.verify_held(work)
        scene_eval.write_snapshot(copy_path)
        protect.verify_held(work)
        changed = scene_eval.state_changes(before, scene_eval.cache_state(dirs))
    except protect.Refused as exc:
        return drop(not_run("Not run: the test render couldn't be protected from "
                            "changing your project (%s)." % exc.reason))
    except Exception as exc:
        return drop(not_run("Not run: the scene couldn't be copied for the test "
                            "render (%s)." % exc))
    if changed:
        return drop(not_run("Not run: copying the scene changed files in your "
                            "project's caches (%s), so nothing more was run."
                            % ", ".join(changed[:3])))
    copied = 0
    try:
        if src:
            orig_cache = os.path.join(os.path.dirname(src), "blendcache_" + base)
            pref = [("%s_" % (pc.name or o.name).encode("utf-8").hex().upper(),
                     "_%02d." % pc.index)
                    for o, md, pc in _point_caches(bpy.data.objects)
                    if getattr(pc, "use_disk_cache", False) and pc.is_baked]
            if pref and os.path.isdir(orig_cache):
                new_cache = os.path.join(work, "blendcache_" + base)
                protect.held_makedirs(new_cache)
                for f in os.listdir(orig_cache):
                    if any(f.startswith(a) and b in f for a, b in pref):
                        shutil.copy2(os.path.join(orig_cache, f),
                                     os.path.join(new_cache, f))
                        copied += 1
        script = os.path.join(work, "child.py")
        protect.held_write(script, _CHILD.encode("utf-8"))
        tmpd = os.path.join(work, "tmp")
        protect.held_makedirs(tmpd)
        protect.verify_held(work)
    except protect.Refused as exc:
        return drop(not_run("Not run: the test render couldn't be protected from "
                            "changing your project (%s)." % exc.reason))
    except OSError as exc:
        return drop(not_run("Not run: the baked caches couldn't be prepared for the "
                            "test render (%s)." % exc))
    result = os.path.join(work, "result.json")
    env = dict(os.environ)
    env.update({"TMPDIR": tmpd, "TEMP": tmpd, "TMP": tmpd})
    env.update({"FS_TR_OUT": out_dir, "FS_TR_RESULT": result,
                "FS_TR_FRAME": str(int(frame if frame is not None
                                       else bpy.context.scene.frame_current)),
                "FS_TR_TEST_HOOK": _test_hook})
    # SEC-01: a file's own Python never runs. -Y (disable auto-run) comes right
    # before the file, after anything else, so nothing can re-enable it. The -P
    # script below is Failsafe's own and still runs. ``_allow_scripts`` exists only
    # for the regression's positive control, which must show the payload is live:
    # it forces auto-run on (-y), since a contained child may not see the
    # preferences that would turn it on (Windows AppContainer).
    guard = ["-y"] if _allow_scripts else ["-Y"]
    cmd = [binary, "-b"] + list(extra_args) + guard + [copy_path, "-P", script]
    try:
        addons = sorted(bpy.context.preferences.addons.keys())
    except Exception:
        addons = None
    try:
        return TestRenderJob(cmd, env, work, result, timeout, keep, copied,
                             addons=addons)
    except protect.Refused as exc:
        return drop(not_run("Not run: the test render couldn't be protected from "
                            "changing your project (%s)." % exc.reason))


# Running test renders. Each is stopped, and its throwaway folder removed, when
# Blender quits, another file is opened or the add-on is switched off (AUDIT-01
# round 10: quitting left the child running past its time limit and the copy of
# the project behind).
_ACTIVE = set()


def stop_all():
    """Stop every running test render and clean up after it; returns the
    results (each names any throwaway files that had to stay)."""
    out = []
    for job in list(_ACTIVE):
        try:
            out.append(job.cancel())
        except Exception:
            _ACTIVE.discard(job)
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
                                    log_path=self.log_path)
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
                self.proc.wait()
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
                self.proc.wait()
                self._done = self._finish(stopped="timed out")
            return self._done
        self._done = self._finish()
        return self._done

    def wait(self):
        while self.poll() is None:
            time.sleep(0.1)
        return self._done

    def _finish(self, stopped=None):
        _ACTIVE.discard(self)
        self.proc.poll()
        rc = self.proc.returncode
        wall = round(self.elapsed(), 3)
        try:
            with open(self.result, encoding="utf-8") as fh:
                res = json.load(fh)
        except Exception:
            res = {}
        try:
            with open(self.log_path, "rb") as fh:
                log = fh.read()
        except Exception:
            log = b""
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
        if self.keep:
            out["folder"] = self.work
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
                    _test_hook="", _allow_scripts=False):
    """Start a test render and wait for it; see start_test_render."""
    job = start_test_render(frame, timeout, binary, extra_args, keep, _test_hook,
                            _allow_scripts)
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
