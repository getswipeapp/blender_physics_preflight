# SPDX-License-Identifier: GPL-3.0-or-later
"""RPF-07 ground truth helper, run in child Blenders by run_tests.rpf07_addon_tests.

    blender -b --factory-startup -Y -P tests/rpf07_child.py -- build  <dir>
    blender -b --factory-startup -Y -P tests/rpf07_child.py -- render <dir> with|without <out.json> <scenario>

``build`` registers a tiny stand-in "add-on" (custom shader, compositor and Geometry
Nodes group nodes, a custom node tree type) and saves one .blend per scenario.
``render`` opens each scenario with the add-on registered ("with") or missing
("without"), renders a 16x16 frame and records the centre pixel. In "without" mode
it also runs Failsafe's engine and records check #39. Nothing here writes outside
<dir>.
"""
import json
import os
import sys

import bpy

ARGS = sys.argv[sys.argv.index("--") + 1:]
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SCENARIOS = ["clean", "shader", "eevee", "nested", "muted", "idle", "hidden",
             "gnmat", "gn", "comp",
             # more node shapes, so the table isn't generalised from one node each
             "closure", "passthru", "gnset", "plain", "plaineevee", "plaingn",
             # telling the kind of node apart: tricky ownership
             "plainprop", "share", "mixed", "dupshare"]


def _inner_closure():
    g = bpy.data.node_groups.new(".fs_closure", "ShaderNodeTree")
    g.interface.new_socket("Shader", in_out="OUTPUT", socket_type="NodeSocketShader")
    o = g.nodes.new("NodeGroupOutput")
    e = g.nodes.new("ShaderNodeEmission")
    e.inputs[0].default_value = (1.0, 0.0, 0.0, 1.0)
    g.links.new(e.outputs[0], o.inputs[0])
    return g


def _inner_passthru():
    """Colour in -> multiplied by red -> out."""
    g = bpy.data.node_groups.new(".fs_pass", "ShaderNodeTree")
    g.interface.new_socket("Color", in_out="INPUT", socket_type="NodeSocketColor")
    g.interface.new_socket("Color", in_out="OUTPUT", socket_type="NodeSocketColor")
    i = g.nodes.new("NodeGroupInput")
    o = g.nodes.new("NodeGroupOutput")
    m = g.nodes.new("ShaderNodeMix")          # RGBA sockets: 0 factor, 6 A, 7 B
    m.data_type = "RGBA"
    m.blend_type = "MULTIPLY"
    m.inputs[0].default_value = 1.0
    m.inputs[7].default_value = (1.0, 0.0, 0.0, 1.0)
    g.links.new(i.outputs[0], m.inputs[6])
    g.links.new(m.outputs[2], o.inputs[0])
    return g


def _inner_geoset():
    """Geometry in -> Set Material (red emission) -> out: changes, doesn't make."""
    g = bpy.data.node_groups.new(".fs_geoset", "GeometryNodeTree")
    g.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    g.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    i = g.nodes.new("NodeGroupInput")
    o = g.nodes.new("NodeGroupOutput")
    sm = g.nodes.new("GeometryNodeSetMaterial")
    sm.inputs["Material"].default_value = _emission_material(
        "Red", (1.0, 0.0, 0.0, 1.0))
    g.links.new(i.outputs[0], sm.inputs[0])
    g.links.new(sm.outputs[0], o.inputs[0])
    return g


def _inner(kind, socket_in=False):
    g = bpy.data.node_groups.new(".fs_" + kind, {
        "shader": "ShaderNodeTree", "comp": "CompositorNodeTree",
        "geo": "GeometryNodeTree"}[kind])
    if kind == "geo":
        g.interface.new_socket("Geometry", in_out="OUTPUT",
                               socket_type="NodeSocketGeometry")
        o = g.nodes.new("NodeGroupOutput")
        c = g.nodes.new("GeometryNodeMeshCube")
        c.inputs["Size"].default_value = (3.0, 3.0, 0.1)
        g.links.new(c.outputs[0], o.inputs[0])
        return g
    if socket_in:
        g.interface.new_socket("Image", in_out="INPUT", socket_type="NodeSocketColor")
    g.interface.new_socket("Color", in_out="OUTPUT", socket_type="NodeSocketColor")
    o = g.nodes.new("NodeGroupOutput")
    if kind == "comp":
        i = g.nodes.new("NodeGroupInput")
        inv = g.nodes.new("CompositorNodeInvert")
        g.links.new(i.outputs[0], inv.inputs["Color"])
        g.links.new(inv.outputs[0], o.inputs[0])
    else:
        r = g.nodes.new("ShaderNodeRGB")
        r.outputs[0].default_value = (1.0, 0.0, 0.0, 1.0)
        g.links.new(r.outputs[0], o.inputs[0])
    return g


