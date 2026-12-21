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
from . import location


def _role(ctx):
    return getattr(ctx, "role", ROLE_RENDER)


def _blend_saved():
    return bool(location.blend_filepath())


def _abs(path, library=None):
    """Absolute path of a Blender path, or None when it can't be resolved (a
    ``//``-relative path in an unsaved file)."""
    if not path:
        return None
    if path.startswith("//") and library is None and not _blend_saved():
        return None
    try:
        # AUDIT-01: in a protected scan, the path to read (location.py).
        p = location.abspath(path, library=library)
    except Exception:
        return None
    if p.startswith("//"):
        return None
    return os.path.normpath(p)


def _users(idb):
    """Real users (a fake user alone doesn't make data part of the render)."""
    return int(getattr(idb, "users", 0)) - (1 if getattr(idb, "use_fake_user", False) else 0)


_SEQ_CAP = 20000


def image_user_frame(cfra, frames, sfra, offset, cyclic):
    """The image-sequence frame Blender reads at scene frame ``cfra`` — a port of
    Blender's ``BKE_image_user_frame_get``; the suite proves it against REAL renders
    (cyclic and clamped) on every CI version."""
    length = frames
    if length == 0:
        return 0
    c = cfra - sfra + 1
    if cyclic:
        c = c % length
        if c < 0:
            c += length
        if c == 0:
            c = length
    if c < 0:
        c = 0
    elif c > length:
        c = length
    fr = c
    if fr > frames:
        fr = frames
    if cyclic:
        fr = fr % length
        while fr < 0:
            fr += length
        if fr == 0:
            fr = length
    return fr + offset


def _split_name(path):
    """(folder part, file name) split at the last ``/`` or ``\\`` on EVERY OS, as
    Blender's ``BLI_path_basename`` does. ``os.path.split`` is wrong here: on
    Windows it reads a Blender-relative ``//folder\\file`` as a UNC drive and
    returns an empty file name."""
    i = max(path.rfind("/"), path.rfind("\\"))
    return path[:i + 1], path[i + 1:]


def sequence_frame_path(path, frame):
    """``path`` with its frame number (the LAST run of digits in the file name)
    replaced by ``frame``, zero-padded to the same width (Blender's sequence
    naming)."""
    d, name = _split_name(path)
    stem, ext = os.path.splitext(name)
    i = len(stem)
    while i > 0 and stem[i - 1].isdigit():
        i -= 1
    digits = stem[i:]
    if not digits:
        return path
    width = len(digits)
    num = ("-%0*d" % (width, -frame)) if frame < 0 else ("%0*d" % (width, frame))
    return d + stem[:i] + num + ext


_INT_MAX = 2147483647


def _c_mod(a, b):
    """C's ``%`` (truncates toward zero), unlike Python's floor modulo."""
    q = abs(a) // abs(b)
    if (a < 0) != (b < 0):
        q = -q
    return a - b * q


def volume_sequence_frame(cfra, duration, start, offset, mode):
    """The OpenVDB file frame Blender reads at scene frame ``cfra``: a port of
    ``volume_sequence_frame`` in Blender's volume.cc (identical in 4.2.9 and
    5.2.3). Returns None when no file is read (CLIP outside the clip, or a zero
    duration). Raises ValueError for PING_PONG with a 1-frame duration, where
    Blender divides by zero and the result depends on the CPU. The suite proves
    this against Blender's own ``grids.frame`` on every CI version, and with a real
    render. Blender's divide by zero in that case CRASHES it on x86-64 (proven on
    Windows CI: EXCEPTION_INT_DIVIDE_BY_ZERO), so #28 reports it as a FAIL."""
    if duration == 0:
        return None
    f = int(cfra) - start + 1
    if mode == "CLIP":
        if f < 1 or f > duration:
            return None
    elif mode == "EXTEND":
        f = min(max(f, 1), duration)
    elif mode == "REPEAT":
        f = _c_mod(f, duration)
        if f < 0:
            f += duration
        if f == 0:
            f = duration
    elif mode == "PING_PONG":
        pp = duration * 2 - 2
        if pp == 0:
            raise ValueError("ping-pong over a 1-frame sequence")
        f = _c_mod(f, pp)
        if f < 0:
            f += pp
        if f == 0:
            f = pp
        if f > duration:
            f = duration * 2 - f
    return f + offset


def volume_path_has_frame(path):
    """Blender's ``BLI_path_frame_get``: a frame number is the run of digits that
    ends the file name right before its extension, within the int range."""
    stem = os.path.splitext(_split_name(path or "")[1])[0]
    i = len(stem)
    while i > 0 and stem[i - 1].isdigit():
        i -= 1
    digits = stem[i:]
    return bool(digits) and int(digits) <= _INT_MAX


def volume_pingpong_crash(vol):
    """True when Blender divides by zero evaluating ``vol`` (ping-pong over a
    1-frame sequence): a crash on x86-64, an undefined frame elsewhere."""
    return bool(getattr(vol, "is_sequence", False)
                and volume_path_has_frame(getattr(vol, "filepath", ""))
                and getattr(vol, "sequence_mode", "") == "PING_PONG"
                and getattr(vol, "frame_duration", 0) == 1)


def _volume_frames_needed(vol, ctx):
    """Set of file frames the render reads, or None when that can't be known."""
    scene = ctx.scene
    rng = range(scene.frame_start, scene.frame_end + 1, max(1, scene.frame_step))
    if len(rng) > _SEQ_CAP:
        return None
    frames = set()
    try:
        for f in rng:
            fr = volume_sequence_frame(f, vol.frame_duration, vol.frame_start,
                                       vol.frame_offset, vol.sequence_mode)
            if fr is not None:
                frames.add(fr)
    except ValueError:
        return None
    return frames


def _image_users(img):
    """Every ImageUser of ``img`` we can model: shader/world/compositor image
    nodes (incl. inside node groups), image textures, image empties and camera
    background images. Returns (users, unmodelled) where ``unmodelled`` is True when
    the image has users we can't see (e.g. Geometry Nodes)."""
    users = []
    seen_trees = set()

    def walk(tree):
        if tree is None or tree.as_pointer() in seen_trees:
            return
        seen_trees.add(tree.as_pointer())
        for n in tree.nodes:
            if getattr(n, "image", None) == img and getattr(n, "image_user", None) is not None \
                    and not getattr(n, "mute", False):
                users.append(n.image_user)
            if getattr(n, "node_tree", None) is not None:
                walk(n.node_tree)
    for m in bpy.data.materials:
        walk(getattr(m, "node_tree", None))
    for w in bpy.data.worlds:
        walk(getattr(w, "node_tree", None))
    for sc in bpy.data.scenes:
        walk(getattr(sc, "compositing_node_group", None) or getattr(sc, "node_tree", None))
    for t in bpy.data.textures:
        if getattr(t, "image", None) == img and getattr(t, "image_user", None) is not None:
            users.append(t.image_user)
    for o in bpy.data.objects:
        if o.type == "EMPTY" and getattr(o, "data", None) == img and \
                getattr(o, "image_user", None) is not None:
            users.append(o.image_user)
    for cam in bpy.data.cameras:
        for bg in getattr(cam, "background_images", []):
            if getattr(bg, "image", None) == img:
                users.append(bg.image_user)
    accounted = len(users) + (1 if img.use_fake_user else 0)
    return users, _users(img) + (1 if img.use_fake_user else 0) > accounted


def _sequence_frames_needed(img, ctx):
    """Set of sequence frame numbers the render reads, or None if unknown."""
    users, unmodelled = _image_users(img)
    if not users or unmodelled:
        return None
    scene = ctx.scene
    frames = set()
    rng = range(scene.frame_start, scene.frame_end + 1, max(1, scene.frame_step))
    if len(rng) > _SEQ_CAP:
        return None
    for iu in users:
        for f in rng:
            frames.add(image_user_frame(f, iu.frame_duration, iu.frame_start,
                                        iu.frame_offset, iu.use_cyclic))
    return frames


def external_paths(ctx):
    """Every external file the render reads, as ``(kind, idb, label, raw_path,
    seq_unknown)``: images (every UDIM/UVTILE tile; for a sequence, every frame the
    render reads), OpenVDB volumes (likewise), movie clips, sounds and fonts.
    Packed, generated and viewer data and data kept only by a fake user are
    skipped. ``seq_unknown`` marks an image or volume sequence whose read frames
    can't be determined (only its referenced frame is
    listed). Shared by #28 and the upload manifest (CACHE-10)."""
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
                for t in tiles:
                    yield ("Image", img, " tile %d" % t.number,
                           raw.replace("<UDIM>", str(t.number)), False)
            elif "<UVTILE>" in raw:
                for t in tiles:
                    u = (t.number - 1001) % 10 + 1
                    v = (t.number - 1001) // 10 + 1
                    yield ("Image", img, " tile %d" % t.number,
                           raw.replace("<UVTILE>", "u%d_v%d" % (u, v)), False)
            else:
                yield ("Image", img, "", raw, False)
        elif img.source == "SEQUENCE":
            frames = _sequence_frames_needed(img, ctx)
            if frames is None:
                yield ("Image", img, "", img.filepath, True)
            else:
                for f in sorted(frames):
                    yield ("Image", img, " frame %d" % f,
                           sequence_frame_path(img.filepath, f), False)
        else:
            yield ("Image", img, "", img.filepath, False)
    for vol in getattr(bpy.data, "volumes", []):
        # RPF-12b: an OpenVDB file (or every sequence frame the render reads) that
        # is missing renders as NO volume, with no message and exit code 0 (proven
        # with a real render).
        if _users(vol) <= 0 or getattr(vol, "packed_file", None) is not None:
            continue
        raw = vol.filepath
        if not (vol.is_sequence and volume_path_has_frame(raw)):
            yield ("Volume", vol, "", raw, False)
            continue
        frames = _volume_frames_needed(vol, ctx)
        if frames is None:
            yield ("Volume", vol, "", raw, True)
            continue
        for f in sorted(frames):
            yield ("Volume", vol, " frame %d" % f, sequence_frame_path(raw, f), False)
    for clip in bpy.data.movieclips:
        if _users(clip) > 0:
            yield ("Movie clip", clip, "", clip.filepath, False)
    for snd in bpy.data.sounds:
        if _users(snd) > 0 and getattr(snd, "packed_file", None) is None:
            yield ("Sound", snd, "", snd.filepath, False)
    for font in bpy.data.fonts:
        fp = getattr(font, "filepath", "")
        if _users(font) > 0 and fp and fp != "<builtin>" and \
                getattr(font, "packed_file", None) is None:
            yield ("Font", font, "", fp, False)


# -------------------------------------------------------------------- 28 ----
@check(28, "External files are on disk", GROUP_RENDER,
       name_bad="External files are missing",
       name_unknown="Some external files couldn't be checked")
