# SPDX-License-Identifier: GPL-3.0-or-later
"""AUDIT-01: scanning a .blend from the command line without ever letting Blender
touch the project.

``scan(path, ...)`` is the one way the CLI (``--file``) and the batch scanner open
a project. In order, and refusing (the file is "not scanned", exit 2) at the first
step that can't be guaranteed:

1. the platform is supported: a measured Blender version, a measured containment
   (protect.mechanism) and a passing runtime probe on this machine;
2. the **library closure** is read without Blender opening any original: each
   .blend is copied by plain Python into its own throwaway folder and a contained
   Blender opens THE COPY and lists its direct libraries, its caches and this
   Blender's file-path settings (``_INSPECT``). Libraries are followed (relative
   paths only) until no new one appears;
3. every original is on a measured file system and outside Failsafe's throwaway
   folders; the closure is within the size limits;
4. the closure's .blend files, their cache folders and the relative inputs Blender
   evaluates (Alembic/USD, mesh caches) are copied into a **mirror** with the same
   layout (protect.copy_checked / mirror_tree: links dereferenced, each file
   checked before and after it is copied);
5. a contained Blender (``--factory-startup -Y``) opens the mirror's top file and
   runs the normal scan, with every path mapped (location.py); writability and
   free space at the original output folders, which the containment can't
   measure, are answered by this process (the oracle);
6. the originals are compared with what was copied; any change makes the result
   "not scanned" ("the project changed during the scan");
7. close working handles, remove proved entries and report anything left.
"""
import glob
import json
import os
import shutil
import stat
import time

from . import protect

INSPECT_TIMEOUT = 300

def describe(bpy):
    """The same declarative dependency inventory for saved and live files."""
    res = {}
    res["libraries"] = [{"filepath": l.filepath,
                         "parent": bool(getattr(l, "parent", None))}
                        for l in bpy.data.libraries]
    caches, inputs = [], []
    def pcs(md):
        out = []
        pc = getattr(md, "point_cache", None)
        if pc is not None:
            out.append(pc)
        if md.type == "PARTICLE_SYSTEM":
            out.append(md.particle_system.point_cache)
        cs = getattr(md, "canvas_settings", None)
        for s in (getattr(cs, "canvas_surfaces", None) or []):
            if getattr(s, "point_cache", None) is not None:
                out.append(s.point_cache)
        return out
    for o in bpy.data.objects:
        if o.library is not None:
            continue
        for md in o.modifiers:
            for pc in pcs(md):
                # EVERY slot of the cache's list, not only the active one: an
                # inactive slot keeps its own folder and files, and becomes the
                # active one with a click (AUDIT-01 round 9).
                slots = list(getattr(pc, "point_caches", None) or []) or [pc]
                for sl in slots:
                    caches.append({"kind": "point",
                                   "where": "%s: %s" % (o.name, md.name),
                                   "disk": bool(sl.use_disk_cache),
                                   "external": bool(getattr(sl, "use_external",
                                                            False)),
                                   "dir": sl.filepath})
            ds = getattr(md, "domain_settings", None)
            if ds is not None and getattr(md, "fluid_type", "") == "DOMAIN":
                caches.append({"kind": "fluid", "where": "%s: %s" % (o.name, md.name),
                               "dir": ds.cache_directory})
            if md.type == "NODES":
                dirs = [getattr(md, "bake_directory", "")]
                for b in getattr(md, "bakes", []) or []:
                    if getattr(b, "use_custom_path", False):
                        dirs.append(getattr(b, "directory", ""))
                caches.append({"kind": "bake", "where": "%s: %s" % (o.name, md.name),
                               "dirs": [d for d in dirs if d]})
            if md.type == "OCEAN":
                caches.append({"kind": "ocean", "where": "%s: %s" % (o.name, md.name),
                               "dir": md.filepath,
                               "cached": bool(getattr(md, "is_cached", False))})
            if md.type == "MESH_CACHE" and md.filepath:
                inputs.append(md.filepath)
            if md.type == "MULTIRES" and getattr(md, "filepath", ""):
                inputs.append(md.filepath)
    for scene in bpy.data.scenes:
        if scene.library is not None:
            continue
        pc = getattr(getattr(scene, "rigidbody_world", None), "point_cache", None)
        if pc is not None:
            for sl in list(getattr(pc, "point_caches", None) or []) or [pc]:
                caches.append({"kind": "point", "where": scene.name,
                               "disk": bool(sl.use_disk_cache),
                               "external": bool(getattr(sl, "use_external", False)),
                               "dir": sl.filepath})
    for cf in bpy.data.cache_files:
        if cf.library is None and cf.filepath:
            inputs.append(cf.filepath)
            inputs.extend(layer.filepath for layer in getattr(cf, "layers", ())
                          if getattr(layer, "filepath", ""))
    assets = []
    for attr in ("images", "movieclips", "sounds", "fonts", "volumes", "texts"):
        for item in getattr(bpy.data, attr, ()):
            raw = getattr(item, "filepath", "")
            if item.library is None and raw and not getattr(item, "packed_file", None) and (
                    raw.startswith("//") or os.path.isabs(raw)):
                assets.append(raw)
    res["assets"] = assets
    res["caches"] = caches
    res["inputs"] = inputs
    rows = set()
    for name in dir(bpy.types):
        t = getattr(bpy.types, name, None)
        rna = getattr(t, "bl_rna", None)
        if rna is None:
            continue
        try:
            for p in rna.properties:
                if p.type == "STRING" and p.subtype in ("FILE_PATH", "DIR_PATH",
                                                        "FILE_NAME", "BYTE_STRING") \
                        and not p.is_readonly:
                    rows.add("%s.%s" % (name, p.identifier))
        except Exception:
            pass
    res["path_props"] = sorted(rows)
    return res