class FSRed(bpy.types.ShaderNodeCustomGroup):
    bl_idname = "FSRedNode"
    bl_label = "FS Red"

    def init(self, context):
        self.node_tree = _inner("shader")


class FSComp(bpy.types.CompositorNodeCustomGroup):
    bl_idname = "FSCompNode"
    bl_label = "FS Comp"

    def init(self, context):
        self.node_tree = _inner("comp", socket_in=True)


class FSGeo(bpy.types.GeometryNodeCustomGroup):
    bl_idname = "FSGeoNode"
    bl_label = "FS Geo"

    def init(self, context):
        self.node_tree = _inner("geo")


class FSClosure(bpy.types.ShaderNodeCustomGroup):
    bl_idname = "FSClosureNode"
    bl_label = "FS Closure"

    def init(self, context):
        self.node_tree = _inner_closure()


class FSPass(bpy.types.ShaderNodeCustomGroup):
    bl_idname = "FSPassNode"
    bl_label = "FS Pass"

    def init(self, context):
        self.node_tree = _inner_passthru()


class FSGeoSet(bpy.types.GeometryNodeCustomGroup):
    bl_idname = "FSGeoSetNode"
    bl_label = "FS GeoSet"

    def init(self, context):
        self.node_tree = _inner_geoset()


class FSPlain(bpy.types.Node):
    """A Python node that isn't a group: red colour out (geometry in a GN tree)."""
    bl_idname = "FSPlainNode"
    bl_label = "FS Plain"

    @classmethod
    def poll(cls, ntree):
        return ntree.bl_idname in ("ShaderNodeTree", "GeometryNodeTree")

    def init(self, context):
        if self.id_data.bl_idname == "GeometryNodeTree":
            self.outputs.new("NodeSocketGeometry", "Geometry")
        else:
            self.outputs.new("NodeSocketColor", "Color").default_value = (
                1.0, 0.0, 0.0, 1.0)


class FSTree(bpy.types.NodeTree):
    bl_idname = "FSTreeType"
    bl_label = "FS Tree"
    bl_icon = "NODETREE"


class FSNode(bpy.types.Node):
    bl_idname = "FSNodeType"
    bl_label = "FS Node"

    @classmethod
    def poll(cls, ntree):
        return ntree.bl_idname == "FSTreeType"


ADDON = (FSRed, FSComp, FSGeo, FSClosure, FSPass, FSGeoSet, FSPlain, FSTree, FSNode)


def register_addon():
    for c in ADDON:
        bpy.utils.register_class(c)


def _emission_material(name, color, custom=False, nested=False, muted=False):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs[0].default_value = color
    nt.links.new(em.outputs[0], out.inputs[0])
    if custom:
        if nested:
            g = bpy.data.node_groups.new("Wrapper", "ShaderNodeTree")
            g.interface.new_socket("Color", in_out="OUTPUT",
                                   socket_type="NodeSocketColor")
            go = g.nodes.new("NodeGroupOutput")
            red = g.nodes.new("FSRedNode")
            g.links.new(red.outputs[0], go.inputs[0])
            src = nt.nodes.new("ShaderNodeGroup")
            src.node_tree = g
        else:
            src = nt.nodes.new("FSRedNode")
        lk = nt.links.new(src.outputs[0], em.inputs[0])
        if muted:
            lk.is_muted = True
    return m


def _base_scene(engine="CYCLES"):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.engine = engine
    if engine == "CYCLES":
        sc.cycles.samples = 1
        sc.cycles.device = "CPU"
    sc.render.resolution_x = sc.render.resolution_y = 16
    sc.render.resolution_percentage = 100
    try:
        sc.render.compositor_device = "CPU"
    except Exception:
        pass
    w = bpy.data.worlds.new("W")
    w.color = (0.0, 0.0, 0.0)
    sc.world = w
    cd = bpy.data.cameras.new("C")
    cd.type = "ORTHO"
    cd.ortho_scale = 2.0
    cam = bpy.data.objects.new("Cam", cd)
    sc.collection.objects.link(cam)
    cam.location = (0.0, 0.0, 5.0)
    sc.camera = cam
    return sc


def _plane(sc, mat, name="Plane"):
    me = bpy.data.meshes.new(name)
    me.from_pydata([(-2, -2, 0), (2, -2, 0), (2, 2, 0), (-2, 2, 0)], [],
                   [(0, 1, 2, 3)])
    ob = bpy.data.objects.new(name, me)
    sc.collection.objects.link(ob)
    if mat is not None:
        me.materials.append(mat)
    return ob