def c28_external_files(ctx, mk):
    """Images (incl. every UDIM tile), OpenVDB volumes (every sequence frame the
    render reads), movie clips, sounds and fonts the file uses must exist on disk. A missing texture renders as solid magenta without stopping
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
            if not location.isfile(p):
                out.append(mk(Status.FAIL,
                              "%s '%s'%s is missing on disk: %s"
                              % (kind, idb.name, label, p),
                              hint="Relink it (File > External Data > Find Missing "
                                   "Files) or pack it."))

    for kind, idb, label, raw, seq_unknown in external_paths(ctx):
        if seq_unknown and kind == "Volume" and volume_pingpong_crash(idb):
            out.append(mk(Status.FAIL,
                          "Volume sequence '%s' uses Ping-Pong over a 1-frame "
                          "sequence. Blender divides by zero evaluating it: on "
                          "Intel/AMD (x86-64) machines Blender crashes, and elsewhere "
                          "it reads an undefined frame." % idb.name,
                          hint="Set the sequence's Frames to 2 or more, or use "
                               "another sequence mode."))
        elif seq_unknown:
            # No user we can model (e.g. a Geometry Nodes image texture): we can't
            # know which frames the render reads -> the referenced frame only, and
            # say so.
            verify(kind, idb, [(label, raw)])
            out.append(mk(Status.UNKNOWN, "%s sequence '%s': which of its frames "
                          "the render reads couldn't be determined, so only the "
                          "referenced frame was checked." % (kind, idb.name),
                          hint="Check the sequence's frames on disk."))
        else:
            verify(kind, idb, [(label, raw)])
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
        if location.exists(cur):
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
        target = location.frame_path(scene, scene.frame_start)
    except Exception as exc:
        return [mk(Status.UNKNOWN, "Couldn't resolve the output path: %s" % exc,
                   hint="Check Output Properties > Output.")]
    folder = os.path.dirname(os.path.normpath(target))
    try:
        # AUDIT-01: the ORIGINAL folder, answered in one go outside the protected
        # scan: existence, type, links, permission (round 10).
        pl = location.output_place(folder)
    except OSError as exc:
        return [mk(Status.UNKNOWN, "Couldn't check the output folder (%s): %s"
                   % (folder, exc))]
    if pl["kind"] == "unknown":
        return [mk(Status.UNKNOWN, "Couldn't check the output folder (%s): %s"
                   % (folder, pl.get("why", "")))]
    if pl["kind"] == "none":
        return [mk(Status.FAIL, "The output drive or mount doesn't exist: %s" % folder,
                   hint="Point Output Properties > Output at a folder that exists.")]
    anc, missing = pl["anc"], pl.get("missing") or []
    if pl["kind"] == "file":
        return [mk(Status.FAIL, "The output path goes through a FILE, not a folder "
                   "(%s), so no frame can be saved." % anc,
                   hint="Choose a different output folder.")]
    can_write = pl.get("w_ok")
    if not isinstance(can_write, bool):
        return [mk(Status.UNKNOWN, "Couldn't check whether the output folder (%s) is "
                   "writable." % anc)]
    if not can_write:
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
            paths = [location.frame_path(scene, fs)]
        else:
            paths = [location.frame_path(scene, f) for f in frames]
    except Exception as exc:
        return [mk(Status.UNKNOWN, "Couldn't resolve output frame names: %s" % exc)]
    listing = {}
    present = []
    for p in paths:
        d = os.path.dirname(p)
        if d not in listing:
            try:
                listing[d] = set(location.listdir(d)) if location.isdir(d) else set()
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
        elif not location.isfile(p):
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


# -------------------------------------------------------------------- 33 ----
_RENDERABLE = {"MESH", "CURVE", "SURFACE", "META", "FONT", "CURVES", "POINTCLOUD",
               "VOLUME", "GPENCIL", "GREASEPENCIL"}
_HELPER_MODS = {"COLLISION"}


def _layer_collection_flags(vl):
    """{collection pointer: (renders, viewport_visible)} for every collection of the
    view layer: excluded or render-disabled anywhere up the chain => doesn't render;
    hidden (eye / monitor) anywhere up the chain => not visible in the viewport."""
    out = {}

    def walk(lc, renders, visible):
        c = lc.collection
        r = renders and not lc.exclude and not c.hide_render
        v = visible and not lc.exclude and not lc.hide_viewport and not c.hide_viewport
        out[c.as_pointer()] = (r, v)
        for ch in lc.children:
            walk(ch, r, v)
    walk(vl.layer_collection, True, True)
    return out


def _object_renders(o, flags):
    if o.hide_render:
        return False
    return any(flags.get(c.as_pointer(), (False, False))[0] for c in o.users_collection)


def _is_helper(o):
    if getattr(o, "display_type", "TEXTURED") in ("WIRE", "BOUNDS"):
        return True
    if any(m.type in _HELPER_MODS for m in o.modifiers):
        return True
    if getattr(o, "field", None) is not None and getattr(o.field, "type", "NONE") != "NONE":
        return True
    for m in o.modifiers:
        if m.type == "FLUID" and getattr(m, "fluid_type", "") in ("FLOW", "EFFECTOR"):
            return True
    return False


_MISMATCH_CAP = 40


def _particle_mismatches(o, mk, tag):
    """RPF-19 particles. Verified with real Cycles renders (the suite re-proves each):
    Render As 'None' renders no particles even if the viewport displays them; a
    viewport Display As 'None' still renders every particle; a viewport display
    amount below 100% still renders 100%; the render uses its own child count; and
    with Show Emitter off for render the emitter mesh doesn't render. Viewport
    reductions (display %, fewer viewport children) are ordinary level of detail and
    are not flagged; what the render shows that the viewport hides, or omits that the
    viewport shows, is."""
    found = []
    psys_mods = [m for m in o.modifiers if m.type == "PARTICLE_SYSTEM"
                 and m.show_render and m.show_viewport]
    for m in psys_mods:
        ps = getattr(getattr(m, "particle_system", None), "settings", None)
        if ps is None:
            continue
        rt = getattr(ps, "render_type", "NONE")
        dm = getattr(ps, "display_method", "RENDER")
        name = "'%s'" % m.particle_system.name
        if rt == "NONE" and dm not in ("NONE", "RENDER"):
            found.append(mk(Status.WARNING, "Particles %s are displayed in the viewport "
                            "but won't render (Render As is None)%s." % (name, tag),
                            object_name=o.name,
                            hint="Particle Properties > Render: set Render As, or set "
                                 "Viewport Display > Display As to None to match."))
        elif dm == "NONE" and rt != "NONE":
            found.append(mk(Status.WARNING, "Particles %s are hidden in the viewport "
                            "(Display As None) but WILL render (%d particles)%s."
                            % (name, int(getattr(ps, "count", 0)), tag),
                            object_name=o.name,
                            hint="Set Render As to None if they shouldn't render, or "
                                 "show them in the viewport to see what will render."))
        if rt != "NONE" and getattr(ps, "child_type", "NONE") != "NONE":
            vp = int(getattr(ps, "child_percent", 0))
            rd = int(getattr(ps, "rendered_child_count", vp))
            if rd < vp:
                found.append(mk(Status.WARNING, "Particles %s render %d children per "
                                "particle but the viewport shows %d, so the render is "
                                "sparser than what you see%s." % (name, rd, vp, tag),
                                object_name=o.name,
                                hint="Particle Properties > Children: raise Render "
                                     "Amount to at least the Display Amount."))
    if psys_mods and getattr(o, "show_instancer_for_viewport", True) \
            and not getattr(o, "show_instancer_for_render", True):
        found.append(mk(Status.WARNING, "The emitter mesh shows in the viewport but won't "
                        "render (Show Emitter is off for render)%s." % tag,
                        object_name=o.name,
                        hint="Object Properties > Visibility > Show Emitter: turn on "
                             "Renders if the emitter should be seen."))
    return found


@check(33, "Viewport and render show the same things", GROUP_RENDER,
       name_bad="Viewport and render don't match",
       name_warn="Viewport and render don't match")
def c33_viewport_render_mismatch(ctx, mk):
    """RPF-04 + RPF-19 (COMP-04). Per render view layer: objects you SEE in the
    viewport that won't render, objects HIDDEN in the viewport that WILL render, and
    modifiers on in the viewport but off for render, and particle display vs render
    (RPF-19, real-render ground truth). Collision proxies, wire/bounds
    display objects, force fields and fluid flows/effectors are helpers and are
    never flagged for being hidden from render."""
    if getattr(ctx, "role", "render") != "render":
        return []
    scene = ctx.scene
    layers = [v for v in scene.view_layers if getattr(v, "use", True)] or \
        list(scene.view_layers)[:1]
    multi = len(layers) > 1
    out = []
    checked = 0
    for vl in layers:
        flags = _layer_collection_flags(vl)
        tag = (" (view layer '%s')" % vl.name) if multi else ""
        for o in scene.objects:
            if o.type not in _RENDERABLE:
                continue
            checked += 1
            renders = _object_renders(o, flags)
            try:
                seen = o.visible_get(view_layer=vl)
            except Exception:
                seen = None
            if seen and not renders and not _is_helper(o):
                out.append(mk(Status.WARNING, "Visible in the viewport but won't "
                              "render%s." % tag, object_name=o.name,
                              hint="Turn on its camera icon (Disable in Renders), or its "
                                   "collection's, if it should render."))
            elif seen is False and renders:
                out.append(mk(Status.WARNING, "Hidden in the viewport but WILL "
                              "render%s." % tag, object_name=o.name,
                              hint="Disable it in renders too (camera icon), or unhide "
                                   "it to see what will render."))
            if renders:
                off = [m.name for m in o.modifiers
                       if m.show_viewport and not m.show_render]
                if off:
                    out.append(mk(Status.WARNING, "Modifier(s) %s are on in the "
                                  "viewport but OFF for render%s, so the render "
                                  "won't match what you see." % (
                                      ", ".join("'%s'" % n for n in off), tag),
                                  object_name=o.name,
                                  hint="Enable them for render (camera icon in the "
                                       "modifier header) if they should apply."))
            if renders:
                out.extend(_particle_mismatches(o, mk, tag))
    if len(out) > _MISMATCH_CAP:
        extra = len(out) - _MISMATCH_CAP
        out = out[:_MISMATCH_CAP]
        out.append(mk(Status.WARNING, "…and %d more viewport/render mismatch(es)." % extra))
    if not out and checked:
        return [mk(Status.PASS, "What the viewport shows matches what will render.")]
    return out


# -------------------------------------------------------------------- 34 ----
def _external_refs():
    """(kind, idb, raw path, packed) for every external file reference of local
    data (library-linked data's paths belong to its library)."""
    refs = []
    for img in bpy.data.images:
        if _users(img) <= 0 or img.source in ("GENERATED", "VIEWER") or img.library:
            continue
        packed = getattr(img, "packed_file", None) is not None or \
            len(getattr(img, "packed_files", []) or [])
        refs.append(("Image", img, img.filepath, bool(packed)))
    for coll, kind in ((bpy.data.movieclips, "Movie clip"), (bpy.data.sounds, "Sound"),
                       (bpy.data.fonts, "Font"), (bpy.data.volumes, "Volume"),
                       (bpy.data.cache_files, "Cache file")):
        for idb in coll:
            fp = getattr(idb, "filepath", "")
            if _users(idb) <= 0 or idb.library or not fp or fp == "<builtin>":
                continue
            refs.append((kind, idb, fp, getattr(idb, "packed_file", None) is not None))
    for lib in bpy.data.libraries:
        refs.append(("Library", lib, lib.filepath,
                     getattr(lib, "packed_file", None) is not None))
    return refs


@check(34, "File paths are portable (relative)", GROUP_RENDER,
       name_warn="Some file paths are absolute",
       name_unknown="File path portability couldn't be checked")
def c34_portable_paths(ctx, mk):
    """RPF-05 + RPF-06. External files referenced by ABSOLUTE paths break when the
    project moves to another machine or a render farm (unless it mounts the exact
    same paths). Reports how many files are external vs packed (RPF-06).
    Simulation caches are covered by #22."""
    refs = _external_refs()
    if not refs:
        return []
    packed = sum(1 for r in refs if r[3])
    external = [r for r in refs if not r[3]]
    if not bpy.data.filepath:
        return [mk(Status.UNKNOWN, "The .blend isn't saved, so paths can't be relative "
                   "yet (%d external file(s), %d packed)." % (len(external), packed),
                   hint="Save the .blend, then File > External Data > Make Paths "
                        "Relative.")]
    absolute = [r for r in external if not r[2].startswith("//")]
    out = []
    for kind, idb, raw, _p in absolute[:_MISMATCH_CAP]:
        out.append(mk(Status.WARNING, "%s '%s' uses an absolute path (%s), which "
                      "won't resolve if the project moves or renders elsewhere."
                      % (kind, idb.name, raw),
                      hint="File > External Data > Make Paths Relative. (Fine if your "
                           "farm mounts the exact same path.)"))
    if len(absolute) > _MISMATCH_CAP:
        out.append(mk(Status.WARNING, "…and %d more absolute path(s)."
                      % (len(absolute) - _MISMATCH_CAP)))
    if out:
        return out
    return [mk(Status.PASS, "All %d external file path(s) are relative; %d file(s) "
               "are packed into the .blend." % (len(external), packed))]


# -------------------------------------------------------------------- 35 ----
def _compositor_tree(scene):
    t = getattr(scene, "compositing_node_group", None)
    if t is None and getattr(scene, "use_nodes", False):
        t = getattr(scene, "node_tree", None)
    return t


def _file_output_nodes(tree, seen=None):
    seen = set() if seen is None else seen
    if tree is None or tree.as_pointer() in seen:
        return []
    seen.add(tree.as_pointer())
    out = []
    for n in tree.nodes:
        if n.bl_idname == "CompositorNodeOutputFile" and not n.mute:
            out.append(n)
        if getattr(n, "node_tree", None) is not None:
            out.extend(_file_output_nodes(n.node_tree, seen))
    return out


def _fo_dir(node):
    raw = getattr(node, "directory", None)
    if raw is None:
        raw = getattr(node, "base_path", "")
    return raw


def _fo_linked(node):
    return sum(1 for i in node.inputs if i.is_linked and i.name != "")


@check(35, "Compositor file outputs will be written", GROUP_RENDER,
       name_bad="A compositor file output can't be written",
       name_warn="A compositor file output won't write",
       name_unknown="Compositor file outputs couldn't be checked")
def c35_compositor_outputs(ctx, mk):
    """RPF-13. Verified on a real render: a File Output node whose path runs through
    a FILE logs "cannot save" yet the render still reports success (a silent
    failure: FAIL); a node with nothing connected writes nothing; with Compositing
    turned off File Output nodes don't run at all; a missing folder is created."""
    if getattr(ctx, "role", "render") != "render":
        return []
    scene = ctx.scene
    tree = _compositor_tree(scene)
    nodes = _file_output_nodes(tree)
    if not nodes:
        return []
    if not scene.render.use_compositing:
        return [mk(Status.WARNING, "%d File Output node(s) won't write anything because "
                   "Compositing is turned off (Output Properties > Post Processing)."
                   % len(nodes), hint="Turn Compositing on if you need those files.")]
    out = []
    for n in nodes:
        if _fo_linked(n) == 0:
            out.append(mk(Status.WARNING, "File Output node '%s' has nothing connected, "
                          "so it writes no files." % n.name,
                          hint="Connect a render pass to it, or remove it."))
            continue
        raw = _fo_dir(n)
        if "{" in raw:
            raw = raw[:raw.index("{")]
        if raw.startswith("//") and not _blend_saved():
            out.append(mk(Status.UNKNOWN, "File Output node '%s' uses a relative path but "
                          "the .blend isn't saved." % n.name,
                          hint="Save the .blend, then scan again."))
            continue
        p = _abs(raw) if raw else None
        if not p:
            out.append(mk(Status.UNKNOWN, "File Output node '%s' has no usable path." % n.name))
            continue
        anc, _missing = _first_existing_ancestor(p)
        if anc is None:
            out.append(mk(Status.FAIL, "File Output node '%s': the drive or mount "
                          "doesn't exist (%s)." % (n.name, p)))
        elif not location.isdir(anc):
            out.append(mk(Status.FAIL, "File Output node '%s' writes through a FILE (%s): "
                          "every file fails to save, while the render still reports "
                          "success." % (n.name, anc),
                          hint="Point the node at a folder."))
        else:
            try:
                can_write = location.writable(anc)
            except OSError as exc:
                out.append(mk(Status.UNKNOWN, "File Output node '%s': couldn't check "
                              "whether %s is writable: %s" % (n.name, anc, exc)))
                continue
            if not can_write:
                out.append(mk(Status.FAIL, "File Output node '%s' writes into a "
                              "read-only folder (%s)." % (n.name, anc)))
    if not out:
        return [mk(Status.PASS, "%d compositor File Output node(s) will be written."
                   % len(nodes))]
    return out


# -------------------------------------------------------------------- 36 ----
_DEPTH_BYTES = {"8": 1, "10": 2, "12": 2, "16": 2, "32": 4}
_CHANNELS = {"BW": 1, "RGB": 3, "RGBA": 4}


def is_multilayer(im):
    """Multilayer EXR: a file format on Blender 4.x, a media type on 5.x."""
    return (getattr(im, "file_format", "") == "OPEN_EXR_MULTILAYER"
            or getattr(im, "media_type", "") == "MULTI_LAYER_IMAGE")


def _frame_upper_bytes(scene):
    """Upper bound for one frame's file: uncompressed pixels x channels x bytes
    (x passes for multilayer EXR). Real files are usually smaller."""
    r = scene.render
    pct = r.resolution_percentage / 100.0
    px = int(r.resolution_x * pct) * int(r.resolution_y * pct)
    im = r.image_settings
    ch = _CHANNELS.get(getattr(im, "color_mode", "RGBA"), 4)
    depth = _DEPTH_BYTES.get(str(getattr(im, "color_depth", "8")), 4)
    passes = 1
    if is_multilayer(im):
        for vl in scene.view_layers:
            if getattr(vl, "use", True):
                passes += sum(1 for a in dir(vl) if a.startswith("use_pass_")
                              and getattr(vl, a, False) is True)
    return px * ch * depth * passes


@check(36, "Enough disk space for the render", GROUP_RENDER,
       name_warn="The render may run out of disk space",
       name_unknown="Disk space couldn't be checked")
def c36_disk_space(ctx, mk):
    """RPF-14. Free space at the output location against an UPPER-bound estimate
    (uncompressed frames). Never blocks on an estimate: low space is a WARNING."""
    if getattr(ctx, "role", "render") != "render":
        return []
    import shutil
    scene = ctx.scene
    raw = scene.render.filepath
    if raw.startswith("//") and not _blend_saved():
        return [mk(Status.UNKNOWN, "The output path is relative and the .blend isn't "
                   "saved, so the output drive isn't known.",
                   hint="Save the .blend, then scan again.")]
    try:
        target = location.frame_path(scene, scene.frame_start)
    except Exception as exc:
        return [mk(Status.UNKNOWN, "Couldn't resolve the output path: %s" % exc)]
    folder = os.path.dirname(os.path.normpath(target))
    try:
        # AUDIT-01: the ORIGINAL drive: the volume of the folder the frames really
        # go in, links followed (round 10).
        pl = location.output_place(folder)
    except OSError as exc:
        return [mk(Status.UNKNOWN, "Couldn't read free space for %s: %s"
                   % (folder, exc))]
    if pl["kind"] == "unknown":
        return [mk(Status.UNKNOWN, "Couldn't read free space for %s: %s"
                   % (folder, pl.get("why", "")))]
    if pl["kind"] != "dir":
        return []    # #30 reports an unusable output location
    anc, free = pl["anc"], pl.get("free")
    if not isinstance(free, int):
        return [mk(Status.UNKNOWN, "Couldn't read free space at %s." % anc)]
    gib = 1024.0 ** 3
    if getattr(scene.render, "is_movie_format", False):
        if free < gib:
            return [mk(Status.WARNING, "Only %.2f GB free at the output location; a "
                       "movie may not fit (movie size isn't estimated)." % (free / gib),
                       hint="Free up space or choose another drive.")]
        return [mk(Status.PASS, "%.1f GB free at the output location (movie size isn't "
                   "estimated)." % (free / gib))]
    n = len(range(scene.frame_start, scene.frame_end + 1, max(1, scene.frame_step)))
    need = n * _frame_upper_bytes(scene)
    if free < need:
        return [mk(Status.WARNING, "%d frame(s) could need up to %.2f GB uncompressed; "
                   "only %.2f GB is free at %s." % (n, need / gib, free / gib, anc),
                   hint="Compressed formats are usually much smaller, but check before "
                        "a long render.")]
    return [mk(Status.PASS, "Fits even uncompressed: up to %.2f GB for %d frame(s), "
               "%.1f GB free." % (need / gib, n, free / gib))]


# -------------------------------------------------------------------- 37 ----
_NO_ALPHA_FORMATS = {"JPEG", "BMP", "CINEON", "DPX", "HDR", "JPEG2000"}
_MOVIE_WARN_FRAMES = 100


def _active_strips(scene):
    ed = scene.sequence_editor
    if ed is None:
        return []
    coll = ed.strips if hasattr(ed, "strips") else getattr(ed, "sequences", [])
    return [s for s in coll if not getattr(s, "mute", False)]


def gpu_request_falls_back(scene, prefs=None):
    """RPF-16: True when Cycles is set to render ``scene`` on the GPU but THIS
    machine's Cycles preferences guarantee a CPU render. From Cycles'
    ``blender_device_info`` (intern/cycles/blender/device.cpp, 5.2.3): the GPU is
    used only if a preferences device with ``use`` on matches an available device
    of ``compute_device_type``; otherwise it silently keeps the CPU device (proved
    with a real render in the suite). Read-only: it reads the STORED device list and
    never enumerates devices (``has_active_device``/``refresh_devices`` would
    rewrite the user's preferences). A ticked device that isn't actually present is
    not judged (it can't be known without enumerating), so this never over-warns.
    ``--cycles-device`` on the command line bypasses the preferences entirely."""
    if getattr(scene.render, "engine", "") != "CYCLES":
        return False
    cy = getattr(scene, "cycles", None)
    if cy is None or getattr(cy, "device", "CPU") != "GPU":
        return False
    if prefs is None and location.mapped():
        # AUDIT-01: the protected scan's Blender starts with factory settings; the
        # user's own Cycles preferences come from the Failsafe that started it.
        prefs = location.cycles_prefs()
        if prefs is None:
            return False
    if prefs is None:
        try:
            ad = bpy.context.preferences.addons.get("cycles")
            prefs = ad.preferences if ad is not None else None
        except Exception:
            prefs = None
    if prefs is None:
        return False
    kind = getattr(prefs, "compute_device_type", "NONE") or "NONE"
    if kind in ("NONE", "CPU"):
        return True
    return not any(getattr(d, "use", False) and getattr(d, "type", "") == kind
                   for d in getattr(prefs, "devices", ()))


@check(37, "Output settings won't change the result", GROUP_RENDER,
       name_warn="Output settings will change the result",
       name_unknown="Output settings couldn't be checked")
def c37_output_safety(ctx, mk):
    """RPF-09 (COMP-04 scope). Settings that silently make the delivered frames
    differ from the scene: a render region, resolution below 100%, Simplify, a
    Cycles time limit, a transparent film written to a format without alpha, the
    Video Sequencer replacing the 3D render (verified with a real render: an
    enabled Sequencer with a strip outputs the strip, not the scene), long renders
    straight to a movie container (a crash loses the whole file), and (INV-02) a
    compositor set to the GPU, which crashed Blender 5.2.3 on a GPU-less machine."""
    if getattr(ctx, "role", "render") != "render":
        return []
    scene = ctx.scene
    r = scene.render
    out = []
    if r.use_border:
        out.append(mk(Status.WARNING, "A render region is set: only %s of the frame "
                      "will be rendered." % ("a cropped part" if r.use_crop_to_border
                                             else "part"),
                      hint="Output Properties > Format: turn off Render Region."))
    if r.resolution_percentage < 100:
        out.append(mk(Status.WARNING, "Resolution scale is %d%%, so frames render at "
                      "%dx%d instead of %dx%d." % (
                          r.resolution_percentage,
                          int(r.resolution_x * r.resolution_percentage / 100),
                          int(r.resolution_y * r.resolution_percentage / 100),
                          r.resolution_x, r.resolution_y),
                      hint="Set the resolution % to 100 for the final render."))
    if r.use_simplify:
        out.append(mk(Status.WARNING, "Simplify is on: render subdivision, child "
                      "particles and/or textures may be reduced in the final frames.",
                      hint="Render Properties > Simplify: turn it off for the final "
                           "render (or confirm its Render settings)."))
    cy = getattr(scene, "cycles", None)
    if r.engine == "CYCLES" and cy is not None and getattr(cy, "time_limit", 0) > 0:
        out.append(mk(Status.WARNING, "Cycles time limit is %.1f s per frame: frames "
                      "stop early and noise varies from frame to frame." % cy.time_limit,
                      hint="Render Properties > Sampling: set Time Limit to 0."))
    im = r.image_settings
    if r.film_transparent:
        fmt = getattr(im, "file_format", "")
        if fmt in _NO_ALPHA_FORMATS or getattr(im, "color_mode", "RGBA") != "RGBA":
            out.append(mk(Status.WARNING, "The film is transparent but the output (%s, "
                          "%s) has no alpha channel, so the transparency is lost."
                          % (fmt, getattr(im, "color_mode", "?")),
                          hint="Use PNG/EXR with RGBA, or turn off Film > Transparent."))
    strips = _active_strips(scene)
    if r.use_sequencer and strips:
        out.append(mk(Status.WARNING, "The Video Sequencer has %d strip(s) and is "
                      "enabled for rendering, so the output is the sequencer edit, not "
                      "the 3D scene." % len(strips),
                      hint="Output Properties > Post Processing: turn off Sequencer to "
                           "render the scene."))
    tree = _compositor_tree(scene)
    if (r.use_compositing and tree is not None and len(tree.nodes) > 0
            and getattr(r, "compositor_device", "CPU") == "GPU"):
        out.append(mk(Status.WARNING, "The compositor is set to run on the GPU (the "
                      "Blender 5.x default). On a render machine without a usable GPU, "
                      "Blender can crash when the render starts (seen with Blender 5.2.3 "
                      "on a GPU-less Windows machine; it renders fine on the CPU).",
                      hint="Render Properties > Performance > Compositor: set Device to "
                           "CPU for farm or GPU-less machines, or make sure every render "
                           "machine has a working GPU."))
    if gpu_request_falls_back(scene):
        out.append(mk(Status.WARNING, "Cycles is set to render on the GPU, but this "
                      "machine's Cycles preferences have no GPU device enabled, so the "
                      "render runs on the CPU instead, with no message (verified with a "
                      "real render). Each render machine uses its own preferences.",
                      hint="Preferences > System > Cycles Render Devices: choose a GPU "
                           "backend and tick the GPU; or set Render Properties > Device "
                           "to CPU if that is intended. Farms can also pass "
                           "--cycles-device on the command line."))
    n = len(range(scene.frame_start, scene.frame_end + 1, max(1, scene.frame_step)))
    if getattr(r, "is_movie_format", False) and n > _MOVIE_WARN_FRAMES:
        out.append(mk(Status.WARNING, "%d frames render straight into a movie file: a "
                      "crash or stop loses the whole movie, and it can't be resumed."
                      % n, hint="Render an image sequence, then encode the movie."))
    if not out:
        return [mk(Status.PASS, "Output settings deliver the full frame as set up.")]
    return out


# -------------------------------------------------------------------- 38 ----
_POINTCACHE_SIMS = {"CLOTH", "SOFT_BODY"}


# Modifiers that only move existing vertices (never add or remove any). A
# viewport/render difference in one of these does NOT invalidate a point-cache bake
# after it: the cache overwrites positions and the vertex count still matches
# (proved with a real render in the suite).
_DEFORM_ONLY = {"ARMATURE", "CAST", "CURVE", "DISPLACE", "HOOK", "LAPLACIANDEFORM",
                "LATTICE", "MESH_DEFORM", "SHRINKWRAP", "SIMPLE_DEFORM", "SMOOTH",
                "CORRECTIVE_SMOOTH", "LAPLACIANSMOOTH", "SURFACE_DEFORM", "WARP",
                "WAVE", "MESH_CACHE", "NORMAL_EDIT", "WEIGHTED_NORMAL", "UV_PROJECT",
                "UV_WARP", "VERTEX_WEIGHT_EDIT", "VERTEX_WEIGHT_MIX",
                "VERTEX_WEIGHT_PROXIMITY", "DATA_TRANSFER", "COLLISION"}


def _topology_differs(mod):
    """'yes' if this modifier gives a different VERTEX COUNT in the render than in
    the viewport, 'maybe' for Geometry Nodes (can't tell without evaluating), else
    None."""
    if mod.type in _DEFORM_ONLY:
        return None
    if mod.type in ("SUBSURF", "MULTIRES"):
        if mod.show_viewport != mod.show_render:
            return "yes"
        vp = getattr(mod, "levels", None)
        rd = getattr(mod, "render_levels", None)
        return "yes" if (vp is not None and rd is not None and vp != rd) else None
    if mod.show_viewport != mod.show_render:
        return "maybe" if mod.type == "NODES" else "yes"
    return None


@check(38, "Physics sees the same input in the render", GROUP_RENDER,
       name_bad="The render will ignore a simulation",
       name_warn="A simulation helper will show in the render")
def c38_physics_vs_render(ctx, mk):
    """PHYS-05 (COMP-04). Verified with a real render: a Subdivision modifier BEFORE
    Cloth with a different render level makes the render evaluate a different vertex
    count from the bake, so the bake is silently ignored and the cloth renders at
    rest (FAIL). Also: a fluid flow emitter that will render as a solid mesh."""
    if getattr(ctx, "role", "render") != "render":
        return []
    out = []
    checked = 0
    for o in ctx.scene.objects:
        mods = list(o.modifiers)
        for i, m in enumerate(mods):
            if m.type not in _POINTCACHE_SIMS:
                continue
            checked += 1
            yes = [p.name for p in mods[:i] if _topology_differs(p) == "yes"]
            maybe = [p.name for p in mods[:i] if _topology_differs(p) == "maybe"]
            if yes:
                out.append(mk(Status.FAIL, "Modifier(s) %s before %s give a different "
                              "vertex count in the render than in the viewport, so the "
                              "bake no longer fits and the render ignores it (the %s "
                              "renders un-simulated)." % (
                                  ", ".join("'%s'" % n for n in yes), m.name,
                                  m.type.replace("_", " ").lower()),
                              object_name=o.name,
                              hint="Give them the same viewport and render settings "
                                   "(levels, and enabled in both), or move them after "
                                   "the simulation, then re-bake."))
            elif maybe:
                out.append(mk(Status.WARNING, "Geometry Nodes modifier(s) %s before %s "
                              "are set differently for viewport and render; if they "
                              "change the vertex count the render will ignore the bake."
                              % (", ".join("'%s'" % n for n in maybe), m.name),
                              object_name=o.name,
                              hint="Enable them identically in viewport and render, or "
                                   "move them after the simulation."))
        for m in mods:
            if m.type != "FLUID" or getattr(m, "fluid_type", "") != "FLOW":
                continue
            checked += 1
            if not o.hide_render and o.type == "MESH":
                out.append(mk(Status.WARNING, "Fluid flow emitter will render as a solid "
                              "mesh.", object_name=o.name,
                              hint="Disable it in renders (camera icon); it still emits."))
    if not out and checked:
        return [mk(Status.PASS, "Simulations see the same input in the render as when "
                   "baked.")]
    return out


# ---- #39 add-on dependencies (RPF-07) ----------------------------------------
# A node whose add-on isn't installed reloads as ``NodeUndefined`` and a node tree of
# an add-on tree type as ``NodeTreeUndefined``. Whether such a node, when it feeds
# what renders, CHANGES the render depends on the Blender version, the engine AND the
# kind of node. Real renders with and without a stand-in add-on (research/
# RPF_TABLE_STAKES.md "RPF-07"; re-proved on every CI version by rpf07_addon_tests).
#
# "group": an add-on node built on a node group (ShaderNodeCustomGroup and friends),
# which is how add-ons make nodes the renderers evaluate. Measured with a colour
# output, a shader (closure) output, a pass-through with a linked input, a
# compositor group and Geometry Nodes groups that make or change geometry:
#
#   version   Cycles material   EEVEE material   compositor   Geometry Nodes group
#   4.2       changes           unchanged        unchanged    object disappears
#   4.5       changes           unchanged        changes      unchanged
#   5.0       unchanged         unchanged        changes      unchanged
#   5.2       changes           changes          changes      unchanged
#
# "plain": a Python node that isn't a group. Cycles never evaluates one. EEVEE
# renders its output value; on 4.2-5.0 it keeps that value when the add-on is
# missing, on 5.2 it loses it (so the EEVEE render changes). Geometry Nodes makes
# nothing from one either way. A compositor that holds one crashes Blender 5.2 even
# WITH the add-on, so it is never judged (None). Measured on CI (Linux, macOS).
#
# A reloaded undefined node doesn't expose its group, but the group survives in the
# file, held by the tree the node is in (bpy.data.user_map). So: a tree that holds an
# add-on group nothing else explains -> "group"; none -> "plain"; fewer such groups
# than undefined nodes -> either, and the answer stands only if both shapes agree.
#
# So: proven change -> FAIL; proven unchanged -> WARNING (a dependency); not measured
# for this version and kind -> Couldn't verify. Never a PASS while such a node feeds
# the render.
_UNDEF_EFFECT = {
    "group": {
        (4, 2): {"cycles": True, "eevee": False, "compositor": False, "geometry": True},
        (4, 5): {"cycles": True, "eevee": False, "compositor": True, "geometry": False},
        (5, 0): {"cycles": False, "eevee": False, "compositor": True, "geometry": False},
        (5, 2): {"cycles": True, "eevee": True, "compositor": True, "geometry": False},
    },
    "plain": {
        (4, 2): {"cycles": False, "eevee": False, "compositor": None, "geometry": False},
        (4, 5): {"cycles": False, "eevee": False, "compositor": None, "geometry": False},
        (5, 0): {"cycles": False, "eevee": False, "compositor": None, "geometry": False},
        (5, 2): {"cycles": False, "eevee": True, "compositor": None, "geometry": False},
    },
}


def undefined_effect(context, version=None, shape="group"):
    """True: the render changes; False: it renders as made; None: not known for
    this Blender version. ``context`` is cycles/eevee/compositor/geometry; ``shape``
    is "group" or "plain", or a set of them (the answer stands only if all agree)."""
    v = tuple((version or bpy.app.version)[:2])
    shapes = [shape] if isinstance(shape, str) else sorted(shape)
    got = {_UNDEF_EFFECT.get(s, {}).get(v, {}).get(context) for s in shapes}
    return got.pop() if len(got) == 1 else None


def _engine_context(scene):
    eng = scene.render.engine
    if eng == "CYCLES":
        return "cycles"
    if eng.startswith("BLENDER_EEVEE"):
        return "eevee"
    return None    # Workbench and others don't render node materials


_UNDEF_CAP = 20


def is_undefined_node(node):
    if getattr(node, "bl_idname", "") == "NodeUndefined":
        return True
    try:
        return not node.is_registered_node_type()
    except Exception:
        return False


def _group_tree(node):
    if getattr(node, "type", "") != "GROUP":
        return None
    return getattr(node, "node_tree", None)


def undefined_feeding(tree, starts, _depth=0, trees=None, holders=None):
    """Names of undefined nodes that feed any of ``starts`` through unmuted links,
    looking inside node groups. ``starts`` are nodes of ``tree``. Pointers of the
    group trees walked into are added to ``trees`` when given; each tree that holds
    a feeding undefined node is added to ``holders`` (pointer -> tree)."""
    incoming = {}
    for l in tree.links:
        if getattr(l, "is_muted", False):
            continue
        incoming.setdefault(l.to_node.as_pointer(), []).append(l)
    found, stack, seen = [], list(starts), set()
    while stack:
        n = stack.pop()
        if n.as_pointer() in seen:
            continue
        seen.add(n.as_pointer())
        for l in incoming.get(n.as_pointer(), []):
            f = l.from_node
            if is_undefined_node(f):
                if f.name not in found:
                    found.append(f.name)
                if holders is not None:
                    holders[tree.as_pointer()] = tree
                continue
            g = _group_tree(f)
            if g is not None and _depth < 8:
                if trees is not None:
                    trees.add(g.as_pointer())
                outs = [x for x in g.nodes if x.type == "GROUP_OUTPUT"]
                for name in undefined_feeding(g, outs, _depth + 1, trees, holders):
                    label = "%s > %s" % (f.name, name)
                    if label not in found:
                        found.append(label)
            stack.append(f)
    return found


def _idprop_groups(holder, out, _depth=0):
    """Node groups an ID property of ``holder`` points at (each adds a user)."""
    try:
        keys = list(holder.keys())
    except Exception:
        return
    for k in keys:
        try:
            v = holder[k]
        except Exception:
            continue
        _idprop_value(v, out, _depth)


def _idprop_value(v, out, _depth):
    if isinstance(v, bpy.types.NodeTree):
        out.append(v)
    elif _depth < 4 and hasattr(v, "keys"):
        _idprop_groups(v, out, _depth + 1)
    elif _depth < 4 and isinstance(v, (list, tuple)):
        for x in v:
            _idprop_value(x, out, _depth + 1)


def _id_group_refs(idb, real):
    """(counted, seen): node groups ``idb`` visibly references. ``counted`` lists
    references that add a user (group nodes, ID properties, modifiers, the scene's
    compositor, its own tree); ``seen`` also holds driver targets, which don't."""
    counted, seen = [], []
    _idprop_groups(idb, counted)
    trees = []
    if isinstance(idb, bpy.types.NodeTree):
        trees.append(idb)
    else:
        t = getattr(idb, "node_tree", None)
        if isinstance(t, bpy.types.NodeTree):
            if t.as_pointer() in real:
                counted.append(t)      # a real group, not an embedded tree
            else:
                trees.append(t)
    for t in trees:
        if t is not idb:
            _idprop_groups(t, counted)
        for n in t.nodes:
            g = getattr(n, "node_tree", None)
            if isinstance(g, bpy.types.NodeTree):
                counted.append(g)
            _idprop_groups(n, counted)
    for md in getattr(idb, "modifiers", []):
        g = getattr(md, "node_group", None)
        if g is not None:
            counted.append(g)
    g = getattr(idb, "compositing_node_group", None)
    if g is not None:
        counted.append(g)
    for holder in [idb] + [t for t in trees if t is not idb]:
        ad = getattr(holder, "animation_data", None)
        for fc in (getattr(ad, "drivers", None) or []):
            for var in fc.driver.variables:
                for tg in var.targets:
                    if isinstance(getattr(tg, "id", None), bpy.types.NodeTree):
                        seen.append(tg.id)
    return counted, counted + seen


def group_references():
    """What every node group's users are made of, as far as Python can see:
    (umap, counted, seen_by). ``counted[ptr]`` is the users visible references
    account for (fake user included); ``seen_by[owner ptr]`` the groups an ID
    visibly references. A group with more users than ``counted`` is also held by
    something Python can't see, such as an undefined add-on group node."""
    groups = list(bpy.data.node_groups)
    umap = bpy.data.user_map(subset=groups)
    counted = {g.as_pointer(): (1 if g.use_fake_user else 0) for g in groups}
    seen_by = {}
    owners = {}
    for users in umap.values():
        for u in users:
            owners[u.as_pointer()] = u
    real = set(counted)
    for op, u in owners.items():
        c, s = _id_group_refs(u, real)
        for g in c:
            counted[g.as_pointer()] = counted.get(g.as_pointer(), 0) + 1
        seen_by[op] = {g.as_pointer() for g in s}
    return umap, counted, seen_by


def undefined_shape(tree, owner, refs):
    """"group" or "plain" for the undefined nodes in ``tree``, or None when that
    can't be told for certain. ``owner`` is the ID that holds the tree (the
    material, world, light, scene for an embedded compositor, or the node group
    itself); ``refs`` is group_references(). On reload an undefined add-on group
    node shows no node tree, but its inner group keeps a user held by ``owner``:
    those hidden users are counted. None (ambiguous) when a group the owner
    visibly uses also has users nothing visible explains, or when the hidden
    users don't match the number of undefined nodes."""
    if owner is None or refs is None:
        return None
    umap, counted, seen_by = refs
    undef = sum(1 for n in tree.nodes if is_undefined_node(n))
    if undef == 0:
        return None
    op = owner.as_pointer()
    seen = seen_by.get(op, set())
    hidden = 0
    for g, users in umap.items():
        if not any(u.as_pointer() == op for u in users):
            continue
        extra = g.users - counted.get(g.as_pointer(), 0)
        if g.as_pointer() in seen:
            if extra > 0:
                return None    # an unseen user, maybe this owner's undefined node
            continue
        if extra <= 0:
            return None        # held by the owner through something not counted
        hidden += extra
    if hidden == 0:
        return "plain"
    if hidden == undef:
        return "group"
    return None


def _undefined_anywhere(tree, _seen=None):
    _seen = set() if _seen is None else _seen
    if tree is None or tree.as_pointer() in _seen:
        return []
    _seen.add(tree.as_pointer())
    out = []
    for n in tree.nodes:
        if is_undefined_node(n):
            out.append(n.name)
        g = _group_tree(n)
        if g is not None:
            out.extend("%s > %s" % (n.name, x) for x in _undefined_anywhere(g, _seen))
    return out


def _gn_materials(tree, _seen=None):
    """Materials a Geometry Nodes tree can assign (material socket values, looking
    inside groups): these render even though no material slot lists them."""
    _seen = set() if _seen is None else _seen
    if tree is None or tree.as_pointer() in _seen:
        return []
    _seen.add(tree.as_pointer())
    out = []
    for n in tree.nodes:
        for sock in n.inputs:
            v = getattr(sock, "default_value", None) if sock.type == "MATERIAL" else None
            if v is not None:
                out.append(v)
        g = getattr(n, "node_tree", None)
        if g is not None:
            out.extend(_gn_materials(g, _seen))
    return out


def _modifier_materials(mod):
    out = _gn_materials(getattr(mod, "node_group", None))
    try:
        for k in mod.keys():
            v = mod[k]
            if isinstance(v, bpy.types.Material):
                out.append(v)
    except Exception:
        pass
    return out


_SHADER_OUTPUTS = ("OUTPUT_MATERIAL", "OUTPUT_WORLD", "OUTPUT_LIGHT")


def _shader_outputs(tree):
    outs = [n for n in tree.nodes if n.type in _SHADER_OUTPUTS and not n.mute]
    active = [n for n in outs if getattr(n, "is_active_output", True)]
    return active or outs


def _compositor_outputs(tree):
    return [n for n in tree.nodes if not n.mute and (
        n.type in ("COMPOSITE", "GROUP_OUTPUT")
        or n.bl_idname == "CompositorNodeOutputFile")]


def _names(items):
    shown = ", ".join("'%s'" % x for x in items[:_UNDEF_CAP])
    if len(items) > _UNDEF_CAP:
        shown += " and %d more" % (len(items) - _UNDEF_CAP)
    return shown


@check(39, "Every node comes from Blender or an installed add-on", GROUP_RENDER,
       name_bad="The render will change: a node's add-on isn't installed",
       name_warn="The scene uses an add-on that isn't installed",
       name_unknown="A node from a missing add-on: its effect couldn't be verified")
def c39_addon_dependencies(ctx, mk):
    out = _c39_core(ctx, mk)
    diff = location.node_type_difference()
    if diff is None or _role(ctx) != ROLE_RENDER:
        return out
    # AUDIT-01: a protected scan's Blender runs with factory settings, so it
    # registers exactly Blender's own node types, not the user's add-ons. Its
    # verdict stands only where the two Blenders agree on what is defined.
    extra, missing = diff
    used = set()
    for t in list(bpy.data.node_groups) + [m.node_tree for m in bpy.data.materials
                                           if getattr(m, "node_tree", None)] + \
            [w.node_tree for w in bpy.data.worlds if getattr(w, "node_tree", None)] + \
            [lt.node_tree for lt in bpy.data.lights if getattr(lt, "node_tree", None)] + \
            [getattr(sc, "compositing_node_group", None) or getattr(sc, "node_tree", None)
             for sc in bpy.data.scenes]:
        if t is None:
            continue
        used.add(getattr(t, "bl_idname", ""))
        for n in getattr(t, "nodes", ()):
            used.add(getattr(n, "bl_idname", ""))
    undefined_here = any(r.status != Status.PASS for r in out)
    if (used & extra) or (missing and undefined_here):
        return [mk(Status.UNKNOWN, "The protected scan runs without your add-ons, so "
                   "whether every node comes from Blender or an installed add-on "
                   "couldn't be verified here.",
                   hint="Open the file in Blender with your add-ons and scan it there.")]
    return out


def _c39_core(ctx, mk):
    if _role(ctx) != ROLE_RENDER:
        return []
    out = []
    scene = ctx.scene
    ver = "%d.%d" % tuple(bpy.app.version[:2])
    layers = [v for v in scene.view_layers if getattr(v, "use", True)] or \
        list(scene.view_layers)[:1]
    lflags = [_layer_collection_flags(v) for v in layers]
    reported = set()   # trees already judged against a render output
    walked = set()     # group trees inside those
    warn = []
    checked = 0
    shader_ctx = _engine_context(scene)

    refs = []

    def owner_of(t, top, top_owner):
        if t.as_pointer() == top.as_pointer():
            return top_owner
        return t    # a node group holds its own nodes' groups

    def shapes_of(holders, top, top_owner):
        """The kinds of the feeding undefined nodes, one per tree that holds them;
        None when any tree's kind can't be told for certain."""
        if not refs:
            try:
                refs.append(group_references())
            except Exception:
                refs.append(None)
        got = set()
        for t in holders.values():
            sh = undefined_shape(t, owner_of(t, top, top_owner), refs[0])
            if sh is None:
                return None
            got.add(sh)
        return got or None

    def judge(kind, idb, tree, starts, context, obj=None, owner=None):
        holders = {}
        hit = undefined_feeding(tree, starts, trees=walked, holders=holders)
        reported.add(tree.as_pointer())
        if not hit:
            idle = [x for x in _undefined_anywhere(tree) if " > " not in x]
            if idle:
                warn.append("%s '%s' (%s, not connected to its output)" % (
                    kind.lower(), idb.name, _names(idle)))
            return
        one = len(hit) == 1
        what = ("node " if one else "nodes ") + _names(hit)
        head = "%s '%s' uses %s from an add-on that isn't installed" % (
            kind, idb.name, what)
        hint = ("Install and enable the add-on that provides it, or replace it "
                "with built-in nodes.")
        shape = shapes_of(holders, tree, owner if owner is not None else idb)
        if not context:
            effect = False     # this engine doesn't render node materials
        elif shape is None:
            effect = None      # which kind of add-on node it is can't be told
        else:
            effect = undefined_effect(context, shape=shape)
        if effect is True:
            out.append(mk(Status.FAIL, "%s. In Blender %s it doesn't render as made: "
                          "%s, with no error." % (head, ver, {
                              "geometry": "the geometry it makes is missing",
                              "compositor": "the composited frame comes out wrong",
                          }.get(context, "the %s renders without it" % kind.lower())),
                          object_name=obj, hint=hint))
        elif effect is False:
            why = ("this engine doesn't render node materials" if context is None
                   else "Blender %s still renders it as made" % ver)
            warn.append("%s '%s' (%s; %s, but other Blender versions may not)" % (
                kind.lower(), idb.name, _names(hit), why))
        else:
            out.append(mk(Status.UNKNOWN, "%s. Whether Blender %s renders it as made "
                          "couldn't be verified: depending on the Blender version "
                          "and the kind of add-on node, it is either dropped silently "
                          "or kept." % (head, ver),
                          object_name=obj, hint=hint))

    mats = {}
    for o in scene.objects:
        if not any(_object_renders(o, f) for f in lflags):
            continue
        cands = [slot.material for slot in getattr(o, "material_slots", [])]
        for md in o.modifiers:
            if md.type == "NODES" and md.show_render:
                cands.extend(_modifier_materials(md))
                g = md.node_group
                if g is not None and g.as_pointer() not in reported:
                    checked += 1
                    judge("Geometry Nodes", g, g,
                          [x for x in g.nodes if x.type == "GROUP_OUTPUT"],
                          "geometry", o.name)
        for m in cands:
            if m is not None and m.use_nodes and m.node_tree is not None:
                mats.setdefault(m.as_pointer(), (m, o.name))
        if o.type == "LIGHT" and getattr(o.data, "use_nodes", False) \
                and o.data.node_tree is not None \
                and o.data.node_tree.as_pointer() not in reported:
            checked += 1
            judge("Light", o.data, o.data.node_tree,
                  _shader_outputs(o.data.node_tree), shader_ctx, o.name)
    for m, oname in mats.values():
        checked += 1
        judge("Material", m, m.node_tree, _shader_outputs(m.node_tree), shader_ctx,
              oname)
    w = scene.world
    if w is not None and getattr(w, "use_nodes", False) and w.node_tree is not None:
        checked += 1
        judge("World", w, w.node_tree, _shader_outputs(w.node_tree), shader_ctx)
    ct = _compositor_tree(scene)
    if ct is not None and getattr(scene.render, "use_compositing", True):
        checked += 1
        judge("Compositor", ct, ct, _compositor_outputs(ct), "compositor",
              owner=ct if ct.as_pointer() in {g.as_pointer()
                                              for g in bpy.data.node_groups}
              else scene)

    # Everything else: a dependency that doesn't feed this render.
    for t in bpy.data.node_groups:
        if t.bl_idname == "NodeTreeUndefined":
            warn.append("node tree '%s' (its add-on's tree type)" % t.name)
            continue
        if t.as_pointer() in reported or t.as_pointer() in walked:
            continue
        hit = [x for x in _undefined_anywhere(t) if " > " not in x]
        if hit:
            warn.append("node group '%s' (%s, not used by this render)" % (
                t.name, _names(hit)))
    for coll, kind in ((bpy.data.materials, "material"), (bpy.data.worlds, "world"),
                       (bpy.data.lights, "light")):
        for idb in coll:
            tree = getattr(idb, "node_tree", None)
            if tree is None or tree.as_pointer() in reported:
                continue
            hit = [x for x in _undefined_anywhere(tree) if " > " not in x] or \
                undefined_feeding(tree, _shader_outputs(tree))
            if hit:
                warn.append("%s '%s' (%s, not used by this render)" % (
                    kind, idb.name, _names(hit)))
    if warn:
        out.append(mk(Status.WARNING, "This file uses data from an add-on that isn't "
                      "installed: %s. It doesn't change this render, but it can't be "
                      "edited, and anything the add-on drives won't update." % "; ".join(
                          warn[:_UNDEF_CAP]),
                      hint="Install and enable the add-on, or remove what depends "
                           "on it."))
    if not out and (checked or bpy.data.node_groups):
        return [mk(Status.PASS, "Every node comes from Blender or an installed "
                   "add-on.")]
    return out


# ---- #40 material health (RPF-08) --------------------------------------------
# Ground truth (real Cycles renders, research/RPF_TABLE_STAKES.md "RPF-08"; re-proved
# on every CI version by rpf08_material_tests):
#   * a node material with no Material Output the engine uses, or whose output has
#     nothing connected, renders BLACK -> FAIL. Which output the engine uses is
#     Blender's own rule (render_output, RPF-08c);
#   * a world with no connected World Output renders a black background that lights
#     nothing -> WARNING (a black world is often deliberate); a light whose node
#     tree has no connected Light Output is off in Cycles -> WARNING (RPF-08a);
#   * an image whose colour space isn't in this Blender's OCIO config (the file was
#     made with another config) is decoded with the default space -> WARNING
#     (RPF-08b). A view transform the config lacks is replaced while the file
#     loads, with no trace Python can read: not detectable (tracked limitation);
#   * an invalid (red) link is ignored by the render: the input falls back to its
#     own value -> WARNING;
#   * faces assigned to an EMPTY material slot render with Blender's default
#     surface -> WARNING;
#   * an image texture's Color feeding a value/vector input (roughness, strength,
#     normal ...) or a normal/bump/displacement node, with a colour colourspace, is decoded as colour, so the values change -> WARNING.

_DATA_NODES = frozenset({"NORMAL_MAP", "BUMP", "DISPLACEMENT", "VECTOR_DISPLACEMENT"})


def _engine_target(engine):
    if engine == "CYCLES":
        return "CYCLES"
    if str(engine).startswith("BLENDER_EEVEE"):
        return "EEVEE"
    return None


def _muted_output_mode(engine, version=None):
    """How the engine treats an output node with ``mute`` set (measured with real
    renders, research/RPF_TABLE_STAKES.md "RPF-08c"; 5.x can't set the flag, but
    keeps it from a file saved by 4.x, tests/fixtures/rpf08_muted):
    "pick_black": Cycles still picks it and renders nothing from it;
    "skip": EEVEE before 5.0 passes over it;
    "ignore": EEVEE from 5.0 uses it as if it weren't muted."""
    if engine == "CYCLES":
        return "pick_black"
    v = tuple((version or bpy.app.version)[:2])
    return "skip" if v < (5, 0) else "ignore"


def render_output(tree, engine, kind="OUTPUT_MATERIAL"):
    """The output node the engine renders from, as Blender picks it (measured,
    research/RPF_TABLE_STAKES.md "RPF-08c"): an output targeted at this engine wins
    over an "All" output, even an active one; among outputs with the same target the
    active one wins, else the first. An output targeted only at the other engine is
    never used. None: no output fits, so the tree renders nothing. Muted outputs:
    see _muted_output_mode."""
    tgt = _engine_target(engine)
    skip_muted = _muted_output_mode(engine) == "skip"
    best = None
    for n in tree.nodes:
        if n.type != kind or (n.mute and skip_muted):
            continue
        t = getattr(n, "target", "ALL")
        if t not in ("ALL", tgt):
            continue
        if best is None:
            best = n
            continue
        bt = getattr(best, "target", "ALL")
        if t == tgt and bt == "ALL":
            best = n
        elif t == bt and getattr(n, "is_active_output", False) and \
                not getattr(best, "is_active_output", False):
            best = n
    return best


def _output_empty(tree, engine, kind, sockets):
    out = render_output(tree, engine, kind)
    if out is None:
        return True
    if out.mute and _muted_output_mode(engine) == "pick_black":
        return True
    return not any(s.is_linked for s in out.inputs if s.name in sockets)


def material_renders_black(mat, engine):
    """True when the material's node tree gives the render nothing to shade."""
    if not getattr(mat, "use_nodes", True) or mat.node_tree is None:
        return False
    return _output_empty(mat.node_tree, engine, "OUTPUT_MATERIAL",
                         ("Surface", "Volume"))


def world_renders_black(world, engine):
    """True when the world's node tree gives the render nothing: a black
    background that lights nothing (measured, RPF-08a)."""
    if world is None or not getattr(world, "use_nodes", True) or \
            world.node_tree is None:
        return False
    return _output_empty(world.node_tree, engine, "OUTPUT_WORLD",
                         ("Surface", "Volume"))


def light_nodes_off(light, engine):
    """True when Cycles renders this light as off because its node tree has no
    connected Light Output (measured, RPF-08a). EEVEE ignores light nodes."""
    if engine != "CYCLES" or not getattr(light, "use_nodes", False) or \
            light.node_tree is None:
        return False
    return _output_empty(light.node_tree, engine, "OUTPUT_LIGHT", ("Surface",))


def _colour_image_into_data(tree):
    hits = []
    for l in tree.links:
        f, to = l.from_node, l.to_node
        if f.type != "TEX_IMAGE" or getattr(l, "is_muted", False):
            continue
        img = getattr(f, "image", None)
        if img is None or getattr(img.colorspace_settings, "is_data", False):
            continue
        if l.from_socket.name != "Color":
            continue
        if to.type in _DATA_NODES or l.to_socket.type in ("VALUE", "VECTOR"):
            hits.append("%s -> %s %s" % (img.name, to.name, l.to_socket.name))
    return hits


def _known_colourspaces():
    try:
        items = bpy.types.ColorManagedInputColorspaceSettings.bl_rna.properties[
            "name"].enum_items
        return {e.identifier for e in items}
    except Exception:
        return None


def unknown_colourspace_images(tree, known=None):
    """Images in ``tree`` whose colour space this Blender's colour configuration
    doesn't have. A file saved under another OCIO config loses the name on load:
    Blender decodes the image with its default colour space instead, so its colours
    change, and only says so in the console (measured, RPF-08b)."""
    known = _known_colourspaces() if known is None else known
    if not known:
        return []
    hits = []
    for n in tree.nodes:
        img = getattr(n, "image", None) if n.type in ("TEX_IMAGE",
                                                       "TEX_ENVIRONMENT") else None
        if img is None:
            continue
        name = getattr(img.colorspace_settings, "name", "")
        if name not in known and img.name not in hits:
            hits.append(img.name)
    return hits


def _empty_slot_faces(o):
    me = o.data if o.type == "MESH" else None
    if me is None or not o.material_slots:
        return []
    empty = {i for i, s in enumerate(o.material_slots) if s.material is None}
    if not empty:
        return []
    last = len(o.material_slots) - 1
    used = set()
    for p in me.polygons:
        used.add(min(p.material_index, last))
    return sorted(i + 1 for i in empty & used)


@check(40, "Materials are wired to render as built", GROUP_RENDER,
       name_bad="A material will render black",
       name_warn="A material won't render as it's wired")
def c40_material_health(ctx, mk):
    if _role(ctx) != ROLE_RENDER:
        return []
    scene = ctx.scene
    engine = scene.render.engine
    if engine not in ("CYCLES",) and not engine.startswith("BLENDER_EEVEE"):
        return []      # Workbench doesn't render node materials
    layers = [v for v in scene.view_layers if getattr(v, "use", True)] or \
        list(scene.view_layers)[:1]
    lflags = [_layer_collection_flags(v) for v in layers]
    out = []
    mats = {}
    checked = 0
    for o in scene.objects:
        if o.type not in _RENDERABLE or not any(_object_renders(o, f) for f in lflags):
            continue
        checked += 1
        slots = _empty_slot_faces(o)
        if slots:
            out.append(mk(Status.WARNING, "Faces use empty material slot%s %s, so they "
                          "render with Blender's default grey surface." % (
                              "" if len(slots) == 1 else "s",
                              ", ".join(str(s) for s in slots)), object_name=o.name,
                          hint="Assign a material to the slot, or remove it."))
        cands = [s.material for s in o.material_slots]
        for md in o.modifiers:
            if md.type == "NODES" and md.show_render:
                cands.extend(_modifier_materials(md))
        for m in cands:
            if m is not None:
                mats.setdefault(m.as_pointer(), (m, o.name))
    for m, oname in mats.values():
        if not getattr(m, "use_nodes", True) or m.node_tree is None:
            continue
        tree = m.node_tree
        if material_renders_black(m, engine):
            out.append(mk(Status.FAIL, "Material '%s' has no connected Material Output "
                          "for this engine, so it renders black." % m.name, object_name=oname,
                          hint="Connect a shader to the Surface (or Volume) of the "
                               "Material Output set to this engine (or All)."))
            continue
        bad = [l for l in tree.links if not l.is_valid and not getattr(l, "is_muted",
                                                                       False)]
        if bad:
            out.append(mk(Status.WARNING, "Material '%s' has %d invalid (red) link%s, "
                          "e.g. %s -> %s %s. The render ignores %s and uses the "
                          "input's own value." % (
                              m.name, len(bad), "" if len(bad) == 1 else "s",
                              bad[0].from_node.name, bad[0].to_node.name,
                              bad[0].to_socket.name, "it" if len(bad) == 1 else "them"),
                          object_name=oname,
                          hint="Reconnect it to a matching socket type."))
        lost = unknown_colourspace_images(tree)
        if lost:
            out.append(mk(Status.WARNING, "Material '%s' uses image%s %s whose colour "
                          "space isn't in this Blender's colour configuration (the "
                          "file was saved with another OCIO config). Blender decodes "
                          "%s with its default colour space, so the colours change." % (
                              m.name, "" if len(lost) == 1 else "s", _names(lost),
                              "it" if len(lost) == 1 else "them"), object_name=oname,
                          hint="Open the file with the OCIO config it was made with "
                               "(the OCIO environment variable), or set each image's "
                               "Color Space again."))
        cs = _colour_image_into_data(tree)
        if cs:
            out.append(mk(Status.WARNING, "Material '%s' feeds a colour image into a "
                          "data input (%s). Blender decodes it as colour, so the "
                          "values aren't the ones in the file." % (
                              m.name, "; ".join(cs[:5])), object_name=oname,
                          hint="Set the image's Color Space to Non-Color."))
    w = scene.world
    if w is not None:
        checked += 1
        wl = unknown_colourspace_images(w.node_tree) if getattr(
            w, "node_tree", None) is not None else []
        if wl:
            out.append(mk(Status.WARNING, "World '%s' uses image%s %s whose colour "
                          "space isn't in this Blender's colour configuration. Blender "
                          "decodes %s with its default colour space, so the colours "
                          "change." % (w.name, "" if len(wl) == 1 else "s", _names(wl),
                                       "it" if len(wl) == 1 else "them"),
                          hint="Open the file with the OCIO config it was made with, "
                               "or set each image's Color Space again."))
        if world_renders_black(w, engine):
            out.append(mk(Status.WARNING, "World '%s' has no connected World Output "
                          "for this engine, so the background renders black and the "
                          "world lights nothing." % w.name,
                          hint="Connect a Background shader to the Surface of a World "
                               "Output node that targets this engine (or All)."))
    for o in scene.objects:
        if o.type != "LIGHT" or not any(_object_renders(o, f) for f in lflags):
            continue
        if light_nodes_off(o.data, engine):
            out.append(mk(Status.WARNING, "Light '%s' uses nodes but has no connected "
                          "Light Output, so Cycles renders it as switched off." %
                          o.data.name, object_name=o.name,
                          hint="Connect an Emission shader to the Light Output, or "
                               "turn off Use Nodes for the light."))
    if not out and checked:
        return [mk(Status.PASS, "Materials are wired to render as built.")]
    return out


# ---- #41 memory floor (RPF-16 memory part) -----------------------------------
# A LOWER bound on the memory a render needs: every image texture the render uses,
# at its stored size (width x height x channels, 2 bytes per channel for float
# images, 1 otherwise; read from the file header, never by loading the image), plus
# mesh geometry (12 bytes per vertex position, 12 per triangle; at render
# subdivision level when that count is exact, see #42). Real renders use more (research/RPF_TABLE_STAKES.md, "RPF-16
# memory"; memory_floor_tests re-proves floor <= measured peak on every CI version).
# Judged against this machine's physical RAM: a floor above it is proven not to
# fit -> WARNING (never FAIL on an estimate). GPU memory isn't read (that would mean
# starting the GPU), so a GPU render whose floor exceeds Blender's minimum supported
# GPU memory is Couldn't verify.

_MIN_GPU_BYTES = 2 * 1024 ** 3    # Blender's minimum supported GPU memory


def total_ram():
    """Physical RAM of this machine in bytes, or None when it can't be read."""
    try:
        if os.name == "nt":
            import ctypes

            class _MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong),
                            ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong),
                            ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong),
                            ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong),
                            ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            st = _MS()
            st.dwLength = ctypes.sizeof(_MS)
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
                return None
            return int(st.ullTotalPhys)
        n = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
        return int(n) if n > 0 else None
    except Exception:
        return None