# Runs in a contained Blender on a COPY of one .blend. Plain Python + bpy; its
# only input is a JSON file named after "--".
_INSPECT = r'''
import json, os, sys, traceback
import bpy
P = json.load(open(sys.argv[sys.argv.index("--") + 1], encoding="utf-8"))
res = {"ok": False}
try:
    r = bpy.ops.wm.open_mainfile(filepath=P["copy"], load_ui=False, use_scripts=False)
    if "FINISHED" not in r:
        raise RuntimeError("could not open (result: %s)" % ", ".join(sorted(r)))
    res["open"] = sorted(r)
    res.update(describe(bpy))
    res["ok"] = True
except Exception as exc:
    res["error"] = "%s: %s" % (type(exc).__name__, exc)
    res["trace"] = traceback.format_exc()[-1500:]
print("\n<<FAILSAFE_INSPECT>>" + json.dumps(res) + "<<END_INSPECT>>", flush=True)
'''

# Runs in a contained Blender that has the MIRROR's top file open. It imports the
# copy of Failsafe in the throwaway folder (the user's add-on folder may be
# unreadable inside the containment), maps every path, and runs the normal CLI.
_WORKER = r'''
import json, sys
P = json.load(open(sys.argv[sys.argv.index("--") + 1], encoding="utf-8"))
sys.path.insert(0, P["code"])
import bpy
from failsafe import location as _l, cli as _c, manifest as _m
_m._CAPTURE = []
_l.set_map(P["mirror_root"], P["original_root"], P["mirror_top"], P["original_top"],
           P["mirrored"], P["facts"], P["mirror_base"])
try:
    _code, _out = _c.run(P["args"], bpy.context)
    _out = _l.display(_out)
except Exception as _exc:
    _code, _out = 3, "Failsafe internal error: %s" % _exc
print("\n<<FAILSAFE_PROTECTED_START>>" + json.dumps({"exit": _code, "out": _out,
        "manifest": _m._CAPTURE[0][0] if len(_m._CAPTURE) == 1 else None,
        "reserved": _m._CAPTURE[0][1] if len(_m._CAPTURE) == 1 else None}) +
      "<<FAILSAFE_PROTECTED_END>>")
sys.stdout.flush()
'''
_START = "<<FAILSAFE_PROTECTED_START>>"
_END = "<<FAILSAFE_PROTECTED_END>>"

# Every writable file-path property Blender exposes, by what it means for a scan.
# The inspect step lists this Blender's own; one that isn't classified here refuses
# (R2: an unknown way for Blender to read or write a file). Measured on 4.2.9,
# 4.5.9, 5.0.1 and 5.2.3 (tests: protect_tests "path table").
PATH_PROPS = {
    # caches and bakes: mirrored when relative, refused when absolute
    "cache": {"PointCache.filepath", "PointCacheItem.filepath",
              "FluidDomainSettings.cache_directory", "NodesModifier.bake_directory",
              "NodesModifierBake.directory", "OceanModifier.filepath"},
    # inputs Blender reads while evaluating: mirrored when relative
    "input": {"CacheFile.filepath", "CacheFileLayer.filepath",
              "MeshCacheModifier.filepath", "Library.filepath",
              "LibraryWeakReference.filepath", "LibraryWeakReference.id_name",
              "MultiresModifier.filepath"},
    # inputs read only for display/render: read at the original (never written)
    "read": {"Image.filepath", "Image.filepath_raw", "ImagePackedFile.filepath",
             "MovieClip.filepath", "Sound.filepath", "VectorFont.filepath",
             "Volume.filepath", "ShaderNodeScript.filepath", "ShaderNodeTexIES.filepath",
             "Text.filepath", "MovieClipProxy.directory", "Brush.icon_filepath",
             "ImageStrip.directory", "MovieStrip.filepath", "SoundStrip.filepath",
             "StripElement.filename", "StripProxy.directory", "StripProxy.filepath",
             "ImageSequence.directory", "MovieSequence.filepath",
             "SoundSequence.filepath", "SequenceElement.filename",
             "SequenceProxy.directory", "SequenceProxy.filepath",
             "SequenceEditor.proxy_dir", "NodeSocketStringFilePath.default_value",
             "NodeTreeInterfaceSocketStringFilePath.default_value",
             "StringAttributeValue.value", "Camera.custom_filepath"},
    # written only by an explicit render/bake/export the scan never runs; the
    # containment refuses such a write anyway
    "output": {"RenderSettings.filepath", "CompositorNodeOutputFile.directory",
               "CompositorNodeOutputFile.file_name", "CompositorNodeOutputFile.base_path",
               "DynamicPaintSurface.image_output_path", "BakeSettings.filepath",
               "CollectionExport.filepath", "NodeOutputFileSlotFile.path",
               "CompositorNodeOutputFileFileSlots.path"},
    # Blender's own UI and preferences, not project data
    "app": {"FileAssetSelectParams.directory", "FileAssetSelectParams.filename",
            "FileBrowserFSMenuEntry.name", "FileBrowserFSMenuEntry.path",
            "FileSelectParams.directory", "FileSelectParams.filename",
            "OperatorFileListElement.name", "PathCompare.path",
            "PreferencesFilePaths.animation_player", "PreferencesFilePaths.font_directory",
            "PreferencesFilePaths.i18n_branches_directory",
            "PreferencesFilePaths.image_editor",
            "PreferencesFilePaths.render_cache_directory",
            "PreferencesFilePaths.render_output_directory",
            "PreferencesFilePaths.sound_directory",
            "PreferencesFilePaths.temporary_directory",
            "PreferencesFilePaths.text_editor",
            "PreferencesFilePaths.texture_cache_directory",
            "PreferencesFilePaths.texture_directory",
            "PreferencesSystem.sequencer_disk_cache_dir",
            "PreferencesFilePaths.script_directory",
            "PreferencesKeymap.active_keyconfig", "PreferencesView.font_path_ui",
            "PreferencesView.font_path_ui_mono", "ScriptDirectory.directory",
            "Theme.filepath", "UserAssetLibrary.path",
            "UserExtensionRepo.custom_directory", "UserExtensionRepo.directory"},
}
_KNOWN_PROPS = frozenset().union(*PATH_PROPS.values())