def build(d):
    register_addon()
    grey = (0.2, 0.2, 0.2, 1.0)
    for name in SCENARIOS:
        sc = _base_scene("CYCLES")   # Workbench/EEVEE need a GPU (Windows CI has none)
        if name in ("eevee", "plaineevee"):
            sc.render.engine = ("BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in {
                e.identifier for e in
                sc.render.bl_rna.properties["engine"].enum_items} else "BLENDER_EEVEE")
        if name == "clean":
            _plane(sc, _emission_material("Mat", grey))
        elif name in ("shader", "eevee"):
            _plane(sc, _emission_material("Mat", grey, custom=True))
        elif name == "nested":
            _plane(sc, _emission_material("Mat", grey, custom=True, nested=True))
        elif name == "muted":
            _plane(sc, _emission_material("Mat", grey, custom=True, muted=True))
        elif name == "idle":
            m = _emission_material("Mat", grey)
            m.node_tree.nodes.new("FSRedNode")       # not connected
            _plane(sc, m)
            t = bpy.data.node_groups.new("CustomTree", "FSTreeType")
            t.nodes.new("FSNodeType")
            t.use_fake_user = True
        elif name == "hidden":
            _plane(sc, _emission_material("Mat", grey))
            hid = _plane(sc, _emission_material("Bad", grey, custom=True), "Hidden")
            hid.location.z = -1.0
            hid.hide_render = True
        elif name in ("closure", "passthru", "plain", "plaineevee"):
            m = _emission_material("Mat", grey)
            nt = m.node_tree
            em = next(n for n in nt.nodes if n.type == "EMISSION")
            out = next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL")
            if name == "closure":
                nt.links.new(nt.nodes.new("FSClosureNode").outputs[0], out.inputs[0])
            elif name == "passthru":
                rgb = nt.nodes.new("ShaderNodeRGB")
                rgb.outputs[0].default_value = (0.5, 0.5, 0.5, 1.0)
                pn = nt.nodes.new("FSPassNode")
                nt.links.new(rgb.outputs[0], pn.inputs[0])
                nt.links.new(pn.outputs[0], em.inputs[0])
            else:
                nt.links.new(nt.nodes.new("FSPlainNode").outputs[0], em.inputs[0])
            _plane(sc, m)
        elif name in ("plainprop", "share", "mixed", "dupshare"):
            m = _emission_material("Mat", grey)
            nt = m.node_tree
            em = next(n for n in nt.nodes if n.type == "EMISSION")
            if name == "plainprop":
                # a plain node, and a custom property holding a node group
                nt.links.new(nt.nodes.new("FSPlainNode").outputs[0], em.inputs[0])
                m["fs_ref"] = bpy.data.node_groups.new("Extra", "ShaderNodeTree")
            elif name == "share":
                # a group node whose inner group a visible group node also uses
                fs = nt.nodes.new("FSRedNode")
                nt.links.new(fs.outputs[0], em.inputs[0])
                nt.nodes.new("ShaderNodeGroup").node_tree = fs.node_tree
            elif name == "mixed":
                # one plain and one group node feeding the same material
                mix = nt.nodes.new("ShaderNodeMix")
                mix.data_type = "RGBA"
                mix.inputs[0].default_value = 0.5
                nt.links.new(nt.nodes.new("FSPlainNode").outputs[0], mix.inputs[6])
                nt.links.new(nt.nodes.new("FSRedNode").outputs[0], mix.inputs[7])
                nt.links.new(mix.outputs[2], em.inputs[0])
            else:
                # two group nodes sharing one inner group (a duplicated node)
                a = nt.nodes.new("FSRedNode")
                b = nt.nodes.new("FSRedNode")
                spare = b.node_tree
                b.node_tree = a.node_tree
                bpy.data.node_groups.remove(spare)
                mix = nt.nodes.new("ShaderNodeMix")
                mix.data_type = "RGBA"
                nt.links.new(a.outputs[0], mix.inputs[6])
                nt.links.new(b.outputs[0], mix.inputs[7])
                nt.links.new(mix.outputs[2], em.inputs[0])
            _plane(sc, m)
        elif name in ("gnset", "plaingn"):
            # a visible green plane; the add-on node sits between input and output
            ob = _plane(sc, _emission_material("GMat", (0.0, 1.0, 0.0, 1.0)))
            tree = bpy.data.node_groups.new("GNTree", "GeometryNodeTree")
            tree.interface.new_socket("Geometry", in_out="INPUT",
                                      socket_type="NodeSocketGeometry")
            tree.interface.new_socket("Geometry", in_out="OUTPUT",
                                      socket_type="NodeSocketGeometry")
            gi = tree.nodes.new("NodeGroupInput")
            go = tree.nodes.new("NodeGroupOutput")
            if name == "gnset":
                src = tree.nodes.new("FSGeoSetNode")
                tree.links.new(gi.outputs[0], src.inputs[0])
            else:
                src = tree.nodes.new("FSPlainNode")
            tree.links.new(src.outputs[0], go.inputs[0])
            md = ob.modifiers.new("GN", "NODES")
            md.node_group = tree
        elif name in ("gnmat", "gn"):
            me = bpy.data.meshes.new("e")
            ob = bpy.data.objects.new("GN", me)
            sc.collection.objects.link(ob)
            mat = _emission_material("GMat", (0.0, 1.0, 0.0, 1.0)) if name == "gn" \
                else _emission_material("GMat", grey, custom=True)
            tree = bpy.data.node_groups.new("GNTree", "GeometryNodeTree")
            tree.interface.new_socket("Geometry", in_out="INPUT",
                                      socket_type="NodeSocketGeometry")
            tree.interface.new_socket("Geometry", in_out="OUTPUT",
                                      socket_type="NodeSocketGeometry")
            tree.nodes.new("NodeGroupInput")
            go = tree.nodes.new("NodeGroupOutput")
            sm = tree.nodes.new("GeometryNodeSetMaterial")
            sm.inputs["Material"].default_value = mat
            if name == "gn":
                src = tree.nodes.new("FSGeoNode")
            else:
                src = tree.nodes.new("GeometryNodeMeshCube")
                src.inputs["Size"].default_value = (3.0, 3.0, 0.1)
            tree.links.new(src.outputs[0], sm.inputs[0])
            tree.links.new(sm.outputs[0], go.inputs[0])
            md = ob.modifiers.new("GN", "NODES")
            md.node_group = tree
        elif name == "comp":
            # dark, so the add-on's invert is unmistakable (about 0.15 -> 0.85)
            _plane(sc, _emission_material("Mat", (0.02, 0.02, 0.02, 1.0)))
            if hasattr(sc, "compositing_node_group"):
                t = bpy.data.node_groups.new("Comp", "CompositorNodeTree")
                sc.compositing_node_group = t
                t.interface.new_socket("Image", in_out="OUTPUT",
                                       socket_type="NodeSocketColor")
                outn = t.nodes.new("NodeGroupOutput")
            else:
                sc.use_nodes = True
                t = sc.node_tree
                for n in list(t.nodes):
                    t.nodes.remove(n)
                outn = t.nodes.new("CompositorNodeComposite")
            rl = t.nodes.new("CompositorNodeRLayers")
            cn = t.nodes.new("FSCompNode")
            t.links.new(rl.outputs[0], cn.inputs[0])
            t.links.new(cn.outputs[0], outn.inputs[0])
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(d, name + ".blend"))