def _tree_images(tree, out, _seen=None):
    _seen = set() if _seen is None else _seen
    if tree is None or tree.as_pointer() in _seen:
        return
    _seen.add(tree.as_pointer())
    for n in tree.nodes:
        img = getattr(n, "image", None) if n.type in ("TEX_IMAGE",
                                                       "TEX_ENVIRONMENT") else None
        if img is not None:
            out[img.as_pointer()] = img
        g = _group_tree(n)
        if g is not None:
            _tree_images(g, out, _seen)


def _header_dims(data):
    """(width, height, channels, bytes per channel at least) from the first bytes of
    a PNG, JPEG or OpenEXR file, or None. Parsed here, so the image itself is never
    loaded: loading an image through Blender (even reading ``Image.size``) assigns
    it a colour space and can change the render (measured, RPF-16)."""
    import struct
    try:
        if data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
            w, h = struct.unpack(">II", data[16:24])
            depth, ctype = data[24], data[25]
            ch = {0: 1, 2: 3, 3: 3, 4: 2, 6: 4}.get(ctype)
            return (w, h, ch, 2 if depth == 16 else 1) if ch else None
        if data[:2] == b"\xff\xd8":
            i = 2
            while i + 9 < len(data):
                if data[i] != 0xFF:
                    i += 1
                    continue
                mk = data[i + 1]
                if mk in (0xD8, 0x01) or 0xD0 <= mk <= 0xD7:
                    i += 2
                    continue
                ln = struct.unpack(">H", data[i + 2:i + 4])[0]
                if 0xC0 <= mk <= 0xCF and mk not in (0xC4, 0xC8, 0xCC):
                    h, w = struct.unpack(">HH", data[i + 5:i + 9])
                    return (w, h, data[i + 9], 1)
                i += 2 + ln
            return None
        if data[:4] == b"\x76\x2f\x31\x01":
            i, chans, win = 8, None, None
            while i < len(data) and data[i] != 0:
                e = data.index(b"\0", i)
                name = data[i:e]
                t = data.index(b"\0", e + 1)
                size = struct.unpack("<i", data[t + 1:t + 5])[0]
                val = data[t + 5:t + 5 + size]
                if name == b"channels":
                    chans, j = [], 0
                    while j < len(val) and val[j] != 0:
                        k = val.index(b"\0", j)
                        chans.append(struct.unpack("<i", val[k + 1:k + 5])[0])
                        j = k + 17
                elif name == b"dataWindow":
                    win = struct.unpack("<iiii", val[:16])
                i = t + 5 + size
            if chans and win:
                per = 2 if all(c == 1 for c in chans) else 4
                return (win[2] - win[0] + 1, win[3] - win[1] + 1, len(chans), per)
    except Exception:
        return None
    return None


