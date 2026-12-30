# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender side of the Linux workspace experiment. Synthetic CI input only."""
import json
import os
from pathlib import Path
import sys

import bpy


def require(ok, what):
    if not ok:
        raise RuntimeError(what)


# Reuse the linked red cube reference geometry, with an independent real cloth cache.
def generate(bpy, root):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.mesh.primitive_cube_add()
    obj = bpy.context.object
    obj.name = "LinkedCube"
    mat = bpy.data.materials.new("Red")
    mat.use_nodes = True
    tree = mat.node_tree
    tree.nodes.clear()
    emit = tree.nodes.new("ShaderNodeEmission")
    emit.inputs["Color"].default_value = (1, 0, 0, 1)
    tree.links.new(emit.outputs[0], tree.nodes.new("ShaderNodeOutputMaterial").inputs[0])
    obj.data.materials.append(mat)
    bpy.ops.wm.save_as_mainfile(filepath=str(root / "part.blend"))
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene["fixture_id"] = "AUDIT01"
    with bpy.data.libraries.load(str(root / "part.blend"), link=True) as (_, lib):
        lib.objects = ["LinkedCube"]
    scene.collection.objects.link(lib.objects[0])
    camera = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
    scene.collection.objects.link(camera)
    camera.location.z = 6
    camera.data.type = "ORTHO"
    camera.data.ortho_scale = 4
    scene.camera = camera
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 1
    scene.cycles.use_denoising = False
    scene.render.film_transparent = True
    scene.render.resolution_x = scene.render.resolution_y = 32
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.view_settings.view_transform = "Standard"
    lib.objects[0].library.filepath = "//part.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(root / "main.blend"), relative_remap=False)
    bpy.ops.mesh.primitive_plane_add(location=(8, 0, 3))
    plane = bpy.context.object
    plane.name = "CachePlane"
    plane.hide_render = True
    pc = plane.modifiers.new("Cloth", "CLOTH").point_cache
    pc.frame_end = 20
    pc.use_disk_cache = True
    for n in range(1, 21):
        scene.frame_set(n)
    scene.frame_set(1)
    bpy.ops.wm.save_mainfile()


def inspect(root):
    scene = bpy.context.scene
    obj = scene.objects.get("LinkedCube")
    require(scene.get("fixture_id") == "AUDIT01" and obj and obj.data and
            obj.library and not obj.is_missing and len(obj.data.vertices) == 8 and
            obj.library.filepath == "//part.blend" and
            Path(bpy.path.abspath(obj.library.filepath)).resolve() == root / "part.blend",
            "relative library did not resolve to the staged cube")
    pc = scene.objects["CachePlane"].modifiers["Cloth"].point_cache
    frames = [f for f in root.rglob("*.bphys") if f.stat().st_size]
    print("A01 linked cube, cloth disk flag, nonempty frames", pc.use_disk_cache,
          len(frames), flush=True)
    require(pc.use_disk_cache and len(frames) >= 2, "missing cache")


def main():
    mode = sys.argv[-1]
    require(os.getenv("GITHUB_ACTIONS") == "true" and
            os.getenv("GITHUB_REF_NAME") == "fs-ci-a01-linux-01" and
            bpy.app.version[:3] == (5, 2, 3), "wrong experiment or Blender version")
    root = Path.cwd() / "project"
    png = Path(os.environ["FS_TR_PNG"])
    if mode == "control":
        generate(bpy, root)
        inspect(root)
        scene = bpy.context.scene
        bpy.ops.render.render(write_still=False)
        bpy.data.images["Render Result"].save_render(str(png), scene=scene)
    else:
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
        from failsafe import engine, protect, test_render
        require(protect.already_contained(), "outside protection missing")
        require(Path(bpy.data.filepath) == root / "main.blend", "unexpected input")
        inspect(root)
        results = engine.run_all(bpy.context)
        errors = [r.check_id for r in results if engine.CHECK_INTERNAL_ERROR_MSG in r.message]
        print("A01 C05 scan rows", len(results), "internal errors", errors, flush=True)
        require(results and not errors, "scan failed")
        temp = Path(bpy.app.tempdir).resolve()
        require(temp.parent == Path(os.environ["TMPDIR"]) and temp.is_dir(),
                "Blender didn't create its own private session folder")
        with (temp / "session-witness").open("xb") as f:
            f.write(b"owned CI marker")
        print("A01_READY " + json.dumps([os.getpid(), str(temp)]), flush=True)
        decision = sys.stdin.readline().strip()
        if mode == "cancel" and decision == "cancel":
            print("A01 cancellation acknowledged before render", flush=True)
            return
        require(mode == decision == "normal", "unexpected command")
        # The exact C05 render body from the checked-out extension, never project code.
        body = {"__name__": "__main__"}
        exec(test_render._CHILD, body)
        require(body["res"].get("ok"), "C05 frame failed")
    img = bpy.data.images.load(str(png), check_existing=False)
    pixels = img.pixels[:]
    require(len(pixels) == 4096 and pixels[528*4] > .75 and
            pixels[528*4+1] < .05 and pixels[528*4+3] > .5 and pixels[3] < .5,
            "expected red center and transparent background")
    mask = bytes(int(a > .5) for a in pixels[3::4])
    import hashlib
    print("A01_FRAME " + hashlib.sha256(mask).hexdigest(), flush=True)


if __name__ == "__main__":
    main()