def unclassified(path_props):
    return sorted(set(path_props) - _KNOWN_PROPS)


class CantOpen(Exception):
    """Blender couldn't open a file of the closure (a corrupt or non-.blend file):
    an error about the file, not about the protection."""


class Project:
    """A mirrored library closure. ``changed()`` compares the originals with what
    was copied; ``cleanup()`` removes the throwaway folder."""

    def __init__(self, work, top):
        self.work = work
        self.top = top
        self.files = []        # originals of the closure's .blend files
        self.caches = []       # original cache folders
        self.inputs = []       # original relative inputs (files)
        # EVERY cache folder the closure names, whether or not it exists now
        # (a missing one is still Blender's: nothing else may take its name).
        # ``caches`` is only what is copied; this is what the export protects.
        self.cache_dests = []
        self.root = None       # common folder of everything above
        self.base = os.path.join(work, "m")
        self.mirror = None     # the root's copy: base padded by the root's depth
        self.mirror_top = None
        self.assets = set()
        self.sigs = {}         # original path -> content signature at copy time
        self.inspected = {}    # original .blend -> SHA-256 of the copy inspected
        self.tree_sigs = {}    # original cache folder -> {rel: signature}
        # Every named cache folder (existing or not) -> its state when first
        # seen: absent, or its identity; and each copied cache's sub-folders. The
        # final comparison checks both (AUDIT-01 round 8: a cache folder created,
        # removed or replaced during the scan went unnoticed).
        self.dir_states = {}
        self.tree_dirs = {}
        self.links = []
        self.bytes = 0
        self.inspections = []

    def mirrored_rel(self):
        out = [os.path.relpath(f, self.root) for f in self.files + self.inputs]
        out += [os.path.relpath(c, self.root) for c in self.caches]
        return out

    def changed(self):
        """A sentence naming what changed in the originals since they were copied,
        or None."""
        for f, s in self.sigs.items():
            try:
                now = protect.content_sig(f)     # re-read and re-hashed
            except OSError:
                return "%s can't be read any more" % f
            if now != s:
                return "%s changed" % f
        for c, before in self.tree_sigs.items():
            now = protect.tree_sigs(c)
            if now != before:
                diff = sorted(set(now) ^ set(before)) or sorted(
                    k for k in now if now[k] != before.get(k))
                return "%s changed (%s)" % (c, ", ".join(diff[:3]))
        for d, before in self.dir_states.items():
            now = dir_state(d)
            if now != before:
                return "%s %s" % (d, _state_change(before, now))
        for c, before in self.tree_dirs.items():
            now = sub_dirs(c)
            if now != before:
                diff = sorted(set(now) ^ set(before)) or sorted(
                    k for k in now if now[k] != before.get(k))
                return "%s changed (folders %s)" % (
                    c, ", ".join(diff[:3]) or "relisted")
        return None

    def cleanup(self):
        return protect.rmtree_force(self.work)


def dir_state(d):
    """('absent',) when nothing is at ``d``; ('unreadable', why) when it can't be
    examined; else what is there and its identity (and, for a link, the identity
    of what it leads to)."""
    try:
        st = os.lstat(d)
    except FileNotFoundError:
        return ("absent",)
    except OSError as exc:
        return ("unreadable", protect._short(exc))
    kind = "dir" if stat.S_ISDIR(st.st_mode) else (
        "link" if protect._is_link(d) else "other")
    tgt = None
    if kind == "link":
        try:
            tgt = _dir_ident(os.stat(d))
        except OSError:
            tgt = "dangling"
    return (kind, _dir_ident(st), tgt)


def _dir_ident(st):
    """A folder's identity for the final comparison: device and inode PLUS its
    change and modification times (and creation time where the OS has one). A
    folder deleted and made again can get the same inode number back; it can't
    get the same change time back (AUDIT-01 round 9). Nothing in a protected scan
    writes to an original folder, so any of these changing is a change."""
    return (protect._ident(st), getattr(st, "st_ctime_ns", None),
            getattr(st, "st_mtime_ns", None), getattr(st, "st_birthtime", None))