def image_floor_bytes(img):
    """Lower bound on the memory an image texture takes in the render, or None when
    it can't be known without loading the image (which Failsafe never does)."""
    try:
        if getattr(img, "has_data", False) and img.source in ("FILE", "GENERATED"):
            # already in memory: reading it loads nothing
            per = img.channels * (2 if img.is_float else 1)
            w, h = img.size[:]
            return int(w) * int(h) * per
        if img.source == "GENERATED":
            fl = getattr(img, "use_generated_float",
                         getattr(img, "generated_float", False))
            return int(img.generated_width) * int(img.generated_height) * 4 * (
                2 if fl else 1)
        if img.source != "FILE":
            return None        # tiles, sequences, movies: not read
        if img.packed_file is not None:
            data = bytes(img.packed_file.data[:1 << 20])
        else:
            path = location.abspath(img.filepath, library=img.library)
            data = location.read(path, 1 << 20)
    except Exception:
        return None
    dims = _header_dims(data)
    if dims is None:
        return None
    w, h, ch, per = dims
    return int(w) * int(h) * int(ch) * int(per)


def memory_floor(scene):
    """(bytes, images, mesh bytes): the lower bound and what it is made of. Images
    are (bytes, name), largest first; an image whose size can't be read without
    loading it comes last with 0 bytes and is not counted."""
    layers = [v for v in scene.view_layers if getattr(v, "use", True)] or \
        list(scene.view_layers)[:1]
    lflags = [_layer_collection_flags(v) for v in layers]
    imgs, meshes, mats = {}, {}, {}
    for o in scene.objects:
        if not any(_object_renders(o, f) for f in lflags):
            continue
        if o.type == "MESH" and o.data is not None:
            # one per mesh, unless its modifiers differ (subdivision counts per object)
            key = o.data.as_pointer() if not o.modifiers else o.as_pointer()
            meshes[key] = o
        for slot in getattr(o, "material_slots", []):
            m = slot.material
            if m is not None and getattr(m, "node_tree", None) is not None:
                mats[m.as_pointer()] = m
        for md in o.modifiers:
            if md.type == "NODES" and md.show_render:
                for m in _modifier_materials(md):
                    if getattr(m, "node_tree", None) is not None:
                        mats[m.as_pointer()] = m
    objs = list(meshes.values())
    for m in mats.values():
        _tree_images(m.node_tree, imgs)
    w = scene.world
    if w is not None and getattr(w, "node_tree", None) is not None:
        _tree_images(w.node_tree, imgs)
    total = 0
    img_rows, skipped = [], []
    for img in imgs.values():
        b = image_floor_bytes(img)
        if b is None:
            skipped.append((0, img.name))
            continue
        total += b
        img_rows.append((b, img.name))
    mesh_bytes = 0
    for o in objs:
        me = o.data
        tris = max(0, len(me.loops) - 2 * len(me.polygons))
        base = 12 * len(me.vertices) + 12 * tris
        sub = subdivided_faces(o, scene, True)
        # each subdivided face is a quad: two triangles of 12 bytes of indices
        mesh_bytes += max(base, 24 * sub) if sub is not None else base
    total += mesh_bytes
    img_rows.sort(reverse=True)
    return total, img_rows + skipped, mesh_bytes


