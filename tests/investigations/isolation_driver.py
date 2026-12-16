# AUDIT-01 investigation driver (TEMP, throwaway branch only).
import json, os, subprocess, sys, tempfile
import bpy
HERE = os.path.dirname(os.path.abspath(__file__))
KINDS = ("rel", "symlink", "linked", "absfluid")
MODES = ("open_orig", "open_copy", "open_copy_tree", "preread_append", "preread_link",
         "snapshot_child")


def run():
    helper = os.path.join(HERE, "isolation_child.py")
    out = {"version": list(bpy.app.version[:3]), "platform": sys.platform}

    def child(*a):
        p = subprocess.run([bpy.app.binary_path, "-b", "--factory-startup", "-P",
                            helper, "--"] + list(a), capture_output=True, timeout=900)
        return p.returncode, (p.stderr or p.stdout or b"").decode(
            "utf-8", "replace").strip().splitlines()[-4:]
    plan = [(k, m) for k in KINDS for m in MODES]
    plan += [(k, m) for k in ("rel", "linked", "linkedsim")
             for m in ("product_run_all", "product_test_render")]
    plan += [("linkedsim", m) for m in ("open_orig", "snapshot_child")]
    for kind, mode in plan:
        if True:
            root = tempfile.mkdtemp(prefix="fs_isoroot_")
            rc, tail = child("build", root, kind)
            key = kind + "/" + mode
            if rc != 0:
                out[key] = {"build_failed": rc, "tail": tail}
                continue
            j = os.path.join(tempfile.mkdtemp(prefix="fs_isoout_"), "r.json")
            rc, tail = child("exp", root, kind, mode, j)
            bl = os.path.join(root, "build_log.json")
            try:
                r = json.load(open(j, encoding="utf-8"))
            except Exception:
                r = {"error": tail}
            r["returncode"] = rc
            if os.path.exists(bl):
                r["build_log"] = json.load(open(bl))
            out[key] = r
    return out
