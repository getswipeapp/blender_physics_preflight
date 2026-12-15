# SPDX-License-Identifier: GPL-3.0-or-later
"""RPF-08a/c ground truth helper, run in a child Blender by run_tests.rpf08_output_tests.

    blender -b --factory-startup -P tests/rpf08_child.py -- <CYCLES|EEVEE> <out.json>
    blender -b --factory-startup -P tests/rpf08_child.py -- ocio <build|reopen> <dir> <out.json>
    blender -b --factory-startup -P tests/rpf08_child.py -- mutedfix <dir> <out.json>
    blender -b --factory-startup -P tests/rpf08_child.py -- mutedcheck <file.blend> <CYCLES|EEVEE> <out.json>

Builds each scenario in memory, renders a 16x16 frame with the given engine and
records the centre pixel, Failsafe's prediction (which output node the engine uses,
or none) and check #40's verdict. One engine per process, so an engine that can't
start (EEVEE on GPU-less Windows CI) can't hide the other. Writes only <out.json>
and PNGs next to it.
"""
import json
import os
import sys

import bpy

ARGS = sys.argv[sys.argv.index("--") + 1:]
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from failsafe import engine as fs_engine, checks_render as cr  # noqa: E402

ENG, OUT = ARGS[0], ARGS[-1]
D = os.path.dirname(os.path.abspath(OUT))
RED, GREEN = (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)

# name -> outputs (target, colour name or None for nothing connected, active, muted)
MATERIALS = {
    "only_eevee": [("EEVEE", "red", True, False)],
    "only_cycles": [("CYCLES", "red", True, False)],
    "all_active_vs_cycles": [("ALL", "green", True, False), ("CYCLES", "red", False, False)],
    "all_active_vs_eevee": [("ALL", "green", True, False), ("EEVEE", "red", False, False)],
    "eevee_active_vs_cycles": [("EEVEE", "red", True, False), ("CYCLES", "green", False, False)],
    "empty_cycles_vs_all": [("CYCLES", None, True, False), ("ALL", "green", False, False)],
    "empty_eevee_vs_all": [("EEVEE", None, True, False), ("ALL", "green", False, False)],
    "empty_all_vs_cycles": [("ALL", None, True, False), ("CYCLES", "green", False, False)],
    "empty_all_vs_eevee": [("ALL", None, True, False), ("EEVEE", "green", False, False)],
    "two_all_active_second": [("ALL", "red", False, False), ("ALL", "green", True, False)],
    "two_all_none_active": [("ALL", "red", False, False), ("ALL", "green", False, False)],
    "muted_cycles_vs_all": [("CYCLES", "red", True, True), ("ALL", "green", False, False)],
    "muted_eevee_vs_all": [("EEVEE", "red", True, True), ("ALL", "green", False, False)],
}


def _eevee_id(sc):
    ids = {e.identifier for e in sc.render.bl_rna.properties["engine"].enum_items}
    return "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in ids else "BLENDER_EEVEE"


def scene(world_rgb=(0.0, 0.0, 0.0)):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.engine = "CYCLES" if ENG == "CYCLES" else _eevee_id(sc)
    if ENG == "CYCLES":
        sc.cycles.samples = 4
        sc.cycles.device = "CPU"
    sc.render.resolution_x = sc.render.resolution_y = 16
    sc.render.resolution_percentage = 100
    w = bpy.data.worlds.new("W")
    sc.world = w
    try:
        w.use_nodes = True
    except Exception:
        pass
    wt = w.node_tree
    for n in list(wt.nodes):
        wt.nodes.remove(n)
    bg = wt.nodes.new("ShaderNodeBackground")
    bg.inputs[0].default_value = tuple(world_rgb) + (1.0,)
    wo = wt.nodes.new("ShaderNodeOutputWorld")
    wt.links.new(bg.outputs[0], wo.inputs[0])
    cd = bpy.data.cameras.new("C")
    cd.type = "ORTHO"
    cd.ortho_scale = 2.0
    cam = bpy.data.objects.new("Cam", cd)
    sc.collection.objects.link(cam)
    cam.location = (0.0, 0.0, 5.0)
    sc.camera = cam
    return sc, w


def plane(sc, mat):
    me = bpy.data.meshes.new("P")
    me.from_pydata([(-2, -2, 0), (2, -2, 0), (2, 2, 0), (-2, 2, 0)], [],
                   [(0, 1, 2, 3)])
    ob = bpy.data.objects.new("P", me)
    sc.collection.objects.link(ob)
    me.materials.append(mat)
    return ob


def material(outs):
    m = bpy.data.materials.new("M")
    try:
        m.use_nodes = True
    except Exception:
        pass
    nt = m.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    for tgt, col, act, muted in outs:
        o = nt.nodes.new("ShaderNodeOutputMaterial")
        o.target = tgt
        o["fs_colour"] = col or "black"
        if col is not None:
            e = nt.nodes.new("ShaderNodeEmission")
            e.inputs[0].default_value = (RED if col == "red" else GREEN) + (1.0,)
            nt.links.new(e.outputs[0], o.inputs[0])
        o.mute = muted
    for (tgt, col, act, muted), o in zip(outs, [n for n in nt.nodes
                                                if n.type == "OUTPUT_MATERIAL"]):
        if act:
            o.is_active_output = True
    return m