def _size(b):
    gib = 1024.0 ** 3
    return "%.2f GB" % (b / gib) if b >= gib else "%d MB" % round(b / 1024.0 ** 2)


def _renders_on_gpu(scene):
    eng = scene.render.engine
    if eng.startswith("BLENDER_EEVEE"):
        return True
    if eng == "CYCLES":
        cy = getattr(scene, "cycles", None)
        return getattr(cy, "device", "CPU") == "GPU" and not gpu_request_falls_back(
            scene)
    return False


@check(41, "The scene fits in memory", GROUP_RENDER,
       name_warn="The scene won't fit in this machine's memory",
       name_unknown="GPU memory couldn't be checked")
def c41_memory_floor(ctx, mk):
    if _role(ctx) != ROLE_RENDER:
        return []
    scene = ctx.scene
    if scene.render.engine not in ("CYCLES",) and \
            not scene.render.engine.startswith("BLENDER_EEVEE"):
        return []
    need, imgs, mesh_b = memory_floor(scene)
    gib = 1024.0 ** 3
    top = ", ".join("'%s' %s" % (n, _size(b)) for b, n in imgs[:3] if b)
    skipped = [n for b, n in imgs if not b]
    what = "image textures and geometry alone need at least %s%s%s" % (
        _size(need), (" (largest: %s)" % top) if top else "",
        ("; not counted: %s, whose size can't be read without loading it"
         % _names(skipped)) if skipped else "")
    ram = total_ram()
    if ram is None:
        return [mk(Status.UNKNOWN, "This machine's memory couldn't be read; the %s."
                   % what)]
    if need > ram:
        return [mk(Status.WARNING, "The %s, more than this machine's %.1f GB of RAM. "
                   "Real use is higher still, so the render will swap heavily or "
                   "fail." % (what, ram / gib),
                   hint="Use smaller or fewer textures (or Simplify > Texture Limit), "
                        "or render on a machine with more memory.")]
    if _renders_on_gpu(scene) and need > _MIN_GPU_BYTES:
        return [mk(Status.UNKNOWN, "This render runs on the GPU and the %s. GPU memory "
                   "isn't read (that would mean starting the GPU), so whether it fits "
                   "couldn't be verified." % what,
                   hint="Check your GPU's memory, or use Simplify > Texture Limit.")]
    return [mk(Status.PASS, "No sign the scene is too big: the %s (a lower bound), "
               "within this machine's %.1f GB of RAM%s." % (
                   what, ram / gib, " and the smallest GPU Blender supports"
                   if _renders_on_gpu(scene) else ""))]


