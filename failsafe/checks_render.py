# SPDX-License-Identifier: GPL-3.0-or-later
"""Render-readiness checks (28-32): the general render preflight (RPF) table stakes.

Each rule below was confirmed against a real Blender render (5.2.3, 8x8 px,
Workbench; recorded in research/RPF_TABLE_STAKES.md) before it was written, so a
check only fails what actually breaks a render:

  * no scene camera            -> "Cannot render, no camera" (UI render AND ``-a``),
                                  even when camera objects exist in the scene;
  * camera hidden from render, in an excluded collection, or not linked into the
    scene                      -> renders fine (NOT flagged — no false alarms);
  * output folder missing      -> Blender creates it (NOT an error);
  * output under a FILE, or in a read-only folder -> "cannot save" (FAIL).

Read-only: these checks read paths and stat files. They never create, open for
writing, or delete anything.
"""
import os

import bpy

from .engine import (check, Status, GROUP_RENDER, ROLE_RENDER)


def _role(ctx):
    return getattr(ctx, "role", ROLE_RENDER)


def _blend_saved():
    return bool(bpy.data.filepath)


def _abs(path, library=None):
    """Absolute path of a Blender path, or None when it can't be resolved (a
    ``//``-relative path in an unsaved file)."""
    if not path:
        return None
    if path.startswith("//") and library is None and not _blend_saved():
        return None
    try:
        p = bpy.path.abspath(path, library=library) if library is not None \
            else bpy.path.abspath(path)
    except Exception:
        return None
    if p.startswith("//"):
        return None
    return os.path.normpath(p)


def _users(idb):
    """Real users (a fake user alone doesn't make data part of the render)."""
    return int(getattr(idb, "users", 0)) - (1 if getattr(idb, "use_fake_user", False) else 0)


# -------------------------------------------------------------------- 28 ----
@check(28, "External files are on disk", GROUP_RENDER,
       name_bad="External files are missing",
       name_unknown="Some external files couldn't be checked")
def c28_external_files(ctx, mk):
    """Images (incl. every UDIM tile), movie clips, sounds and fonts the file uses
    must exist on disk. A missing texture renders as solid magenta without stopping
    the render, so it is a FAIL, not a warning. Packed data is fine."""
    out = []
    checked = 0

    def verify(kind, idb, paths):
        nonlocal checked
        lib = getattr(idb, "library", None)
        for label, raw in paths:
            p = _abs(raw, lib)
            if p is None:
                out.append(mk(Status.UNKNOWN,
                              "%s '%s' uses a relative path (%s) but the .blend isn't "
                              "saved, so the file can't be located." % (kind, idb.name, raw),
                              hint="Save the .blend, then scan again."))
                continue
            checked += 1
            if not os.path.isfile(p):
                out.append(mk(Status.FAIL,
                              "%s '%s'%s is missing on disk: %s"
                              % (kind, idb.name, label, p),
                              hint="Relink it (File > External Data > Find Missing "
                                   "Files) or pack it."))

    for img in bpy.data.images:
        if _users(img) <= 0 or img.source in ("GENERATED", "VIEWER"):
            continue
        if getattr(img, "packed_file", None) is not None or \
                len(getattr(img, "packed_files", []) or []):
            continue
        if img.source == "TILED":
            tiles = list(getattr(img, "tiles", []) or [])
            raw = img.filepath
            if "<UDIM>" in raw:
                paths = [(" tile %d" % t.number, raw.replace("<UDIM>", str(t.number)))
                         for t in tiles]
            elif "<UVTILE>" in raw:
                paths = []
                for t in tiles:
                    u = (t.number - 1001) % 10 + 1
                    v = (t.number - 1001) // 10 + 1
                    paths.append((" tile %d" % t.number,
                                  raw.replace("<UVTILE>", "u%d_v%d" % (u, v))))
            else:
                paths = [("", raw)]
            verify("Image", img, paths)
        else:
            # SEQUENCE: the referenced (first) frame; every frame is RPF-12.
            verify("Image", img, [("", img.filepath)])
    for clip in bpy.data.movieclips:
        if _users(clip) > 0:
            verify("Movie clip", clip, [("", clip.filepath)])
    for snd in bpy.data.sounds:
        if _users(snd) > 0 and getattr(snd, "packed_file", None) is None:
            verify("Sound", snd, [("", snd.filepath)])
    for font in bpy.data.fonts:
        fp = getattr(font, "filepath", "")
        if _users(font) > 0 and fp and fp != "<builtin>" and \
                getattr(font, "packed_file", None) is None:
            verify("Font", font, [("", fp)])
    if not out and checked:
        return [mk(Status.PASS, "All %d external file(s) the scene uses are on disk."
                   % checked)]
    return out


