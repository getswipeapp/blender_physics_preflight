# SPDX-License-Identifier: GPL-3.0-or-later
"""CACHE-10 upload manifest and CACHE-09 job-copy verification.

``build`` (inside Blender) lists every file a render of a frame range reads: the
.blend, linked libraries, external files (every UDIM tile and every image-sequence
frame the render reads) and, for each disk cache, exactly the cache frames that
range reads. Each file gets its size and SHA-256. Required files that are missing,
and paths that can't be resolved, are listed separately; they are never dropped.

``verify`` checks a copy of the project, either a folder (a farm job copy, a synced
share) or a .zip upload, against a manifest. It gives one verdict per path:
"verified", "missing", "changed" or "unverified" (could not be read). It needs
only the Python standard library, so a render node can run it without Blender:

    python3 manifest.py verify upload_manifest.json /path/to/job/copy
    python3 manifest.py verify upload_manifest.json upload.zip

Exit codes (both modes): 0 complete / every file verified, 1 something missing or
changed, 2 something couldn't be verified, 3 usage error.

Building reads files only. It never changes the scene or the .blend; the only file
written is the manifest the user asked for.
"""
import hashlib
import json
import os
import re
import sys
import zipfile

FORMAT = "failsafe-upload-manifest"
VERSION = 1
CHUNK = 1 << 20

EXIT_OK, EXIT_BAD, EXIT_UNVERIFIED, EXIT_USAGE = 0, 1, 2, 3

V_VERIFIED = "verified"
V_MISSING = "missing"
V_CHANGED = "changed"
V_UNVERIFIED = "unverified"

_LEADING_INT = re.compile(r"^(-?\d+)")


# ------------------------------------------------------------------ hashing --

def _sha256_stream(fh):
    h = hashlib.sha256()
    n = 0
    while True:
        b = fh.read(CHUNK)
        if not b:
            break
        h.update(b)
        n += len(b)
    return h.hexdigest(), n


def sha256_file(path):
    """(hexdigest, size), or None if the file can't be read or changed while it was
    read (a torn read is never trusted)."""
    try:
        st0 = os.stat(path)
        with open(path, "rb") as fh:
            digest, n = _sha256_stream(fh)
        st1 = os.stat(path)
    except OSError:
        return None
    if n != st0.st_size or st1.st_size != st0.st_size or st1.st_mtime_ns != st0.st_mtime_ns:
        return None
    return digest, n


# ------------------------------------------------------- frame arithmetic --

def token_frame(tok):
    """The frame number of a cache coverage token: an int frame, ``"0003/pVel"``
    (fluid UNI grid) or ``"00001_00000"`` (Geometry Nodes); None if it has none."""
    if isinstance(tok, bool):
        return None
    if isinstance(tok, int):
        return tok
    m = _LEADING_INT.match(str(tok))
    return int(m.group(1)) if m else None


def cache_frames_read(cache_frames, render_frames):
    """The cache frames a render of ``render_frames`` reads, given the frames the
    cache stores. Before the first cache frame nothing is read (the sim is at rest).
    After the last frame Blender holds the last one. In between it reads the stored
    frames bracketing the time, which covers frame-step caches and subframe
    interpolation."""
    fr = sorted(set(cache_frames))
    if not fr:
        return set()
    import bisect
    out = set()
    for t in render_frames:
        if t < fr[0]:
            continue
        if t >= fr[-1]:
            out.add(fr[-1])
            continue
        i = bisect.bisect_right(fr, t) - 1
        out.add(fr[i])
        if fr[i] != t:
            out.add(fr[i + 1])
    return out


def render_times(scene_start, scene_end, step=1, motion_blur=False):
    """The times a render of the range evaluates. With motion blur the neighbouring
    frames are included, since the shutter reaches toward them."""
    frames = set(range(scene_start, scene_end + 1, max(1, step)))
    if motion_blur:
        frames |= {f - 1 for f in frames} | {f + 1 for f in frames}
    return frames


# ---------------------------------------------------------------- building --

def _key(abspath, blend_dir):
    """The manifest key: the POSIX path relative to the .blend's folder when the
    file is inside it, else the absolute path (flagged ``outside``)."""
    ap = os.path.normpath(abspath)
    if blend_dir:
        try:
            rel = os.path.relpath(ap, blend_dir)
        except ValueError:          # another drive on Windows
            rel = None
        if rel is not None and not rel.startswith(".."):
            return rel.replace(os.sep, "/"), False
    return ap.replace(os.sep, "/"), True


