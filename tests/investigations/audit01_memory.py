# SPDX-License-Identifier: GPL-3.0-or-later
"""One synthetic scene. No Failsafe imports, no fallback to the disk original."""
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys


def check(ok, why):
    if not ok:
        raise RuntimeError(why)


def generate(bpy, root):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.mesh.primitive_cube_add()
    obj = bpy.context.object
    obj.name = "MemoryCube"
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
    scene["memory_test_id"] = "AUDIT01"
    with bpy.data.libraries.load(str(root / "part.blend"), link=True) as (_, lib):
        lib.objects = ["MemoryCube"]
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
    return {"made": True}


def inspect_scene(bpy, path, control):
    check("FINISHED" in bpy.ops.wm.open_mainfile(filepath=path, load_ui=False,
                                                 use_scripts=False), "open failed")
    scene = bpy.context.scene
    check(scene.get("memory_test_id") == "AUDIT01", "wrong scene")
    cube = scene.objects.get("MemoryCube")
    linked = bool(cube and cube.library and not cube.is_missing and cube.data
                  and not cube.data.is_missing and len(cube.data.vertices) == 8
                  and cube.library.filepath == "//part.blend")
    result = {"scene": True, "relative_cube": linked, "frame": False}
    if not linked:
        return result
    check("FINISHED" in bpy.ops.render.render(write_still=False), "render failed")
    image = bpy.data.images["Render Result"]
    if control:
        # Independently check a disk reference. The memory path may not do this.
        out = Path.cwd() / "reference.png"
        image.save_render(str(out), scene=scene)
        image = bpy.data.images.load(str(out))
    px = image.pixels[:]
    if len(px) == 32 * 32 * 4:
        mask = bytes(int(a > .5) for a in px[3::4])
        center = (16 * 32 + 16) * 4
        result.update(frame=bool(px[center] > .75 and px[center+1] < .05
                                 and mask[528] and not mask[0]), mask=hashlib.sha256(mask).hexdigest())
    return result


def blender(mode, arg):
    import bpy
    check(tuple(bpy.app.version) == (5, 2, 3), "wrong build")
    if mode == "create":
        return generate(bpy, Path(arg))
    if mode == "buffer":
        # Public add-on interfaces. No internal pointers or patched Blender.
        main, part = Path(arg) / "main.blend", Path(arg) / "part.blend"
        try:
            with bpy.data.libraries.load(io.BytesIO(part.read_bytes())) as (src, _):
                library = "MemoryCube" in src.objects
        except Exception as exc:
            library = str(exc)[:180]
        try:
            result = inspect_scene(bpy, io.BytesIO(main.read_bytes()), False)
        except Exception as exc:
            result = {"error": str(exc)[:180]}
        return dict(result, library_buffer=library)
    return inspect_scene(bpy, arg, mode == "control")


def experiment():
    root = Path.cwd() / "fixture"
    root.mkdir()
    cmd = [os.environ["BLENDER"], "-b", "--factory-startup", "-Y",
           "--python-exit-code", "1", "-P", str(Path(__file__).resolve()), "--"]

    def run(mode, arg, **kwargs):
        r = subprocess.run(cmd + [mode, str(arg)], capture_output=True, timeout=80, **kwargs)
        lines = r.stdout.decode(errors="replace").splitlines()
        rows = [json.loads(s[7:]) for s in lines if s.startswith("RESULT ")]
        check(not r.returncode and len(rows) == 1,
              (mode, r.returncode, lines[-8:], r.stderr[-400:]))
        print("OBSERVED", mode, rows[0], flush=True)
        return rows[0]

    def snapshot():
        return {p: (p.stat().st_ino, p.stat().st_mtime_ns, p.stat().st_mode,
                    hashlib.sha256(p.read_bytes()).digest() if p.is_file() else None)
                for p in [root, *root.rglob("*")]}

    run("create", root)
    before = snapshot()
    try:
        ref = run("control", root / "main.blend")
        check(ref.get("frame"), "invalid linked control")
        direct = run("buffer", root)
        data = (root / "main.blend").read_bytes()
        if sys.platform == "linux":
            with os.fdopen(os.memfd_create("main.blend"), "w+b") as f:
                f.write(data)
                f.seek(0)
                fd = f.fileno()
                native = run("memfd", "/proc/self/fd/%d" % fd, pass_fds=(fd,))
        else:
            native = run("pipe", "/dev/fd/0", input=data)
    finally:
        unchanged = snapshot() == before
        print("FIXTURE_UNCHANGED", unchanged, flush=True)
        check(unchanged, "fixture changed")
    matched = any(r.get("frame") and r.get("mask") == ref["mask"] for r in (direct, native))
    print("MEMORY_FRAME_MATCH", matched, flush=True)
    check(matched, "no verified matching linked frame from memory")


if __name__ == "__main__":
    if "--" in sys.argv:
        mode, arg = sys.argv[-2:]
        try:
            record = blender(mode, arg)
        except Exception as exc:
            if mode in ("create", "control"):
                raise
            record = {"error": str(exc)[:280]}
        print("RESULT " + json.dumps(record), flush=True)
    else:
        check(os.getenv("RUNNER_ENVIRONMENT") == "github-hosted" and
              os.getenv("GITHUB_REPOSITORY") == "getswipeapp/blender_physics_preflight" and
              os.getenv("GITHUB_REF_NAME") == "fs-ci-a01-memory-01", "CI fixture only")
        experiment()