# ---- #42 render geometry and workload (RPF-18) -------------------------------
# Advisory, never blocks a render (RPF-18). Render-level geometry is COUNTED, not
# guessed: a Subdivision Surface or Multires modifier at level L turns a face with
# n corners into n * 4^(L-1) faces (Catmull-Clark; exact for quads, triangles and
# n-gons, proved against Blender's evaluated mesh by workload_tests). The count is
# exact only when subdivision modifiers are the only render modifiers, so objects
# with any other render modifier are reported as not counted, never guessed.
# Render time is not estimated from settings (it depends on the hardware); the
# opt-in test render (RPF-17) times a real frame.

_BLOAT_RATIO = 4          # render geometry this many times the viewport's ...
_BLOAT_FACES = 1000000    # ... and at least this many faces -> WARNING

_SUBD = ("SUBSURF", "MULTIRES")


def _subd_level(md, scene, render):
    lv = md.render_levels if render else md.levels
    if getattr(scene.render, "use_simplify", False):
        cap = scene.render.simplify_subdivision_render if render else \
            scene.render.simplify_subdivision
        lv = min(lv, cap)
    return max(0, int(lv))


def subdivided_faces(o, scene, render=True):
    """Faces of a mesh object after its subdivision modifiers at render (or
    viewport) levels, or None when another modifier makes the count unknowable."""
    me = o.data if o.type == "MESH" else None
    if me is None:
        return None
    total = 0
    for md in o.modifiers:
        on = md.show_render if render else md.show_viewport
        if not on:
            continue
        if md.type not in _SUBD:
            return None
        total += _subd_level(md, scene, render)
    if total == 0:
        return len(me.polygons)
    corners = len(me.loops)
    return corners * 4 ** (total - 1)