def build(context=None, frame_start=None, frame_end=None):
    """The upload manifest for a render of the open scene (and every scene it
    depends on) over ``frame_start..frame_end`` (default: the scene's range)."""
    import bpy
    from . import cache_inspect as ci
    from . import checks_render as cr
    from . import engine
    from . import location

    context = context or bpy.context
    scene = context.scene
    fs = scene.frame_start if frame_start is None else int(frame_start)
    fe = scene.frame_end if frame_end is None else int(frame_end)
    # AUDIT-01: in a protected scan, the ORIGINAL project (the files to upload);
    # every path below is mapped back to it before it is keyed and hashed.
    blend = location.blend_filepath()
    blend_dir = os.path.dirname(blend) if blend else ""
    times = render_times(fs, fe, scene.frame_step,
                         bool(getattr(scene.render, "use_motion_blur", False)))
    files, missing, unknown = [], [], []
    seen = set()
    # Every project file and cache folder this manifest names, present or not:
    # writing the manifest may never land on, or in, any of them (AUDIT-01).
    guard_files, guard_dirs = [], []

    def add(kind, owner, abspath, frame=None):
        if abspath is None:
            return
        abspath = location.to_original(abspath)
        guard_files.append(abspath)
        key, outside = _key(abspath, blend_dir)
        if key in seen:
            return
        seen.add(key)
        rec = {"path": key, "kind": kind, "owner": owner}
        if frame is not None:
            rec["frame"] = frame
        if outside:
            rec["outside"] = True
        try:
            present = location.isfile(abspath)
        except OSError:
            present = None
        if present is None:
            rec["reason"] = "could not be checked"
            unknown.append(rec)
            return
        if not present:
            missing.append(rec)
            return
        got = location.sha256(abspath)
        if got is None:
            rec["reason"] = "could not be read (or changed while being read)"
            unknown.append(rec)
            return
        rec["sha256"], rec["size"] = got
        files.append(rec)

    if not blend:
        unknown.append({"path": "", "kind": "blend", "owner": "",
                        "reason": "the .blend isn't saved"})
    else:
        add("blend", os.path.basename(blend), blend)
    for lib in bpy.data.libraries:
        if getattr(lib, "packed_file", None) is not None:
            continue
        p = cr._abs(lib.filepath)
        if p is None:
            unknown.append({"path": lib.filepath, "kind": "library", "owner": lib.name,
                            "reason": "relative path in an unsaved .blend"})
        else:
            add("library", lib.name, p)
    # External files: evaluate per rendered scene so sequence frames follow the range.
    scenes = engine.render_dependency_scenes(scene)

    class _Ctx:
        pass
    for sc in scenes:
        c = _Ctx()
        c.scene = _RangeScene(sc, fs, fe) if sc == scene else sc
        for kind, idb, label, raw, seq_unknown in cr.external_paths(c):
            p = cr._abs(raw, getattr(idb, "library", None))
            owner = "%s '%s'%s" % (kind, idb.name, label)
            if p is None:
                unknown.append({"path": raw, "kind": kind.lower(), "owner": owner,
                                "reason": "relative path in an unsaved .blend"})
                continue
            if seq_unknown:
                unknown.append({"path": _key(location.to_original(p), blend_dir)[0],
                                "kind": kind.lower(),
                                "owner": owner, "reason": "which sequence frames the "
                                "render reads couldn't be determined"})
            add(kind.lower().replace(" ", "_"), owner, p)
    # Caches: exactly the frames the range reads, per cache (and fluid stage).
    for rec in ci.iter_hashable_cache_files(scenes):
        if getattr(rec, "cache_dir", None):
            guard_dirs.append(location.to_original(rec.cache_dir))
        present = {}
        for tok, _idx, path in rec.files:
            present.setdefault(tok, path)
        req = list(rec.required) or list(present)
        frames_known = [token_frame(t) for t in req]
        int_frames = [f for f in frames_known if f is not None]
        needed = cache_frames_read(int_frames, times)
        for tok in sorted(set(req) | set(present), key=lambda t: (str(type(t)), str(t))):
            f = token_frame(tok)
            if f is not None and f not in needed:
                continue
            if tok in present:
                add("cache", rec.identity, present[tok], f)
            elif tok in req:
                missing.append({"path": "%s (frame %s)" % (
                    _key(location.to_original(rec.cache_dir), blend_dir)[0], tok),
                    "kind": "cache",
                    "owner": rec.identity, "frame": f})
    return {
        "format": FORMAT, "version": VERSION,
        "blend": os.path.basename(blend) if blend else "",
        "scene": scene.name, "frame_range": [fs, fe],
        "motion_blur": bool(getattr(scene.render, "use_motion_blur", False)),
        "files": sorted(files, key=lambda r: r["path"]),
        "missing": missing, "unknown": unknown,
        "total_bytes": sum(r["size"] for r in files),
        "_guard": (guard_files, guard_dirs),
    }