K = [0]


def render():
    K[0] += 1
    sc = bpy.context.scene
    f = os.path.join(D, "rpf08_%s_%d.png" % (ENG, K[0]))
    sc.render.filepath = f
    sc.render.image_settings.file_format = "PNG"
    bpy.ops.render.render(write_still=True)
    im = bpy.data.images.load(f)
    px = list(im.pixels)
    i = (8 * 16 + 8) * 4
    v = [round(x, 3) for x in px[i:i + 3]]
    bpy.data.images.remove(im)
    return v


def c40():
    res = fs_engine.run_all(bpy.context)
    return [[r.status, r.message] for r in res if r.check_id == 40]


def main():
    out = {"engine": ENG, "materials": {}, "world": {}, "light": {}}

    def save():
        with open(OUT, "w", encoding="utf-8") as fh:
            json.dump(out, fh)

    eng = None
    for name, outs in MATERIALS.items():
        sc, w = scene((0.0, 0.0, 0.3))
        eng = sc.render.engine
        m = material(outs)
        plane(sc, m)
        used = cr.render_output(m.node_tree, eng)
        rec = {"predicted": ("black" if cr.material_renders_black(m, eng)
                             else used["fs_colour"]),
               "muted": [n.mute for n in m.node_tree.nodes
                         if n.type == "OUTPUT_MATERIAL"],
               "black_predicted": cr.material_renders_black(m, eng),
               "c40": c40()}
        save()
        try:
            rec["pixel"] = render()
        except Exception as exc:
            rec["render_error"] = str(exc)
        out["materials"][name] = rec
        save()

    def world_case(name, edit):
        sc, w = scene((0.0, 0.0, 1.0))
        edit(w.node_tree)
        rec = {"black_predicted": cr.world_renders_black(w, sc.render.engine),
               "c40": c40()}
        try:
            rec["pixel"] = render()
        except Exception as exc:
            rec["render_error"] = str(exc)
        out["world"][name] = rec
        save()

    def unlink(t):
        for lk in list(t.links):
            t.links.remove(lk)

    def drop_output(t):
        t.nodes.remove(next(n for n in t.nodes if n.type == "OUTPUT_WORLD"))

    def second_empty_active(t):
        t.nodes.new("ShaderNodeOutputWorld").is_active_output = True

    def other_engine(t):
        next(n for n in t.nodes if n.type == "OUTPUT_WORLD").target = (
            "EEVEE" if ENG == "CYCLES" else "CYCLES")

    world_case("wired", lambda t: None)
    world_case("unlinked", unlink)
    world_case("no_output", drop_output)
    world_case("second_output_active_empty", second_empty_active)
    world_case("output_for_other_engine", other_engine)

    def light_case(name, nodes, edit=None):
        sc, w = scene((0.0, 0.0, 0.0))
        m = bpy.data.materials.new("D")
        try:
            m.use_nodes = True
        except Exception:
            pass
        plane(sc, m)
        ld = bpy.data.lights.new("L", "POINT")
        ld.energy = 500.0
        lo = bpy.data.objects.new("L", ld)
        sc.collection.objects.link(lo)
        lo.location = (0.0, 0.0, 2.0)
        if nodes:
            ld.use_nodes = True
            if edit:
                edit(ld.node_tree)
        rec = {"off_predicted": cr.light_nodes_off(ld, sc.render.engine),
               "c40": c40()}
        try:
            rec["pixel"] = render()
        except Exception as exc:
            rec["render_error"] = str(exc)
        out["light"][name] = rec
        save()

    def drop_light_output(t):
        t.nodes.remove(next(n for n in t.nodes if n.type == "OUTPUT_LIGHT"))

    light_case("no_nodes", False)
    light_case("default_nodes", True)
    light_case("unlinked", True, unlink)
    light_case("no_output", True, drop_light_output)
    save()