def render_geometry(scene):
    """[(object name, viewport faces, render faces)] for rendered meshes whose count
    is exact, and the names of those that can't be counted."""
    layers = [v for v in scene.view_layers if getattr(v, "use", True)] or \
        list(scene.view_layers)[:1]
    lflags = [_layer_collection_flags(v) for v in layers]
    rows, unknown = [], []
    for o in scene.objects:
        if o.type != "MESH" or not any(_object_renders(o, f) for f in lflags):
            continue
        r = subdivided_faces(o, scene, True)
        if r is None:
            unknown.append(o.name)
            continue
        v = subdivided_faces(o, scene, False)
        rows.append((o.name, v, r))
    return rows, unknown


def _samples(scene):
    eng = scene.render.engine
    if eng == "CYCLES":
        cy = scene.cycles
        txt = "%d samples" % cy.samples
        if getattr(cy, "use_adaptive_sampling", False):
            txt += " (adaptive, noise threshold %g)" % cy.adaptive_threshold
        if getattr(cy, "time_limit", 0):
            txt += ", time limit %gs" % cy.time_limit
        return txt
    ee = getattr(scene, "eevee", None)
    n = getattr(ee, "taa_render_samples", None)
    return ("%d samples" % n) if n else "samples not known"


@check(42, "Render geometry and workload are as expected", GROUP_RENDER,
       name_warn="The render has far more geometry than the viewport shows")