def _state_change(before, now):
    if before[0] == "absent":
        return "appeared during the scan"
    if now[0] == "absent":
        return "disappeared during the scan"
    if now[0] == "unreadable":
        return "can't be examined any more (%s)" % now[1]
    return "was replaced during the scan"


def sub_dirs(root):
    """Every folder of ``root``, itself included: relative name -> its identity
    (``_dir_ident``; links followed, as when copied), plus a marker when something
    can't be listed. A sub-folder replaced by another of the same name is a
    change (AUDIT-01 round 9: only the names were compared)."""
    out = {}
    seen = set()

    def err(_e):
        out["<unlistable>"] = None
    try:
        for dp, dns, _fns in os.walk(root, followlinks=True, onerror=err):
            rel = os.path.relpath(dp, root)
            try:
                st = os.stat(dp)
            except OSError:
                out[rel + "<unreadable>"] = None
                dns[:] = []
                continue
            out[rel] = _dir_ident(st)
            ident = protect._ident(st)
            if ident in seen:
                dns[:] = []
                continue
            seen.add(ident)
            for n in dns:
                q = os.path.join(dp, n)
                try:
                    out[os.path.relpath(q, root)] = _dir_ident(os.stat(q))
                except OSError:
                    out[os.path.relpath(q, root) + "<unreadable>"] = None
    except OSError:
        out["<unlistable>"] = None
    return out


def _run_inspect(blender, original, work, n, timeout):
    # Made and remembered here, so its cleanup removes it only while it is still
    # this folder (AUDIT-01 round 9: a replacement put at the name survived only
    # by luck before).
    d = protect.make_owned_dir(os.path.join(work, "inspect_%d" % n))
    try:
        # Everything written here goes through the folder held since it was
        # made, never through a link at its name (AUDIT-01 round 10).
        protect.held_makedirs(os.path.join(d, "tmp"))
        cp = os.path.join(d, "copy.blend")
        _sig, sha = protect.copy_checked(original, cp)
        payload = os.path.join(d, "payload.json")
        import inspect
        program = inspect.getsource(describe) + "\n" + _INSPECT
        protect.held_write(payload, json.dumps({"copy": cp}).encode(
            "utf-8"))
        tmp = os.path.join(d, "tmp")
        protect.verify_held(d)
        protect.verify_held(work)
        r = protect.run([blender, "-b", "--factory-startup", "-Y", "--python-expr",
                         program, "--", payload], [d], timeout,
                        env=dict(os.environ, TMPDIR=tmp, TEMP=tmp, TMP=tmp))
        try:
            protect.verify_tree(d)
            if r.rc != 0 or r.timed_out:
                raise ValueError("inspection failed")
            text = r.out.decode("utf-8", "replace")
            start, marker, raw = text.rpartition("<<FAILSAFE_INSPECT>>")
            if not marker or "<<END_INSPECT>>" not in raw:
                raise ValueError("incomplete inspection")
            res = json.loads(raw.partition("<<END_INSPECT>>")[0])
        except (OSError, ValueError):
            res = {"ok": False, "error": "no result (exit %s%s)" % (
                r.rc, ", timed out" if r.timed_out else "")}
    finally:
        protect.rmtree_force(d)
    if isinstance(res, dict):
        res["sha256"] = sha     # the exact bytes this inspection read
    return res


def build(top, blender, version, timeout=INSPECT_TIMEOUT, inspect=None):
    """Walk the library closure of ``top`` and build its mirror. Returns a
    Project, or raises protect.Refused (the throwaway folder is removed then)."""
    protect.check_work_base([os.path.dirname(os.path.abspath(top))])
    protect.require(blender, version)
    # The path AS GIVEN (links in it kept), not its real path: Blender resolves
    # every ``//`` path, default cache name and output folder against the name it
    # opened, so the mirror keeps those names (AUDIT-01 round 8: a .blend opened
    # through a link uses the link's folder and name). Identity checks still use
    # the real files.
    top = os.path.normpath(os.path.abspath(top))
    work = protect.new_workdir("scan")
    proj = Project(work, top)
    try:
        _build(proj, top, blender, timeout, inspect)
        return proj
    except (protect.Refused, CantOpen):
        proj.cleanup()
        raise
    except Exception as exc:
        proj.cleanup()
        raise protect.Refused(protect.R_INSPECT % protect._short(exc))
    except BaseException:
        # Interrupted (KeyboardInterrupt, SystemExit): the throwaway folder,
        # which already holds a copy of the project, is removed too (AUDIT-01
        # round 9).
        proj.cleanup()
        raise


def _cache_dir(holder, raw, where, needs_relative=True):
    p = protect.rel_resolve(holder, raw)
    if p is None:
        if needs_relative:
            raise protect.Refused(protect.R_ABS_CACHE % ("%s: %s" % (where, raw)))
        return None
    return p


MIRROR_PAD = 8


def _note(proj, d):
    d = os.path.normpath(d)
    if d not in proj.dir_states:
        proj.dir_states[d] = dir_state(d)