class _RangeScene:
    """The scene seen with another frame range (for image-sequence frames)."""

    def __init__(self, scene, fs, fe):
        self._s = scene
        self.frame_start = fs
        self.frame_end = fe

    def __getattr__(self, name):
        return getattr(self._s, name)


def build_exit(manifest):
    if manifest["missing"]:
        return EXIT_BAD
    if manifest["unknown"]:
        return EXIT_UNVERIFIED
    return EXIT_OK


def dumps(manifest):
    return json.dumps({k: v for k, v in manifest.items() if not k.startswith("_")},
                      indent=1, sort_keys=True, ensure_ascii=True)


def write(manifest, path):
    """Write the manifest, never over anything (AUDIT-01).

    Inside a protected scan ``path`` is in the scan's own fresh output folder:
    created exclusively, never through a link. Anywhere else it goes through the
    same guarded export as the protected scan's manifest: written completely in
    a throwaway folder of Failsafe's own, then published at ``path`` only if
    nothing exists there and it isn't a project file or inside a cache folder the
    manifest names (an earlier version followed a link at ``path + ".tmp"`` and
    could overwrite a .blend). Raises OSError (incl. a refusal) if not written.
    Returns where the complete manifest is."""
    from . import location
    data = dumps(manifest) + "\n"
    if location.mapped():
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL |
                     getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0), 0o644)
        with os.fdopen(fd, "w", encoding="ascii", newline="\n") as fh:
            fh.write(data)
        return path
    from . import protect
    gf, gd = manifest.get("_guard") or ([], [])
    work = protect.new_workdir("manifest")
    try:
        src = os.path.join(work, "manifest.json")
        with open(src, "x", encoding="ascii", newline="\n") as fh:
            fh.write(data)
        try:
            return protect.export_file(src, path, files=gf, dirs=gd)
        except protect.Refused as exc:
            raise OSError("not written: %s" % exc.reason)
    finally:
        mark = list(protect.CLEANUP_LEFT)
        if not protect.rmtree_force(work):
            left = [x for x in protect.CLEANUP_LEFT if x not in mark] or [work]
            sys.stderr.write("Failsafe: warning: throwaway files were left in place "
                             "because they could not be removed safely: %s\n"
                             % "; ".join(left[:5]))


# -------------------------------------------------------------- verifying --

def load(path):
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ValueError("not a Failsafe upload manifest")
    if data.get("version") != VERSION:
        raise ValueError("unsupported manifest version %r" % data.get("version"))
    if not isinstance(data.get("files"), list):
        raise ValueError("manifest has no file list")
    return data


class _Folder:
    def __init__(self, root):
        self.root = root

    def open(self, key, outside):
        p = key if outside else os.path.join(self.root, *key.split("/"))
        if not os.path.isfile(p):
            return None
        return open(p, "rb")


class _Zip:
    """A .zip upload. Entries may sit under one top-level folder (as most zip tools
    write them); that prefix is detected once."""

    def __init__(self, path):
        self.z = zipfile.ZipFile(path)
        names = [n for n in self.z.namelist() if not n.endswith("/")]
        self.names = set(names)
        tops = {n.split("/", 1)[0] for n in names if "/" in n}
        self.prefix = ""
        if len(tops) == 1 and all("/" in n for n in names):
            self.prefix = tops.pop() + "/"

    def open(self, key, outside):
        if outside:
            return None
        for cand in (key, self.prefix + key):
            if cand in self.names:
                return self.z.open(cand)
        return None