def ocio(mode, d):
    """RPF-08b. ``build`` runs under a custom OCIO config (env OCIO): an image set
    to its custom colour space, the scene set to its custom view, rendered and
    saved. ``reopen`` runs under Blender's own config: what survives, the render,
    and #40."""
    rec = {"mode": mode}

    def render_px(tag):
        sc = bpy.context.scene
        f = os.path.join(d, "ocio_%s.png" % tag)
        sc.render.filepath = f
        sc.render.image_settings.file_format = "PNG"
        bpy.ops.render.render(write_still=True)
        im = bpy.data.images.load(f)
        px = list(im.pixels)
        i = (8 * 16 + 8) * 4
        v = [round(x, 3) for x in px[i:i + 3]]
        bpy.data.images.remove(im)
        return v

    blend = os.path.join(d, "ocio.blend")
    if mode == "build":
        bpy.ops.wm.read_factory_settings(use_empty=True)
        sc = bpy.context.scene
        sc.render.engine = "CYCLES"
        sc.cycles.samples = 1
        sc.cycles.device = "CPU"
        sc.render.resolution_x = sc.render.resolution_y = 16
        sc.render.resolution_percentage = 100
        png = os.path.join(d, "fs_grey.png")
        im = bpy.data.images.new("fs_grey", 4, 4)
        im.pixels = [0.5, 0.5, 0.5, 1.0] * 16
        im.filepath_raw = png
        im.file_format = "PNG"
        im.save()
        bpy.data.images.remove(im)
        img = bpy.data.images.load(png)
        img.colorspace_settings.name = "FS Custom"
        m = bpy.data.materials.new("M")
        try:
            m.use_nodes = True
        except Exception:
            pass
        nt = m.node_tree
        for n in list(nt.nodes):
            nt.nodes.remove(n)
        o = nt.nodes.new("ShaderNodeOutputMaterial")
        e = nt.nodes.new("ShaderNodeEmission")
        t = nt.nodes.new("ShaderNodeTexImage")
        t.image = img
        nt.links.new(t.outputs[0], e.inputs[0])
        nt.links.new(e.outputs[0], o.inputs[0])
        me = bpy.data.meshes.new("P")
        me.from_pydata([(-2, -2, 0), (2, -2, 0), (2, 2, 0), (-2, 2, 0)], [],
                       [(0, 1, 2, 3)])
        me.uv_layers.new()
        ob = bpy.data.objects.new("P", me)
        sc.collection.objects.link(ob)
        me.materials.append(m)
        cd = bpy.data.cameras.new("C")
        cd.type = "ORTHO"
        cd.ortho_scale = 2.0
        cam = bpy.data.objects.new("Cam", cd)
        sc.collection.objects.link(cam)
        cam.location = (0.0, 0.0, 5.0)
        sc.camera = cam
        sc.view_settings.view_transform = "FS View"
        rec["colourspace"] = img.colorspace_settings.name
        rec["view"] = sc.view_settings.view_transform
        rec["c40"] = c40()
        rec["pixel"] = render_px("build")
        bpy.ops.wm.save_as_mainfile(filepath=blend)
    else:
        bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False)
        sc = bpy.context.scene
        img = [i for i in bpy.data.images if i.filepath][0]
        rec["colourspace"] = img.colorspace_settings.name
        rec["view"] = sc.view_settings.view_transform
        rec["c40"] = c40()
        rec["pixel"] = render_px("reopen")
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(rec, fh)


# Muted outputs: Blender 4.2/4.5 keep mute on an output node, 5.x can't set it.
# ``mutedfix`` saves these files with the running Blender (run on 4.x to make the
# committed fixtures in tests/fixtures/rpf08_muted/); ``mutedcheck`` reopens one.
MUTED_FIXTURES = {
    "muted_cycles": [("CYCLES", "red", True, True), ("ALL", "green", False, False)],
    "muted_eevee": [("EEVEE", "red", True, True), ("ALL", "green", False, False)],
    "muted_all_only": [("ALL", "red", True, True)],
}


def mutedfix(d):
    rec = {"version": list(bpy.app.version[:3])}
    for name, outs in MUTED_FIXTURES.items():
        sc, w = scene((0.0, 0.0, 0.3))
        m = material(outs)
        plane(sc, m)
        rec[name] = [n.mute for n in m.node_tree.nodes if n.type == "OUTPUT_MATERIAL"]
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(d, name + ".blend"),
                                    compress=True)
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(rec, fh)


def mutedcheck(blend, eng):
    bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False)
    sc = bpy.context.scene
    sc.render.engine = "CYCLES" if eng == "CYCLES" else _eevee_id(sc)
    if eng == "CYCLES":
        sc.cycles.samples = 4
        sc.cycles.device = "CPU"
    m = bpy.data.materials["M"]
    used = cr.render_output(m.node_tree, sc.render.engine)
    rec = {"saved_by": list(bpy.data.version),
           "muted": [n.mute for n in m.node_tree.nodes
                     if n.type == "OUTPUT_MATERIAL"],
           "predicted": ("black" if cr.material_renders_black(m, sc.render.engine)
                         else used["fs_colour"]),
           "c40": c40()}
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(rec, fh)
    try:
        rec["pixel"] = render()
    except Exception as exc:
        rec["render_error"] = str(exc)
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(rec, fh)


if ARGS[0] == "ocio":
    ocio(ARGS[1], ARGS[2])
elif ARGS[0] == "mutedfix":
    mutedfix(ARGS[1])
elif ARGS[0] == "mutedcheck":
    ENG = ARGS[2]
    mutedcheck(ARGS[1], ARGS[2])
else:
    main()