# -------------------------------------------------------------------- 29 ----
def _camera_markers(scene):
    return [m for m in scene.timeline_markers if getattr(m, "camera", None) is not None]


@check(29, "Scene has a camera to render from", GROUP_RENDER,
       name_bad="Scene has no camera to render from")
def c29_camera(ctx, mk):
    """A rendered scene needs ``scene.camera`` set: without it Blender stops with
    "Cannot render, no camera" even if camera objects exist. Timeline markers bound
    to cameras set the camera during the render, so they count. Background-set and
    non-rendered scenes don't need one."""
    if _role(ctx) != ROLE_RENDER:
        return []
    scene = ctx.scene
    if scene.camera is not None:
        return [mk(Status.PASS, "Renders from camera '%s'." % scene.camera.name)]
    markers = _camera_markers(scene)
    if markers:
        return [mk(Status.PASS, "No fixed camera, but %d timeline marker(s) set the "
                   "camera during the render." % len(markers))]
    cams = [o.name for o in scene.objects if o.type == "CAMERA"]
    extra = (" Camera object(s) exist (%s) but none is set as the scene camera."
             % ", ".join(cams[:3])) if cams else ""
    return [mk(Status.FAIL, "No scene camera: the render will stop with \"Cannot "
               "render, no camera\"." + extra,
               hint="Scene Properties > Camera, or select a camera and press "
                    "Ctrl+Numpad 0.")]


# -------------------------------------------------------------------- 30 ----
def _first_existing_ancestor(path):
    """(existing_path, missing_parts) walking up from ``path``."""
    cur = path
    missing = []
    for _ in range(256):
        if os.path.exists(cur):
            return cur, missing
        parent = os.path.dirname(cur)
        if parent == cur:
            return None, missing
        missing.append(os.path.basename(cur))
        cur = parent
    return None, missing


@check(30, "Render output location is usable", GROUP_RENDER,
       name_bad="Render output can't be saved there",
       name_unknown="Render output location couldn't be checked")
def c30_output_location(ctx, mk):
    """Where the frames go. A missing folder is fine (Blender creates it); a path
    under an existing FILE, a read-only folder, or a drive/mount that isn't there
    makes every frame fail to save."""
    if _role(ctx) != ROLE_RENDER:
        return []
    scene = ctx.scene
    raw = scene.render.filepath
    if raw.startswith("//") and not _blend_saved():
        return [mk(Status.UNKNOWN, "The output path (%s) is relative, but the .blend "
                   "isn't saved, so where frames go isn't known yet." % raw,
                   hint="Save the .blend, then scan again.")]
    try:
        target = scene.render.frame_path(frame=scene.frame_start)
    except Exception as exc:
        return [mk(Status.UNKNOWN, "Couldn't resolve the output path: %s" % exc,
                   hint="Check Output Properties > Output.")]
    folder = os.path.dirname(os.path.normpath(target))
    anc, missing = _first_existing_ancestor(folder)
    if anc is None:
        return [mk(Status.FAIL, "The output drive or mount doesn't exist: %s" % folder,
                   hint="Point Output Properties > Output at a folder that exists.")]
    if not os.path.isdir(anc):
        return [mk(Status.FAIL, "The output path goes through a FILE, not a folder "
                   "(%s), so no frame can be saved." % anc,
                   hint="Choose a different output folder.")]
    if not os.access(anc, os.W_OK):
        return [mk(Status.FAIL, "The output folder is read-only (%s), so no frame can "
                   "be saved." % anc,
                   hint="Choose a folder you can write to.")]
    if missing:
        msg = ("Output goes to %s (Blender will create the missing folder(s) under %s)."
               % (folder, anc))
    else:
        msg = "Output goes to %s." % folder
    return [mk(Status.PASS, msg)]


# -------------------------------------------------------------------- 31 ----
_FRAME_SCAN_CAP = 20000


