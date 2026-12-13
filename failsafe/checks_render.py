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


def sequence_frame_path(path, frame):
    """``path`` with its frame number (the LAST run of digits in the file name)
    replaced by ``frame``, zero-padded to the same width (Blender's sequence
    naming)."""
    d, name = os.path.split(path)
    stem, ext = os.path.splitext(name)
    i = len(stem)
    while i > 0 and stem[i - 1].isdigit():
        i -= 1
    digits = stem[i:]
    if not digits:
        return path
    width = len(digits)
    num = ("-%0*d" % (width, -frame)) if frame < 0 else ("%0*d" % (width, frame))
    return os.path.join(d, stem[:i] + num + ext)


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
        elif img.source == "SEQUENCE":
            frames = _sequence_frames_needed(img, ctx)
            if frames is None:
                # No user we can model (e.g. a Geometry Nodes image texture): we
                # can't know which frames the render reads -> the referenced frame
                # only, and say so.
                verify("Image", img, [("", img.filepath)])
                out.append(mk(Status.UNKNOWN, "Image sequence '%s': which of its frames "
                              "the render reads couldn't be determined, so only the "
                              "referenced frame was checked." % img.name,
                              hint="Check the sequence's frames on disk."))
            else:
                paths = [(" frame %d" % f, sequence_frame_path(img.filepath, f))
                         for f in sorted(frames)]
                verify("Image", img, paths)
        else:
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


@check(33, "Viewport and render show the same things", GROUP_RENDER,
       name_bad="Viewport and render don't match",
       name_warn="Viewport and render don't match")
def c33_viewport_render_mismatch(ctx, mk):
    """RPF-04 + RPF-19 (COMP-04). Per render view layer: objects you SEE in the
    viewport that won't render, objects HIDDEN in the viewport that WILL render, and
    modifiers on in the viewport but off for render. Collision proxies, wire/bounds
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
        elif not os.path.isdir(anc):
            out.append(mk(Status.FAIL, "File Output node '%s' writes through a FILE (%s): "
                          "every file fails to save, while the render still reports "
                          "success." % (n.name, anc),
                          hint="Point the node at a folder."))
        elif not os.access(anc, os.W_OK):
            out.append(mk(Status.FAIL, "File Output node '%s' writes into a read-only "
                          "folder (%s)." % (n.name, anc)))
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
        target = scene.render.frame_path(frame=scene.frame_start)
    except Exception as exc:
        return [mk(Status.UNKNOWN, "Couldn't resolve the output path: %s" % exc)]
    anc, _m = _first_existing_ancestor(os.path.dirname(os.path.normpath(target)))
    if anc is None or not os.path.isdir(anc):
        return []    # #30 reports an unusable output location
    try:
        free = shutil.disk_usage(anc).free
    except OSError as exc:
        return [mk(Status.UNKNOWN, "Couldn't read free space at %s: %s" % (anc, exc))]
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