def _build(proj, top, blender, timeout, inspect):
    queue = [top]
    ids = {}                # identity -> the name it was reached by
    answers = {}
    n = 0
    while queue:
        f = queue.pop(0)
        try:
            st = os.stat(f)
        except OSError as exc:
            raise protect.Refused(protect.R_MISSING_LIB % ("%s: %s" % (f, exc)))
        if protect._ident(st) in ids:
            if os.path.normcase(ids[protect._ident(st)]) != os.path.normcase(f):
                # One .blend reached by two names: Blender would treat them as
                # two libraries with different cache names. Ambiguous: refuse.
                raise protect.Refused(protect.R_LINK % (
                    "the same file is reached by two names (%s and %s)"
                    % (ids[protect._ident(st)], f)))
            continue
        ids[protect._ident(st)] = f
        if len(proj.files) >= protect.MAX_CLOSURE_FILES:
            raise protect.Refused(protect.R_TOO_MANY % protect.MAX_CLOSURE_FILES)
        proj.files.append(f)
        n += 1
        res = (inspect or _run_inspect)(blender, f, proj.work, n, timeout)
        proj.inspected[f] = res.get("sha256") if isinstance(res, dict) else None
        proj.inspections.append({"file": f, "ok": res.get("ok"),
                                 "error": res.get("error")})
        if not res.get("ok"):
            if res.get("error") and "open" not in res:
                # Blender ran and reported why it couldn't open this file.
                raise CantOpen("Blender couldn't open %s (%s)" % (
                    f, res["error"]))
            raise protect.Refused(protect.R_INSPECT % ("%s: %s" % (
                os.path.basename(f), res.get("error") or "no result")))
        unknown = unclassified(res.get("path_props") or [])
        if unknown:
            raise protect.Refused(protect.R_PATHPROPS % ", ".join(unknown[:6]))
        for lib in res.get("libraries") or []:
            if lib.get("parent"):
                continue        # an indirect library: listed by its own holder
            raw = lib.get("filepath") or ""
            p = protect.rel_resolve(f, raw)
            if p is None:
                raise protect.Refused(protect.R_ABS_LIB % raw)
            if not os.path.isfile(p):
                raise protect.Refused(protect.R_MISSING_LIB % p)
            queue.append(p)          # by the name the holder uses
        answers[f] = res
    # No inventory depends on the traversal order. All holders are known.
    _declarations(proj, top, answers)
    for asset in proj.assets:
        protect.check_fs(os.path.dirname(asset), asset)
        proj.sigs[asset] = protect.content_sig(asset)
    allp = [os.path.dirname(f) for f in proj.files] + proj.caches + \
        [os.path.dirname(i) for i in proj.inputs]
    try:
        proj.root = os.path.commonpath(allp)
    except ValueError:
        raise protect.Refused(protect.R_DRIVES)
    for p in proj.files + proj.caches + proj.inputs:
        protect.check_fs(p if os.path.isdir(p) else os.path.dirname(p), p)
    # A named cache folder that doesn't exist yet: its nearest existing folder
    # must be on a supported file system too (Blender would create it there).
    # A link at the name that leads nowhere (yet) counts as missing: what is
    # checked is the nearest existing folder of where it LEADS (AUDIT-01 round 9:
    # a dangling link to a ramfs folder was accepted).
    for d in proj.cache_dests:
        if not os.path.exists(d):
            protect.check_fs(d, d)
    protect.check_fs(proj.work, "Failsafe's throwaway folder (%s)" % proj.work)
    protect.overlap_check(proj.files + proj.caches + proj.inputs, [proj.work])
    total = 0
    for f in proj.files + proj.inputs:
        total += os.path.getsize(f)
    for c in proj.caches:
        seen = set()
        for dp, _dns, fns in os.walk(c, followlinks=True):
            key = protect._ident(os.stat(dp))
            if key in seen:
                _dns[:] = []
                continue
            seen.add(key)
            for fn in fns:
                try:
                    total += os.path.getsize(os.path.join(dp, fn))
                except OSError:
                    pass
            if total > protect.MAX_CLOSURE_BYTES:
                break
    if total > protect.MAX_CLOSURE_BYTES:
        raise protect.Refused(protect.R_TOO_BIG % (protect.MAX_CLOSURE_BYTES // 1024 ** 3))
    proj.bytes = total
    # Pad the mirror root as deep as the original root, so a relative path that
    # climbs above the project (``//../../x``) still resolves inside the throwaway
    # folder, where location.py maps it back to the original.
    depth = len([c for c in os.path.splitdrive(proj.root)[1].replace("\\", "/")
                 .split("/") if c])
    # Padded further than the root's own depth (MIRROR_PAD more levels), so a
    # path that climbs past the top of the drive (where Blender stops) still
    # lands inside the mirror and maps back to the drive's top; anything that
    # climbs further can't be mapped and is UNKNOWN (location._escaped).
    proj.mirror = os.path.join(proj.base, *(["d"] * (depth + MIRROR_PAD)))
    for f in proj.files + proj.inputs:
        sig, h = protect.copy_checked(f, os.path.join(proj.mirror,
                                                      os.path.relpath(f, proj.root)))
        # Bind what was inspected to what is scanned: the .blend copied into the
        # mirror must be byte-for-byte the one whose libraries and caches were
        # listed (no hash recorded = not inspected = refuse).
        if f in proj.files and proj.inspected.get(f) != h:
            raise protect.Refused(protect.R_CHANGED % f)
        proj.sigs[f] = sig
    for c in proj.caches:
        proj.tree_dirs[c] = sub_dirs(c)
        proj.tree_sigs[c] = protect.mirror_tree(
            c, os.path.join(proj.mirror, os.path.relpath(c, proj.root)), notes=proj.links)
    proj.mirror_top = os.path.join(proj.mirror, os.path.relpath(top, proj.root))


def _declarations(proj, top, answers):
    caches, inputs, dests = set(), set(), set()
    for f, res in answers.items():
        stem = os.path.splitext(os.path.basename(f))[0]
        for c in res.get("caches") or []:
            kind, where = c.get("kind"), c.get("where", "")
            if kind == "point":
                if c.get("external"):
                    # An external cache is read from its folder whether or not
                    # the disk-cache option is on: always protected (and held to
                    # the relative-path rule).
                    d = _cache_dir(f, c.get("dir") or "", where)
                elif not c.get("disk"):
                    continue
                else:
                    d = os.path.join(os.path.dirname(f), "blendcache_" + stem)
                    if f != top:
                        # A linked object's disk cache is named after the file
                        # that links it (library path off), or after the name
                        # the library is linked by (on): protect both.
                        # Every .blend on the way counts: a library linked
                        # through another library (top -> mid -> child) names
                        # it after the one in between (AUDIT-01 round 10).
                        for alt in {os.path.join(os.path.dirname(g), "blendcache_" + name)
                                    for g in proj.files
                                    for name in (stem, os.path.splitext(os.path.basename(g))[0])}:
                            _note(proj, alt)
                            dests.add(os.path.normpath(alt))
                            if os.path.isdir(alt):
                                caches.add(os.path.normpath(alt))
            elif kind == "fluid":
                d = _cache_dir(f, c.get("dir") or "", where)
            elif kind == "bake":
                for raw in c.get("dirs") or []:
                    d = _cache_dir(f, raw, where)
                    _note(proj, d)
                    dests.add(os.path.normpath(d))
                    if os.path.isdir(d):
                        caches.add(os.path.normpath(d))
                if not c.get("dirs"):
                    # No folder set: Blender bakes into
                    # //blendcache_<file>/<object>_<modifier> (and older builds
                    # used <file>_bake): protect both, copy what exists.
                    for dd in (os.path.join(os.path.dirname(f), stem + "_bake"),
                               os.path.join(os.path.dirname(f), "blendcache_" + stem)):
                        dd = os.path.normpath(dd)
                        _note(proj, dd)
                        dests.add(dd)
                        if os.path.isdir(dd) and dd.endswith("blendcache_" + stem):
                            caches.add(dd)
                # A bake with no folder set uses one Blender names after the file
                # next to it; copy every candidate.
                for d in glob.glob(os.path.join(glob.escape(os.path.dirname(f)),
                                                glob.escape(stem) + "_bake*")):
                    if os.path.isdir(d):
                        caches.add(os.path.normpath(d))
                continue
            elif kind == "ocean":
                if not c.get("cached") and not c.get("dir"):
                    continue
                # A named Ocean folder is held to the relative-path rule whether
                # or not caching is on (an absolute one is refused).
                d = _cache_dir(f, c.get("dir") or "", where)
                if d is None:
                    continue
            else:
                raise protect.Refused(protect.R_INSPECT % ("unknown simulation: %s" % kind))
            if d:
                _note(proj, d)
                dests.add(os.path.normpath(d))
            if d and os.path.isdir(d):
                caches.add(os.path.normpath(d))
        for raw in res.get("assets") or []:
            p = protect.rel_resolve(f, raw)
            relative = p is not None
            if p is None:
                p = os.path.normpath(raw) if os.path.isabs(raw) else None
            if not p:
                raise protect.Refused(protect.R_INSPECT % ("ambiguous asset: " + raw))
            if os.path.isfile(p):
                if relative and p not in proj.files:
                    # A render reads relative assets next to its copy. Leaving
                    # them only at the original location can produce a false pass.
                    inputs.add(p)
                else:
                    proj.assets.add(p)
            else:
                _note(proj, p)
                dests.add(p)
        for raw in res.get("inputs") or []:
            p = protect.rel_resolve(f, raw)
            if p is None:
                if not os.path.isabs(raw):
                    raise protect.Refused(protect.R_INSPECT % ("ambiguous input: " + raw))
                p = os.path.normpath(raw)
                if os.path.isfile(p):
                    proj.assets.add(p)
                    continue
            if os.path.isfile(p):
                inputs.add(os.path.normpath(p))
            else:
                # Declared but not there (yet), or not a plain file: its name
                # is the project's all the same, so nothing Failsafe writes
                # may take it (AUDIT-01 round 10: a missing input, and a
                # missing input folder, could be taken by the manifest).
                _note(proj, p)
                dests.add(os.path.normpath(p))
    proj.cache_dests = sorted(dests | caches)
    # A cache folder inside another is copied once, with its parent.
    cl = sorted(caches, key=len)
    proj.caches = [c for c in cl if not any(
        c != o and c.startswith(o.rstrip(os.sep) + os.sep) for o in cl)]
    proj.inputs = sorted(i for i in inputs if not any(
        i.startswith(c.rstrip(os.sep) + os.sep) for c in proj.caches))


def session_guard():
    """Supplement the manifest upload list with every declared location.
    Indirect libraries can be only partially loaded in the live session.
    Inspect their saved closure separately or decline this export."""
    import bpy
    top = bpy.data.filepath
    if not top:
        raise protect.Refused("save the project before exporting its dependencies")
    top = os.path.abspath(top)
    live = describe(bpy)
    unknown = unclassified(live["path_props"])
    if unknown:
        raise protect.Refused(protect.R_PATHPROPS % ", ".join(unknown[:6]))
    proj = Project("", top)
    proj.files.append(top)
    files, dirs = set(), set()
    if live["libraries"]:
        saved = build(top, bpy.app.binary_path, tuple(bpy.app.version))
        try:
            for lib in live["libraries"]:
                if not lib["parent"] and protect.rel_resolve(top, lib["filepath"]) not in saved.files:
                    raise protect.Refused("the linked file list has unsaved changes")
            if saved.changed():
                raise protect.Refused("the linked files changed during export")
            files.update(saved.files + saved.inputs)
            files.update(saved.assets)
            dirs.update(saved.cache_dests)
            proj.files = list(saved.files)
        finally:
            if not saved.cleanup():
                raise protect.Refused("couldn't remove the inspection copy at " + saved.work)
    _declarations(proj, top, {top: live})
    files.update(proj.files + proj.inputs)
    files.update(proj.assets)
    dirs.update(proj.cache_dests)
    return files, dirs


def _copy_code(work):
    """A copy of this Failsafe package in the throwaway folder (the contained
    Blender may not be able to read the add-on's own folder)."""
    src = os.path.dirname(os.path.abspath(__file__))
    dst = os.path.join(work, "code", "failsafe")
    # Written through the held throwaway folder (AUDIT-01 round 10).
    for dp, dns, fns in os.walk(src):
        dns[:] = [x for x in dns if x not in ("__pycache__", "icons")]
        rel = os.path.relpath(dp, src)
        out = dst if rel == "." else os.path.join(dst, rel)
        protect.held_makedirs(out)
        for f in fns:
            if f.endswith(".pyc"):
                continue
            with open(os.path.join(dp, f), "rb") as fh:
                protect.held_write(os.path.join(out, f), fh.read())
    return os.path.dirname(dst)


def _extract(stdout):
    i = stdout.rfind(_START)
    j = stdout.rfind(_END)
    if i < 0 or j < i:
        return None
    payload = stdout[i + len(_START):j]
    if any(ord(ch) > 0x7F for ch in payload):
        return None
    try:
        d = json.loads(payload)
    except ValueError:
        return None
    if not isinstance(d, dict) or not isinstance(d.get("exit"), int) or \
            not isinstance(d.get("out"), str):
        return None
    return d


class Outcome:
    """``status``: 'scanned' (``exit``/``out`` from the contained scan), 'refused'
    (``reason``), or 'error' (``reason``: the scan itself failed)."""

    def __init__(self, status, exit=None, out="", reason="", files=None, extra=None):
        self.status, self.exit, self.out, self.reason = status, exit, out, reason
        self.files = files or []
        self.extra = extra or {}


def scan(path, args, blender=None, version=None, timeout=300, facts=None,
         outputs=None):
    """Scan one .blend through the protected pipeline. ``args`` are the CLI
    options to run on the mirror (e.g. ``["--json", "--strict"]``). ``outputs``:
    {name: final path} for manifest bytes delivered over the worker pipe and
    published by this process after the checks."""
    import bpy
    from . import location
    blender = blender or bpy.app.binary_path
    version = tuple(version or bpy.app.version)
    t0 = time.time()
    mark = list(protect.CLEANUP_LEFT)

    def with_left(o, extra_left=None):
        # Whatever a cleanup had to leave (a mount or a folder that is no longer
        # the one Failsafe made is never removed) is said in EVERY outcome, not
        # only a successful one (AUDIT-01 round 9).
        left = [x for x in protect.CLEANUP_LEFT if x not in mark] or extra_left
        if left:
            o.extra["cleanup_left"] = left
        return o
    try:
        proj = build(path, blender, version)
    except protect.Refused as exc:
        return with_left(Outcome("refused", reason=exc.reason))
    except CantOpen as exc:
        return with_left(Outcome("error", reason=str(exc)))
    # From here on the throwaway project exists: EVERY way out of this function
    # (return, refusal, unexpected exception, interruption) goes through the
    # ``finally`` below, which removes it exactly once.
    out = None
    try:
        try:
            out = _scan_project(proj, blender, args, timeout, facts, outputs, t0)
        except Exception as exc:
            out = Outcome("error", reason="the protected scan stopped unexpectedly "
                          "(%s)" % protect._short(exc))
        return out
    finally:
        if not proj.cleanup() and out is not None:
            with_left(out, [proj.work])
        elif out is not None:
            with_left(out)


def _scan_project(proj, blender, args, timeout, facts, outputs, t0):
    from . import location
    # Stale records can only trigger a warning, never authorize removal.
    try:
        protect.sweep_stale()
    except Exception:
        pass                # a leftover folder is kept, never a reason to fail
    # Outputs written outside the containment (the manifest) may not land in
    # or on the project: checked before anything runs, and again when
    # written. The protected identities are taken HERE, once, right after
    # inspection and mirroring, and kept: renaming a cache later can't make
    # it unprotected. A folder that can't be read is a refusal, not a crash.
    try:
        # Every cache folder the project names is protected, including
        # one that doesn't exist yet (AUDIT-01 closure review): the manifest
        # may not take its name.
        guard = protect.ExportGuard(
            list(proj.files) + list(proj.inputs) + list(proj.assets),
            list(proj.caches) + [d for d in getattr(proj, "cache_dests", [])
                                 if d not in proj.caches] + [proj.work])
        for dst in (outputs or {}).values():
            protect.check_export(dst, guard=guard)
    except protect.Refused as exc:
        return Outcome("refused", reason=exc.reason)
    except OSError as exc:
        return Outcome("refused", reason=protect.R_EXPORT % (
            "a project folder couldn't be checked (%s)" % protect._short(exc)))
    code = _copy_code(proj.work)
    outdir = os.path.join(proj.work, "out")
    tmp = os.path.join(proj.work, "tmp")
    protect.held_makedirs(outdir)
    protect.held_makedirs(tmp)
    payload = {"code": code, "mirror_root": proj.mirror, "mirror_base": proj.base,
               "original_root": proj.root,
               "mirror_top": proj.mirror_top, "original_top": proj.top,
               "mirrored": proj.mirrored_rel(),
               "facts": facts if facts is not None else location.collect_facts(),
               "args": [a.replace("@OUT@", outdir) for a in args]}
    pfile = os.path.join(proj.work, "payload.json")
    protect.held_write(pfile, json.dumps(payload).encode("utf-8"))
    argv = [blender, "-b", "-Y", proj.mirror_top, "--factory-startup",
            "--python-expr", _WORKER, "--", pfile]
    try:
        # The contained Blender reaches the throwaway folder by NAME: it must
        # still be the folder made (no link or other folder put there), right
        # before, and right after (AUDIT-01 round 10).
        protect.verify_tree(proj.work)
        r = protect.run(argv, [proj.work], timeout,
                        env=dict(os.environ, TMPDIR=tmp, TEMP=tmp, TMP=tmp),
                        oracle=location.answer)
    except protect.Refused as exc:
        return Outcome("refused", reason=exc.reason)
    stdout = r.out.decode("utf-8", "replace")
    stderr = r.err.decode("utf-8", "replace")
    extra = {"seconds": round(time.time() - t0, 2), "bytes": proj.bytes,
             "files": len(proj.files), "caches": len(proj.caches)}
    ch = proj.changed()
    try:
        protect.verify_tree(proj.work)
    except protect.Refused as exc:
        return Outcome("refused", reason=exc.reason + ((
            "; and " + protect.R_CHANGED % ch) if ch else ""), extra=extra)
    if ch:
        return Outcome("refused", reason=protect.R_CHANGED % ch, extra=extra)
    if r.timed_out:
        return Outcome("error", reason="timed out after %ss (the protected scan was "
                       "stopped)" % timeout, extra=extra)
    if r.rc != 0:
        tail = (stderr or stdout).strip().splitlines()
        return Outcome("error", reason="the protected scan exited abnormally "
                       "(rc=%s): %s" % (r.rc, tail[-1] if tail else ""), extra=extra)
    d = _extract(stdout)
    if d is None:
        tail = (stderr or stdout).strip().splitlines()
        return Outcome("error", reason="the protected scan produced no result (%s)"
                       % (tail[-1] if tail else "rc=%s" % r.rc), extra=extra)
    files = []
    for name, dst in (outputs or {}).items():
        data = d.get("manifest")
        if name == "manifest.json" and isinstance(data, str):
            # A range or UDIM selection can add missing input names known
            # only after the worker has enumerated the requested frames.
            reserved = d.get("reserved")
            if not (isinstance(reserved, list) and len(reserved) == 2 and
                    all(isinstance(group, list) and all(isinstance(p, str)
                        and os.path.isabs(p) for p in group) for group in reserved)):
                return Outcome("refused", reason="incomplete manifest inventory", extra=extra)
            try:
                guard.revalidate()
                paths, dirs = map(set, reserved)
                missing = {p for p in paths if not os.path.isfile(p)}
                guard.include(paths - missing, dirs | missing)
                protect.check_export(dst, guard=guard)
            except (protect.Refused, OSError) as exc:
                return Outcome("refused", reason=str(exc), extra=extra)
            src = data.encode("ascii")
            try:
                where = protect.export_file(src, dst, guard=guard)
                files.append(where)
                if where != os.path.abspath(dst):
                    # Written, complete, in the folder that was checked; but the
                    # requested path no longer leads there. Say where it is.
                    extra.setdefault("output_moved", {})[dst] = where
            except (protect.Refused, OSError) as exc:
                reason = exc.reason if isinstance(exc, protect.Refused) else \
                    "the output couldn't be written (%s)" % protect._short(exc)
                # The whole outcome: also say if the project changed.
                ch = proj.changed()
                if ch:
                    reason += "; and " + protect.R_CHANGED % ch
                return Outcome("error", reason=reason, extra=extra)
        else:
            return Outcome("error", reason="the worker returned no complete manifest", extra=extra)
    # Belt and braces: the project (closure files and every cache folder,
    # listing included) must still be exactly as inspected after the export.
    ch = proj.changed() if files else None
    if ch:
        return Outcome("refused", reason=protect.R_CHANGED % ch, extra=extra)
    return Outcome("scanned", exit=d["exit"], out=d["out"], files=files, extra=extra)