def c42_workload(ctx, mk):
    if _role(ctx) != ROLE_RENDER:
        return []
    scene = ctx.scene
    if scene.render.engine not in ("CYCLES",) and \
            not scene.render.engine.startswith("BLENDER_EEVEE"):
        return []
    rows, unknown = render_geometry(scene)
    out = []
    for name, v, r in rows:
        if r >= _BLOAT_FACES and r >= _BLOAT_RATIO * max(v, 1):
            out.append(mk(Status.WARNING, "'%s' renders %s faces, %d times what the "
                          "viewport shows (%s): its subdivision render level is higher "
                          "than its viewport level." % (
                              name, "{:,}".format(r), r // max(v, 1),
                              "{:,}".format(v)), object_name=name,
                          hint="Lower the modifier's Render level, or use Simplify > "
                               "Max Subdivision, if that detail isn't needed."))
    if out:
        return out
    pct = scene.render.resolution_percentage / 100.0
    w = int(scene.render.resolution_x * pct)
    h = int(scene.render.resolution_y * pct)
    n = len(range(scene.frame_start, scene.frame_end + 1, max(1, scene.frame_step)))
    faces = sum(r for _n, _v, r in rows)
    msg = ("Workload: %d frame%s at %dx%d, %s; %s faces at render level%s. Render "
           "time isn't estimated from settings (it depends on the hardware): the "
           "test render times a real frame." % (
               n, "" if n == 1 else "s", w, h, _samples(scene),
               "{:,}".format(faces),
               (" (not counted, other modifiers: %s)" % _names(unknown))
               if unknown else ""))
    return [mk(Status.PASS, msg)]