def verify(manifest, root):
    """Per-path verdicts for a copy at ``root`` (a folder or a .zip). Returns
    ``(exit_code, results)`` where each result is ``{"path", "verdict", "detail"}``.
    The manifest's own ``missing``/``unknown`` entries are carried over as
    ``missing``/``unverified``, so an incomplete manifest never verifies clean."""
    store = _Zip(root) if (os.path.isfile(root) and zipfile.is_zipfile(root)) else _Folder(root)
    results = []
    for rec in manifest["files"]:
        key = rec.get("path", "")
        outside = bool(rec.get("outside"))
        if outside and isinstance(store, _Zip):
            results.append({"path": key, "verdict": V_UNVERIFIED, "detail": "an absolute "
                            "path outside the project can't be in the zip; check it on "
                            "the render machine"})
            continue
        try:
            fh = store.open(key, outside)
        except (OSError, RuntimeError, zipfile.BadZipFile) as exc:
            results.append({"path": key, "verdict": V_UNVERIFIED, "detail": str(exc)})
            continue
        if fh is None:
            results.append({"path": key, "verdict": V_MISSING, "detail": "not found here"})
            continue
        try:
            with fh:
                digest, size = _sha256_stream(fh)
        except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
            results.append({"path": key, "verdict": V_UNVERIFIED, "detail": str(exc)})
            continue
        if size != rec.get("size") or digest != rec.get("sha256"):
            results.append({"path": key, "verdict": V_CHANGED,
                            "detail": "size %s -> %s" % (rec.get("size"), size)
                            if size != rec.get("size") else "contents differ (SHA-256)"})
        else:
            results.append({"path": key, "verdict": V_VERIFIED, "detail": ""})
    for rec in manifest.get("missing", []):
        results.append({"path": rec.get("path", ""), "verdict": V_MISSING,
                        "detail": "already missing when the manifest was made"})
    for rec in manifest.get("unknown", []):
        results.append({"path": rec.get("path", ""), "verdict": V_UNVERIFIED,
                        "detail": rec.get("reason", "")})
    verdicts = {r["verdict"] for r in results}
    if verdicts & {V_MISSING, V_CHANGED}:
        code = EXIT_BAD
    elif V_UNVERIFIED in verdicts or not results:
        code = EXIT_UNVERIFIED
    else:
        code = EXIT_OK
    return code, results


def verify_report(manifest, results, code, root, as_json=False):
    if as_json:
        counts = {}
        for r in results:
            counts[r["verdict"]] = counts.get(r["verdict"], 0) + 1
        return json.dumps({"tool": "failsafe", "mode": "verify-manifest", "root": root,
                           "blend": manifest.get("blend", ""), "exit": code,
                           "counts": counts, "results": results},
                          indent=1, ensure_ascii=True)
    label = {V_VERIFIED: "verified here", V_MISSING: "MISSING here",
             V_CHANGED: "CHANGED here", V_UNVERIFIED: "couldn't verify"}
    lines = ["Failsafe job-copy verification", "Manifest for: %s (frames %s)" % (
        manifest.get("blend", "?"), "-".join(str(x) for x in manifest.get("frame_range", []))),
        "Checked at: %s" % root, "=" * 68]
    order = {V_MISSING: 0, V_CHANGED: 1, V_UNVERIFIED: 2, V_VERIFIED: 3}
    for r in sorted(results, key=lambda r: (order[r["verdict"]], r["path"])):
        lines.append("[%s] %s%s" % (label[r["verdict"]], r["path"],
                                    ("  (%s)" % r["detail"]) if r["detail"] else ""))
    lines.append("=" * 68)
    lines.append("Overall: %s" % {EXIT_OK: "every file verified",
                                  EXIT_BAD: "files missing or changed",
                                  EXIT_UNVERIFIED: "some files couldn't be verified"}[code])
    return "\n".join(lines)


def _main(argv):
    """``python3 manifest.py verify <manifest.json> <folder-or-zip> [--json]``."""
    args = [a for a in argv if a != "--json"]
    if len(args) != 3 or args[0] != "verify":
        sys.stderr.write(__doc__)
        return EXIT_USAGE
    try:
        man = load(args[1])
    except (OSError, ValueError) as exc:
        sys.stderr.write("Failsafe: %s\n" % exc)
        return EXIT_USAGE
    if not os.path.exists(args[2]):
        sys.stderr.write("Failsafe: no such folder or zip: %s\n" % args[2])
        return EXIT_USAGE
    code, res = verify(man, args[2])
    sys.stdout.write(verify_report(man, res, code, args[2], "--json" in argv) + "\n")
    return code


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
