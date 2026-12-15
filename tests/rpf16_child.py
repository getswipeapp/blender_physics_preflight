# SPDX-License-Identifier: GPL-3.0-or-later
"""RPF-16 memory ground truth helper, run in child Blenders by
run_tests.memory_floor_tests.

    blender -b --factory-startup -P tests/rpf16_child.py -- <empty|byte|float|mesh> <dir> <out.json>

Builds one scene, records Failsafe's memory floor and check #41, renders one 16x16
Cycles CPU frame, and records this process's PEAK memory (peak RSS on macOS/Linux,
peak working set on Windows). One case per process, so the peaks compare. Writes
only inside <dir>.
"""
import json
import os
import sys

import bpy

ARGS = sys.argv[sys.argv.index("--") + 1:]
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from failsafe import engine as fs_engine, checks_render as cr  # noqa: E402

CASE, D, OUT = ARGS[0], ARGS[1], ARGS[2]


def peak_bytes():
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        class PMC(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                        ("PeakWorkingSetSize", ctypes.c_size_t),
                        ("WorkingSetSize", ctypes.c_size_t),
                        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                        ("PagefileUsage", ctypes.c_size_t),
                        ("PeakPagefileUsage", ctypes.c_size_t)]
        c = PMC()
        c.cb = ctypes.sizeof(PMC)
        k32 = ctypes.WinDLL("kernel32")
        psapi = ctypes.WinDLL("psapi")
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC),
                                               wintypes.DWORD]
        psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(c), c.cb)
        return int(c.PeakWorkingSetSize)
    import resource
    r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(r) if sys.platform == "darwin" else int(r) * 1024


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.samples = 1
    sc.cycles.device = "CPU"
    sc.render.resolution_x = sc.render.resolution_y = 16
    sc.render.resolution_percentage = 100
    cd = bpy.data.cameras.new("C")
    cam = bpy.data.objects.new("Cam", cd)
    sc.collection.objects.link(cam)
    cam.location = (0.0, 0.0, 5.0)
    sc.camera = cam
    m = bpy.data.materials.new("M")
    try:
        m.use_nodes = True
    except Exception:
        pass
    nt = m.node_tree
    if CASE in ("byte", "float"):
        f = os.path.join(D, CASE + (".exr" if CASE == "float" else ".png"))
        src = bpy.data.images.new("src", 4096, 4096, alpha=True,
                                  float_buffer=(CASE == "float"))
        src.generated_type = "COLOR_GRID"
        src.filepath_raw = f
        src.file_format = "OPEN_EXR" if CASE == "float" else "PNG"
        src.save()
        bpy.data.images.remove(src)
        img = bpy.data.images.load(f)
        t = nt.nodes.new("ShaderNodeTexImage")
        t.image = img
        bsdf = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
        nt.links.new(t.outputs[0], bsdf.inputs[0])
    if CASE == "mesh":
        bpy.ops.mesh.primitive_grid_add(x_subdivisions=1000, y_subdivisions=1000,
                                        size=2.0)
        ob = bpy.context.active_object
    else:
        me = bpy.data.meshes.new("P")
        me.from_pydata([(-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0)], [],
                       [(0, 1, 2, 3)])
        me.uv_layers.new()
        ob = bpy.data.objects.new("P", me)
        sc.collection.objects.link(ob)
    ob.data.materials.append(m)
    floor, _imgs, mesh_b = cr.memory_floor(sc)
    res = fs_engine.run_all(bpy.context)
    rec = {"case": CASE, "floor": floor, "mesh_floor": mesh_b,
           "c41": [[r.status, r.message] for r in res if r.check_id == 41]}
    sc.render.filepath = os.path.join(D, CASE + "_r.png")
    sc.render.image_settings.file_format = "PNG"
    bpy.ops.render.render(write_still=True)
    rec["peak"] = peak_bytes()
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(rec, fh)


main()