@check(31, "Render won't overwrite or skip existing frames", GROUP_RENDER,
       name_bad="Existing frames are in the render's way",
       name_unknown="Existing output frames couldn't be checked")
def c31_existing_frames(ctx, mk):
    """Frames already at the output path: with Overwrite on they are replaced
    (possibly a previous good render); with it off Blender SKIPS them, so the
    result mixes old and new frames. Either way, worth knowing before a render."""
    if _role(ctx) != ROLE_RENDER:
        return []
    scene = ctx.scene
    r = scene.render
    if r.filepath.startswith("//") and not _blend_saved():
        return [mk(Status.UNKNOWN, "The output path is relative and the .blend isn't "
                   "saved, so existing frames can't be looked up.",
                   hint="Save the .blend, then scan again.")]
    fs, fe, step = scene.frame_start, scene.frame_end, max(1, scene.frame_step)
    frames = list(range(fs, fe + 1, step))
    if len(frames) > _FRAME_SCAN_CAP:
        return [mk(Status.UNKNOWN, "The frame range is too long to check every output "
                   "frame here (%d frames)." % len(frames),
                   hint="Check the output folder for leftover frames before rendering.")]
    movie = bool(getattr(r, "is_movie_format", False))
    try:
        if movie:
            paths = [r.frame_path(frame=fs)]
        else:
            paths = [r.frame_path(frame=f) for f in frames]
    except Exception as exc:
        return [mk(Status.UNKNOWN, "Couldn't resolve output frame names: %s" % exc)]
    listing = {}
    present = []
    for p in paths:
        d = os.path.dirname(p)
        if d not in listing:
            try:
                listing[d] = set(os.listdir(d)) if os.path.isdir(d) else set()
            except OSError:
                return [mk(Status.UNKNOWN, "The output folder can't be read (%s)." % d)]
        if os.path.basename(p) in listing[d]:
            present.append(p)
    if not present:
        return [mk(Status.PASS, "No existing output at the render's frame paths.")]
    if movie:
        what = "The output movie already exists"
    else:
        what = "%d of %d output frames already exist" % (len(present), len(paths))
    if r.use_overwrite:
        return [mk(Status.WARNING, "%s and will be OVERWRITTEN (e.g. %s)."
                   % (what, present[0]),
                   hint="Move them, or change the output path, if you want to keep "
                        "them.")]
    return [mk(Status.WARNING, "%s and will be SKIPPED because Overwrite is off, so "
               "the result would mix old and new frames (e.g. %s)." % (what, present[0]),
               hint="Clear the old frames, or turn Overwrite on, unless resuming a "
                    "render is what you want.")]


# -------------------------------------------------------------------- 32 ----
@check(32, "Linked libraries are found", GROUP_RENDER,
       name_bad="Linked libraries are missing",
       name_unknown="Linked libraries couldn't be checked")
def c32_linked_libraries(ctx, mk):
    """Every linked .blend library must exist; data linked from a missing library
    is replaced by empty placeholders and silently drops out of the render."""
    libs = list(bpy.data.libraries)
    if not libs:
        return []
    out = []
    for lib in libs:
        p = _abs(lib.filepath)
        if p is None:
            out.append(mk(Status.UNKNOWN, "Library '%s' uses a relative path (%s) but "
                          "the .blend isn't saved." % (lib.name, lib.filepath),
                          hint="Save the .blend, then scan again."))
        elif not os.path.isfile(p):
            out.append(mk(Status.FAIL, "Linked library '%s' is missing: %s"
                          % (lib.name, p),
                          hint="File > External Data > Find Missing Files, or "
                               "relocate the library in the Outliner (Blender File)."))
    missing_ids = 0
    for coll in (bpy.data.objects, bpy.data.meshes, bpy.data.materials,
                 bpy.data.collections, bpy.data.node_groups, bpy.data.images):
        for idb in coll:
            if getattr(idb, "library", None) is not None and getattr(idb, "is_missing", False):
                missing_ids += 1
    if missing_ids and not any(r.status == Status.FAIL for r in out):
        out.append(mk(Status.FAIL, "%d linked data-block(s) are missing from their "
                      "library (placeholders will render as nothing)." % missing_ids,
                      hint="Open the library and check the linked items still exist."))
    if not out:
        return [mk(Status.PASS, "All %d linked librar%s found."
                   % (len(libs), "y is" if len(libs) == 1 else "ies are"))]
    return out