def render(d, mode, out_json, only):
    """One scenario per process, so a crash in one can't hide the others."""
    if mode == "with":
        register_addon()
    else:
        sys.path.insert(0, ROOT)
        from failsafe import engine
    result = {}
    for name in [only]:
        bpy.ops.wm.open_mainfile(filepath=os.path.join(d, name + ".blend"),
                                 load_ui=False, use_scripts=False)
        sc = bpy.context.scene
        png = os.path.join(d, "%s_%s.png" % (name, mode))
        sc.render.filepath = png
        sc.render.image_settings.file_format = "PNG"
        rec = {}
        if mode == "without":
            # #39 first, written before rendering: a render crash can't lose it.
            res = engine.run_all(bpy.context)
            rec["c39"] = [[r.status, r.message] for r in res if r.check_id == 39]
            with open(out_json, "w", encoding="utf-8") as fh:
                json.dump({name: rec}, fh)
        try:
            bpy.ops.render.render(write_still=True)
            img = bpy.data.images.load(png)
            w = img.size[0]
            px = list(img.pixels)
            i = ((img.size[1] // 2) * w + w // 2) * 4
            rec["pixel"] = [round(v, 3) for v in px[i:i + 3]]
        except Exception as exc:
            rec["render_error"] = str(exc)
        result[name] = rec
    with open(out_json, "w", encoding="utf-8") as fh:
        json.dump(result, fh)


if ARGS[0] == "build":
    build(ARGS[1])
elif ARGS[0] == "render":
    render(ARGS[1], ARGS[2], ARGS[3], ARGS[4])
