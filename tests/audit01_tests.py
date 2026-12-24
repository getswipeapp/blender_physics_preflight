# SPDX-License-Identifier: GPL-3.0-or-later
"""AUDIT-01 regression groups (imported by tests/run_tests.py).

* ``audit01_unit_tests``     the protection's building blocks, no Blender child;
* ``audit01_runtime_tests``  the containment on THIS machine: the probe, its
                             deliberately broken variants, fast refusal, cleanup;
* ``audit01_scan_tests``     the protected scan end to end on real projects
                             (unbaked caches, nested and absolute libraries,
                             absolute caches, every cache kind, check-by-check
                             equivalence incl. #30/#35/#36, CLI, batch, manifest);
* ``audit01_snapshot_tests`` requirement 3: the in-session copy across cache
                             kinds, and PHYS-04a / the test render contained.

Every group returns the same number of rows on every OS and version (a row that
doesn't apply passes with "n/a"), so the inventory count is fixed.
"""
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import types

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CHILD = os.path.join(HERE, "audit01_child.py")
IS_WIN = os.name == "nt"
IS_LINUX = sys.platform.startswith("linux")


def _rows(prefix):
    out = []

    def add(label, ok, got, want):
        out.append(("AUDIT-01 %s %s" % (prefix, label), bool(ok), got, want))
    return out, add


def walk(root):
    snap = {}
    for dp, _dns, fns in os.walk(root):
        for f in fns:
            p = os.path.join(dp, f)
            st = os.lstat(p)
            with open(p, "rb") as fh:
                h = hashlib.sha256(fh.read()).hexdigest()[:16]
            snap[os.path.relpath(p, root).replace(os.sep, "/")] = (
                st.st_size, st.st_mtime_ns, h)
    return snap


def changes(a, b):
    return sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))


def build(mode, d):
    """Build a fixture project in a child Blender; returns its summary."""
    os.makedirs(d, exist_ok=True)
    out = os.path.join(os.path.dirname(d), os.path.basename(d) + "_%s.json" % mode)
    p = subprocess.run([bpy.app.binary_path, "-b", "--factory-startup", "-P", CHILD,
                        "--", mode, d, out], capture_output=True, timeout=900)
    try:
        with open(out, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {"ok": False, "error": (p.stderr or p.stdout or b"").decode(
            "utf-8", "replace")[-600:]}


def plain_open(blend, frames=0):
    """The UNPROTECTED control: a plain Blender opens ``blend`` (a throwaway copy)."""
    expr = ("import bpy\nsc = bpy.context.scene\n"
            "for f in range(sc.frame_current, sc.frame_current + %d):\n"
            "    sc.frame_set(f)\n" % frames)
    subprocess.run([bpy.app.binary_path, "-b", "--factory-startup", "-Y", blend,
                    "--python-expr", expr], capture_output=True, timeout=600)


def leftovers():
    """Throwaway folders THIS process made that still exist."""
    from failsafe import protect
    return sorted(n for n in os.listdir(protect.work_base())
                  if n.startswith(protect.WORK_PREFIX) and
                  _owner(os.path.join(protect.work_base(), n)) == os.getpid())


def _owner(p):
    from failsafe import protect
    rec = protect._owned_record(p)
    return rec[0] if rec and rec[0] == os.getpid() else -1


# ======================================================================== unit
def audit01_unit_tests():
    from failsafe import protect, location, cli, batch, protected_scan as ps
    out, add = _rows("unit")
    tmp = tempfile.mkdtemp(prefix="fs_a01u_")
    try:
        # versions and platform
        try:
            protect.check_version((3, 6))
            v_old = "accepted"
        except protect.Refused as exc:
            v_old = exc.reason
        add("an unmeasured Blender version refuses", "3.6" in v_old, v_old,
            "refused, naming 3.6")
        try:
            protect.check_version(tuple(bpy.app.version[:3]))
            v_now = "accepted"
        except protect.Refused as exc:
            v_now = exc.reason
        add("this (measured) Blender version is accepted", v_now == "accepted", v_now,
            "accepted")
        # AUDIT-01 review finding 1: only EXACT measured builds. A synthetic patch
        # release of every measured family, and a version without its patch number,
        # must refuse (the 76daf2b code accepted them: it compared major.minor).
        loose = []
        for mv in sorted(protect.SUPPORTED_BLENDER):
            for cand in ((mv[0], mv[1], 999), (mv[0], mv[1], mv[2] + 1), mv[:2]):
                try:
                    protect.check_version(cand)
                    loose.append(cand)
                except protect.Refused:
                    pass
        add("an unmeasured PATCH release (e.g. 5.2.999) or a version without its "
            "patch number refuses; only exact measured builds pass",
            not loose and all(len(v) == 3 for v in protect.SUPPORTED_BLENDER),
            loose or sorted(protect.SUPPORTED_BLENDER), "none accepted")
        try:
            mech = protect.mechanism()
        except protect.Refused as exc:
            mech = "refused: " + exc.reason
        want = {"linux": "landlock", "darwin": "sandbox", "win32": "appcontainer"}
        add("this CI machine has the measured containment",
            want[protect.platform_key()] in str(mech).lower(), mech,
            want[protect.platform_key()])
        # relative paths
        h = os.path.join(tmp, "proj", "shot.blend")
        add("rel_resolve: '//' paths resolve next to their holder; absolute -> None",
            protect.rel_resolve(h, "//../lib/x.blend") == os.path.normpath(
                os.path.join(tmp, "lib", "x.blend"))
            and protect.rel_resolve(h, os.path.join(tmp, "x.blend")) is None
            and protect.rel_resolve(h, "") is None,
            protect.rel_resolve(h, "//../lib/x.blend"), "resolved / None")
        # copy_checked
        copy_root = protect.new_workdir("copycontrol")
        src = os.path.join(tmp, "src.bin")
        with open(src, "wb") as fh:
            fh.write(os.urandom(3 << 20))
        sig, sha = protect.copy_checked(src, os.path.join(copy_root, "c", "dst.bin"))
        with open(os.path.join(copy_root, "c", "dst.bin"), "rb") as fh:
            same = hashlib.sha256(fh.read()).hexdigest() == sha
        with open(src, "rb") as fh:
            same = same and hashlib.sha256(fh.read()).hexdigest() == sha
        add("copy_checked copies byte-identically and reports the SHA-256", same,
            same, True)
        # AUDIT-01 review finding 2: a same-size rewrite with the mtime restored
        # keeps the metadata signature (shown here, so the row discriminates) but
        # must be seen by Project.changed() for a closure file AND a cache file.
        pj = os.path.join(tmp, "pj")
        os.makedirs(os.path.join(pj, "cache"))
        bf, cf = os.path.join(pj, "a.blend"), os.path.join(pj, "cache", "f.bphys")
        for f in (bf, cf):
            with open(f, "wb") as fh:
                fh.write(b"A" * 4096)
            # Whole-second times: macOS can only SET times to the microsecond, so
            # a nanosecond mtime couldn't be restored exactly (CI, 5.0.1 macOS).
            # Anyone rewriting a file can pick such a time just as easily.
            os.utime(f, ns=(1700000000 * 10**9, 1700000000 * 10**9))
        proj = ps.Project(os.path.join(copy_root, "pjw"), bf)
        proj.sigs[bf] = protect.copy_checked(bf, os.path.join(copy_root, "pjw", "a.blend"))[0]
        proj.tree_sigs[os.path.join(pj, "cache")] = protect.mirror_tree(
            os.path.join(pj, "cache"), os.path.join(copy_root, "pjw", "cache"))
        clean = proj.changed()

        meta_diag = []

        def same_size_rewrite(f):
            st = os.stat(f)
            with open(f, "r+b") as fh:
                fh.seek(st.st_size // 2)
                fh.write(b"B")
            for _i in range(3):       # some file systems need the restore repeated
                os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))
                if protect._sig(st) == protect._sig(os.stat(f)):
                    return True
            meta_diag.append((os.path.basename(f), protect._sig(st),
                              protect._sig(os.stat(f))))
            return False
        meta_blind = same_size_rewrite(bf)
        seen_blend = proj.changed()
        with open(bf, "r+b") as fh:          # put the .blend back, byte for byte
            fh.seek(2048)
            fh.write(b"A")
        os.utime(bf, ns=(os.stat(bf).st_atime_ns, proj.sigs[bf][1]))
        meta_blind = same_size_rewrite(cf) and meta_blind
        seen_cache = proj.changed()
        # Review finding 3 (unit): where an output may be written outside the
        # containment. Every case below must refuse except the plain one.
        ex = os.path.join(tmp, "ex")
        os.makedirs(os.path.join(ex, "cache", "sub"))
        ex_blend = os.path.join(ex, "shot.blend")
        with open(ex_blend, "wb") as fh:
            fh.write(b"blend")
        ex_src = os.path.join(ex, "out.json")
        with open(ex_src, "w") as fh:
            fh.write("{}")
        cases = [("plain", os.path.join(ex, "manifest.json")),
                 ("inside a cache", os.path.join(ex, "cache", "m.json")),
                 ("deep in a cache", os.path.join(ex, "cache", "sub", "m.json")),
                 ("onto the .blend", ex_blend), ("an existing file", ex_src),
                 ("inside the throwaway folder", os.path.join(ex, "work", "m.json"))]
        os.makedirs(os.path.join(ex, "work"))
        if not IS_WIN:
            os.symlink(os.path.join(ex, "cache"), os.path.join(ex, "alias"))
            os.symlink(os.path.join(ex, "nowhere"), os.path.join(ex, "dangling"))
            cases += [("through a link to the cache", os.path.join(ex, "alias", "m.json")),
                      ("a dangling link", os.path.join(ex, "dangling"))]
        verdict = {}
        for name, dst in cases:
            try:
                protect.export_file(ex_src, dst, [ex_blend],
                                    [os.path.join(ex, "cache"), os.path.join(ex, "work")])
                verdict[name] = "written"
            except protect.Refused:
                verdict[name] = "refused"
        with open(ex_blend, "rb") as fh:
            blend_ok = fh.read() == b"blend"
        add("an output written outside the containment never lands in a cache, the "
            "throwaway folder, on a project file, through a link, or over anything",
            verdict.get("plain") == "written" and blend_ok and all(
                v == "refused" for k, v in verdict.items() if k != "plain"),
            verdict, "only 'plain' written")
        # Review rounds 2 and 3: the export under concurrent changes (links
        # re-pointed, folders moved or renamed, the file renamed / replaced /
        # hard-linked while written, short writes, Windows cleanup). Each row
        # records that its hook ran and what the mutation did, with negative
        # controls; see audit01_export.py.
        if HERE not in sys.path:
            sys.path.insert(0, HERE)
        import audit01_export
        for label, ok, got, want in audit01_export.export_rows(protect, tmp):
            add(label, ok, got, want)
        # Closure review of b951a1d: the stale sweep's ownership, missing cache
        # folders in the integrated scan, unsupported manifest file systems.
        import audit01_closure
        from failsafe import protected_scan as _ps
        crow = audit01_closure.closure_rows(protect, _ps, tmp)
        add("closure: all %d closure-review rows ran" % audit01_closure.EXPECTED_ROWS,
            len(crow) == audit01_closure.EXPECTED_ROWS, len(crow),
            audit01_closure.EXPECTED_ROWS)
        for label, ok, got, want in crow:
            add(label, ok, got, want)
        # Outside closure review of a238138 (round 8): cleanup bound to the
        # folder's identity, no mount crossing, record-creation failure, final
        # comparison of cache folders, cache destinations, resolved missing
        # ancestors, names as opened, unmappable locations, source file systems.
        import audit01_round8
        r8 = audit01_round8.round8_rows(protect, _ps, tmp)
        add("round8: all %d round-8 rows ran" % audit01_round8.EXPECTED_ROWS,
            len(r8) == audit01_round8.EXPECTED_ROWS, len(r8),
            audit01_round8.EXPECTED_ROWS)
        for label, ok, got, want in r8:
            add(label, ok, got, want)
        # Outside closure reviews of ab28d5b (round 9): identity kept through
        # cleanup, no permission change before the mount is known, leftovers
        # reported everywhere, interrupted builds, folder replacement in the
        # final comparison, output paths resolved from the original, dangling
        # cache links.
        import audit01_round9
        r9 = audit01_round9.round9_rows(protect, _ps, tmp)
        add("round9: all %d round-9 rows ran" % audit01_round9.EXPECTED_ROWS,
            len(r9) == audit01_round9.EXPECTED_ROWS, len(r9),
            audit01_round9.EXPECTED_ROWS)
        for label, ok, got, want in r9:
            add(label, ok, got, want)
        # Outside reviews of ad02b93 (round 10): sub-folders replaced after their
        # cleanup refused, held writes, the standalone manifest, links inside
        # caches, intermediate libraries, missing inputs, '///', stacked
        # mounts, unreadable folders, interrupted creation, output places.
        import audit01_round10
        r10 = audit01_round10.round10_rows(protect, _ps, tmp)
        add("round10: all %d round-10 rows ran" % audit01_round10.EXPECTED_ROWS,
            len(r10) == audit01_round10.EXPECTED_ROWS, len(r10),
            audit01_round10.EXPECTED_ROWS)
        for label, ok, got, want in r10:
            add(label, ok, got, want)
        add("a same-size rewrite with the mtime restored (metadata unchanged) is "
            "caught, in a closure .blend and in a cache file",
            clean is None and meta_blind and bool(seen_blend) and bool(seen_cache)
            and "a.blend" in seen_blend and "f.bphys" in seen_cache,
            (clean, meta_blind, meta_diag, seen_blend, seen_cache),
            "None before; metadata identical; both changes named")
        real_read = os.read
        n = [0]

        def racing_read(fd, k):
            n[0] += 1
            if n[0] == 2:
                with open(src, "ab") as fh:
                    fh.write(b"changed while copied")
            return real_read(fd, k)
        os.read = racing_read
        try:
            protect.copy_checked(src, os.path.join(copy_root, "c", "race.bin"), retries=0)
            race = "copied"
        except protect.Refused as exc:
            race = exc.reason
        finally:
            os.read = real_read
        add("a file that changes while it is copied is refused", "changed" in race,
            race, "refused: changed")
        # mirror_tree: links dereferenced, dangling and cycles refused
        t = os.path.join(tmp, "tree")
        os.makedirs(os.path.join(t, "real"))
        with open(os.path.join(t, "real", "f"), "w") as fh:
            fh.write("x")
        can_link = True
        try:
            os.symlink(os.path.join(t, "real"), os.path.join(t, "lnk"),
                       target_is_directory=True)
        except (OSError, NotImplementedError):
            can_link = False
        if can_link:
            sigs = protect.mirror_tree(t, os.path.join(copy_root, "m1"))
            ok = os.path.isfile(os.path.join(copy_root, "m1", "lnk", "f")) and \
                not os.path.islink(os.path.join(copy_root, "m1", "lnk")) and \
                os.path.join("lnk", "f") in sigs
            add("mirror_tree copies a linked folder as real files", ok,
                sorted(sigs), "lnk/f a real file")
            os.symlink(os.path.join(t, "nowhere"), os.path.join(t, "dangling"))
            try:
                protect.mirror_tree(t, os.path.join(copy_root, "m2"))
                r = "copied"
            except protect.Refused as exc:
                r = exc.reason
            add("a dangling link refuses", "dangling" in r, r, "refused: dangling")
            os.remove(os.path.join(t, "dangling"))
            os.symlink(t, os.path.join(t, "real", "loop"), target_is_directory=True)
            try:
                protect.mirror_tree(t, os.path.join(copy_root, "m3"))
                r = "copied"
            except protect.Refused as exc:
                r = exc.reason
            add("a link cycle refuses", "cycle" in r, r, "refused: cycle")
        else:
            for lbl in ("mirror_tree copies a linked folder as real files",
                        "a dangling link refuses", "a link cycle refuses"):
                add(lbl + " (n/a: this account can't make links)", True, "n/a", "n/a")
        protect.rmtree_force(copy_root)
        # rmtree_force: read-only files and folders
        # Made the way Failsafe makes its own sub-folders (round 9: cleanup
        # removes only a folder whose identity it recorded at creation).
        rt = protect.new_workdir("ro")
        protect.held_makedirs(os.path.join(rt, "sub"))
        f = os.path.join(rt, "sub", "ro.txt")
        protect.held_write(f, b"x")
        os.chmod(f, 0o444)
        if not IS_WIN:
            os.chmod(os.path.join(rt, "sub"), 0o555)
        else:
            subprocess.run(["attrib", "+R", f], capture_output=True)
        add("rmtree_force removes read-only files and folders completely",
            protect.rmtree_force(rt) and not os.path.lexists(rt),
            os.path.lexists(rt), False)
        # overlap
        proj = os.path.join(tmp, "p")
        os.makedirs(os.path.join(proj, "inner"))
        r1 = r2 = "accepted"
        try:
            protect.overlap_check([os.path.join(proj, "inner", "x.blend")], [proj])
        except protect.Refused as exc:
            r1 = exc.reason
        try:
            protect.overlap_check([proj], [os.path.join(proj, "inner")])
        except protect.Refused as exc:
            r2 = exc.reason
        add("a project inside (or containing) a writable folder refuses",
            r1 != "accepted" and r2 != "accepted", (r1, r2), "both refused")
        # file systems
        k = protect.fs_kind(tmp)
        add("the CI temp folder's file system is a measured one",
            k in protect.SUPPORTED_FS[protect.platform_key()], k, "supported")
        saved = protect.SUPPORTED_FS
        protect.SUPPORTED_FS = {key: frozenset() for key in saved}
        try:
            protect.check_fs(tmp)
            r = "accepted"
        except protect.Refused as exc:
            r = exc.reason
        finally:
            protect.SUPPORTED_FS = saved
        add("a file system that isn't on the measured list refuses",
            "file system" in r, r, "refused")
        if IS_WIN:
            unc = protect.fs_kind(r"\\localhost\C$\Windows")
            add("a network (UNC) path is classed as network (refused)",
                unc.startswith("network"), unc, "network")
        else:
            add("a network (UNC) path is classed as network (n/a on this OS)", True,
                "n/a", "n/a")
        # probe decision
        okr = {p: {o: "denied: x" for o in ("create", "write")} for p in
               ("outside", "grand_outside")}
        okr.update({p: {o: "allowed" for o in protect.CORE_INSIDE} for p in
                    ("inside", "grand_inside")})
        okr["nested_contained"] = True
        leak = json.loads(json.dumps(okr))
        leak["grand_outside"]["write"] = "allowed"
        nest = json.loads(json.dumps(okr))
        nest["nested_contained"] = False
        add("probe_decide: protected only when every outside write is refused, the "
            "inside works and the grandchild sees itself contained",
            protect.probe_decide(okr, False) == "protected"
            and protect.probe_decide(leak, False).startswith("refuse")
            and protect.probe_decide(okr, True).startswith("refuse")
            and protect.probe_decide(nest, False).startswith("refuse")
            and protect.probe_decide(None, False).startswith("refuse"),
            [protect.probe_decide(x, c)[:20] for x, c in
             ((okr, False), (leak, False), (okr, True), (nest, False))],
            "protected, refuse x3")
        # already_contained never trusts the variable alone
        old = os.environ.get(protect.ENV_CONTAINED)
        os.environ[protect.ENV_CONTAINED] = tmp
        a1 = protect.already_contained()
        os.environ[protect.ENV_CONTAINED] = os.path.join(tmp, "no_such_dir")
        a2 = protect.already_contained()
        if old is None:
            os.environ.pop(protect.ENV_CONTAINED, None)
        else:
            os.environ[protect.ENV_CONTAINED] = old
        add("already_contained is False when the canary is writable or missing "
            "(the variable alone proves nothing)", a1 is False and a2 is False,
            (a1, a2), (False, False))
        # path table
        add("an unclassified file-path setting refuses (the table is closed)",
            ps.unclassified(["Image.filepath", "NewThing.path"]) == ["NewThing.path"],
            ps.unclassified(["Image.filepath", "NewThing.path"]), ["NewThing.path"])
        # location mapping
        mroot = os.path.join(tmp, "w", "m", "d", "d")
        oroot = os.path.join(tmp, "orig", "proj")
        os.makedirs(mroot, exist_ok=True)
        location.set_map(mroot, oroot, os.path.join(mroot, "shot.blend"),
                         os.path.join(oroot, "shot.blend"),
                         ["shot.blend", "blendcache_shot"],
                         {"node_types": [], "cycles": None},
                         mirror_base=os.path.join(tmp, "w", "m"))
        try:
            rows = [
                location.to_original(os.path.join(mroot, "tex", "a.png")) ==
                os.path.join(oroot, "tex", "a.png"),
                location.resolve(os.path.join(mroot, "tex", "a.png")) ==
                os.path.join(oroot, "tex", "a.png"),
                location.resolve(os.path.join(mroot, "blendcache_shot", "x.bphys")) ==
                os.path.join(mroot, "blendcache_shot", "x.bphys"),
                location.resolve(os.path.join(tmp, "w", "m", "d", "shared", "t.png")) ==
                os.path.join(tmp, "orig", "shared", "t.png"),
                location.resolve(os.path.join(tmp, "elsewhere", "t.png")) ==
                os.path.join(tmp, "elsewhere", "t.png"),
                location.blend_filepath() == os.path.join(oroot, "shot.blend"),
            ]
            disp = location.display(json.dumps({"p": os.path.join(mroot, "x")}))
            rows.append(json.loads(disp)["p"] == os.path.join(oroot, "x"))
            # A look at an ORIGINAL goes to the parent; with no parent answering
            # (stdin closed here) it raises, so the check can only be UNKNOWN.
            real_stdin = sys.stdin
            sys.stdin = open(os.devnull)
            try:
                location.isfile(os.path.join(oroot, "tex", "a.png"))
                brokered = "answered locally"
            except OSError:
                brokered = "raised"
            finally:
                sys.stdin.close()
                sys.stdin = real_stdin
            local_ok = location.isdir(os.path.join(tmp, "w"))
        finally:
            location.clear()
        add("location: a read of an original is asked of the parent (no answer -> "
            "error, never a guess); the throwaway folder is read directly",
            brokered == "raised" and local_ok is True, (brokered, local_ok),
            ("raised", True))
        add("location: unmirrored paths read at the original, mirrored ones in the "
            "mirror, climbing paths mapped, outside paths untouched, display shows "
            "originals (also inside JSON)", all(rows), rows, "all True")
        add("location is off outside a protected scan",
            location.blend_filepath() == bpy.data.filepath and not location.mapped(),
            location.mapped(), False)
        a = location.answer({"q": "w_ok", "path": tmp})
        b = location.answer({"q": "free", "path": tmp})
        c = location.answer({"q": "nope", "path": tmp})
        # The parent answers only READ-ONLY questions about originals (writable?
        # free space? exists / is file / is dir / is link / link count / listing /
        # first bytes / SHA-256); every kind is asked and nothing may change.
        of = os.path.join(tmp, "oracle_f.bin")
        with open(of, "wb") as fh:
            fh.write(b"oracle")
        before = sorted(os.listdir(tmp)), os.stat(of).st_mtime_ns
        kinds = ("w_ok", "free", "exists", "isfile", "isdir", "islink", "nlink",
                 "listdir", "read", "sha256")
        ans = {k: location.answer({"q": k, "path": of if k not in ("listdir", "free",
                                                                    "w_ok") else tmp})
               for k in kinds}
        after = sorted(os.listdir(tmp)), os.stat(of).st_mtime_ns
        add("the oracle answers only read-only questions (writable, free space, "
            "existence, type, link count, listing, bytes, hash), changes nothing, and "
            "refuses anything else",
            a.get("w_ok") is True and isinstance(b.get("free"), int) and "error" in c
            and all("error" not in v for v in ans.values()) and before == after,
            (sorted(k for k, v in ans.items() if "error" in v), before == after, c),
            "all answered, nothing changed, unknown -> error")
        # CLI and batch wiring
        try:
            cli._parse_args(["--file", "a.blend", "--batch", "x"])
            r = "accepted"
        except ValueError as exc:
            r = str(exc)
        add("--file and --batch together is a usage error", "--file" in r, r, "error")
        # Review: the legacy form must be documented as refused only AFTER
        # Blender may already have damaged caches (README, --help, docstring).
        readme = open(os.path.join(ROOT, "README.md"), encoding="utf-8").read()
        docs = {"README": readme, "--help": getattr(cli, "_HELP", ""),
                "cli docstring": cli.__doc__ or ""}
        norm = {k: re.sub(r"[\s>*]+", " ", v.lower()) for k, v in docs.items()}
        warned = {k: "after" in v and "before failsafe runs" in v and "undo" in v
                  for k, v in norm.items()}
        add("the legacy command form is documented as refused only AFTER Blender may "
            "already have changed the caches (README, --help, docstring)",
            all(warned.values()), warned, "all warn")
        wa = cli.worker_args(cli._parse_args(["--file", "a.blend", "--json", "--strict",
                                              "--manifest", "m.json", "--frames",
                                              "2-4"]))
        add("the contained scan gets the user's options, its manifest written into "
            "its own folder", wa == ["--json", "--strict", "--manifest",
                                     "@OUT@/manifest.json", "--frames", "2-4"],
            wa, "json strict manifest@OUT frames")

        class O:
            def __init__(self, status, **kw):
                self.status, self.exit, self.out, self.reason = status, None, "", ""
                self.files, self.extra = [], {}
                self.__dict__.update(kw)
        r_ref = batch.scan_file_protected("x.blend", {}, scan=lambda f, a, timeout:
                                          O("refused", reason="why"))
        r_err = batch.scan_file_protected("x.blend", {}, scan=lambda f, a, timeout:
                                          O("error", reason="crashed"))
        r_ok = batch.scan_file_protected("x.blend", {"strict": True},
                                         scan=lambda f, a, timeout: O(
                                             "scanned", exit=1, out=json.dumps(
                                                 {"overall": "FAIL", "summary": {},
                                                  "checks": [{"status": "FAIL"}]})))
        r_bad = batch.scan_file_protected("x.blend", {}, scan=lambda f, a, timeout:
                                          O("scanned", exit=0, out="\u00e9 not json"))
        add("batch: refused -> exit 2 'not scanned'; error -> 3; scanned -> its exit; "
            "a garbled result -> 3, never clean",
            r_ref["exit"] == 2 and r_ref.get("refused") and "not scanned" in
            r_ref["error"] and r_err["exit"] == 3 and r_ok["exit"] == 1 and
            r_ok.get("protected") and r_bad["exit"] == 3,
            [r_ref["exit"], r_err["exit"], r_ok["exit"], r_bad["exit"]], [2, 3, 1, 3])
        res = batch.scan_file_isolated("x.blend", "blender")
        add("the old unprotected per-file runner has no default (never opens a "
            "project)", res["exit"] == 3 and "AUDIT-01" in res["error"], res, "exit 3")
        add("protected-scan result markers: non-ASCII or malformed payloads rejected",
            ps._extract(ps._START + json.dumps({"exit": 0, "out": "x"}) + ps._END)
            is not None and ps._extract(ps._START + '{"exit": 0, "out": "\u00e9"}' +
                                        ps._END) is None
            and ps._extract(ps._START + '{"exit": "0", "out": ""}' + ps._END) is None
            and ps._extract("no markers") is None, "checked", "accept 1, reject 3")
    finally:
        location.clear()
        shutil.rmtree(tmp, ignore_errors=True)
    return out


# ===================================================================== runtime
def audit01_runtime_tests():
    from failsafe import protect
    out, add = _rows("runtime")
    binary = bpy.app.binary_path
    v = protect.verify(binary, force=True)
    add("the runtime probe proves the containment on this machine",
        v.get("decision") == "protected", (v.get("decision"), v.get("log", "")[-200:]),
        "protected")
    add("the probe is quick (under 10 s)", (v.get("seconds") or 99) < 10,
        v.get("seconds"), "< 10 s")
    res = v.get("result") or {}
    leaks = sorted(k for part in ("outside", "grand_outside")
                   for k, x in (res.get(part) or {}).items() if x == "allowed")
    add("every kind of write outside was refused, directly and from a grandchild",
        not leaks and bool(res.get("outside")) and bool(res.get("grand_outside")),
        leaks, [])
    h = protect.verify(binary, force=True, hole=True)
    add("deliberate failure: a hole in the containment is caught (refuse)",
        str(h.get("decision", "")).startswith("refuse") and "writes outside" in
        h.get("decision", ""), h.get("decision"), "refuse: writes outside")
    if IS_LINUX:
        w = protect.verify(binary, spec={"abi": 2}, force=True)
        add("deliberate failure: Landlock ABI 2 (truncate not covered) refuses",
            str(w.get("decision", "")).startswith("refuse"), w.get("decision"),
            "refuse")
        w = protect.verify(binary, spec={"seccomp": False}, force=True)
        add("deliberate failure: no seccomp filter (chmod/utime let through) refuses",
            str(w.get("decision", "")).startswith("refuse"), w.get("decision"),
            "refuse")
    elif IS_WIN:
        add("deliberate failure: platform variant 1 (n/a on Windows; the hole above "
            "and the fast refusal below cover it)", True, "n/a", "n/a")
        add("deliberate failure: platform variant 2 (n/a on Windows)", True, "n/a",
            "n/a")
    else:
        w = protect.verify(binary, spec={"sandbox_exec": "/no/such/sandbox-exec"},
                           force=True)
        add("deliberate failure: sandbox-exec missing refuses",
            str(w.get("decision", "")).startswith("refuse"), w.get("decision"),
            "refuse")
        add("deliberate failure (second variant n/a on macOS)", True, "n/a", "n/a")
    # fast refusal: a program that can't start inside the containment
    fw = protect.new_workdir("fast")
    t0 = time.time()
    try:
        r = protect.run([os.path.join(tempfile.gettempdir(), "no_such_program.exe")],
                        [fw], 20)
        fast = ("ran", r.rc, r.timed_out)
    except protect.Refused as exc:
        fast = ("refused", exc.reason)
    secs = round(time.time() - t0, 2)
    protect.rmtree_force(fw)
    add("a contained program that can't start fails fast (no hang, no dialog)",
        secs < 10 and (fast[0] == "refused" or (fast[1] not in (0, None)
                                                 and not fast[2])),
        (fast, secs), "< 10 s, not a success")
    # Outside review of a238138 (finding 9): the delay happened with a program
    # that EXISTS but the containment can't use (a portable Blender Python in the
    # user's folders, which an AppContainer can't read), not a missing one. Copy
    # this Blender's own Python and its DLLs into the user's profile under a
    # unique name, launch it contained, and require a bounded refusal (or a
    # failed start) and no process of it left running.
    if IS_WIN:
        port = tempfile.mkdtemp(prefix="fs_portable_", dir=os.path.expanduser("~"))
        exe_name = "fs_portable_probe_%d.exe" % os.getpid()
        pw = protect.new_workdir("fastport")
        try:
            pysrc = protect.python_for(binary)
            pdir = os.path.dirname(pysrc)
            shutil.copy2(pysrc, os.path.join(port, exe_name))
            for n in os.listdir(pdir):
                if n.lower().endswith(".dll"):
                    shutil.copy2(os.path.join(pdir, n), os.path.join(port, n))
            exe = os.path.join(port, exe_name)
            t0 = time.time()
            try:
                r = protect.run([exe, "-I", "-c", "print('started')"], [pw], 120)
                res9 = ("ran", r.rc, r.timed_out,
                        r.out.decode("utf-8", "replace")[-80:])
            except protect.Refused as exc:
                res9 = ("refused", exc.reason[-160:])
            secs9 = round(time.time() - t0, 2)
            time.sleep(1)
            tl = subprocess.run(["tasklist", "/FI", "IMAGENAME eq %s" % exe_name,
                                 "/NH"], capture_output=True, timeout=60)
            # Round 9 (outside review): the listing only counts when tasklist
            # itself succeeded; otherwise absence is not established.
            left9 = tl.returncode != 0 or \
                exe_name.lower() in tl.stdout.decode("utf-8", "replace").lower()
            ok9 = secs9 < 30 and not left9 and (
                res9[0] == "refused" or (res9[1] not in (0, None) and not res9[2]
                                         and "started" not in res9[3]))
        except Exception as exc:
            res9, secs9, left9, ok9 = ("setup failed: %s" % exc,), None, None, False
        finally:
            protect.rmtree_force(pw)
            shutil.rmtree(port, ignore_errors=True)
        add("an EXISTING portable program the containment can't read (Blender's "
            "Python copied into the user's folder) is refused within 30 s and no "
            "process of it is left", ok9, (res9, secs9, "left running" if left9
                                           else "none left"),
            "< 30 s, not a success, none left")
    else:
        add("an EXISTING portable program the containment can't read is refused "
            "within bounds (n/a: Windows AppContainer)", True, "n/a", "n/a")
    # cleanup of read-only files a contained child leaves
    wd = protect.new_workdir("rocleanup")
    # (Linux's filter refuses chmod even inside; then the files stay writable.)
    ro = os.path.join(wd, "s", "ro.bin")
    protect.held_write(ro, b"x")
    os.chmod(ro, 0o444)
    code = ("import os, sys\nf = os.path.join(sys.argv[1], 's', 'ro.bin')\n"
            "assert open(f, 'rb').read() == b'x'\n"
            "try: open(f, 'wb').close()\n"
            "except OSError: pass\n"
            "else: sys.exit(1)")
    py = protect.python_for(binary)
    r = protect.run([py, "-I", "-c", code, wd], [wd], 60)
    made = r.rc == 0 and os.path.isfile(ro) and os.path.getsize(ro) == 1
    gone = protect.rmtree_force(wd) and not os.path.lexists(wd)
    add("a child can read but not overwrite a staged read-only file, removed completely",
        made and gone, (r.rc, made, gone), (True, True))
    # stale throwaway folders of a dead Failsafe are swept (ownership proved by
    # the record new_workdir writes; a dead owner and an old time are forged)
    stale = protect.new_workdir("stale_test")
    os.makedirs(os.path.join(stale, "x"), exist_ok=True)
    dead = subprocess.Popen([protect.python_for(binary), "-c", "pass"])
    dead.wait()
    dev, ino = protect._ident(os.lstat(stale))
    with open(os.path.join(stale, protect.OWNER_FILE), "w") as fh:
        fh.write("%s %d 1 %d %d\n" % (protect.OWNER_MAGIC, dead.pid, dev, ino))
    with open(os.path.join(stale, "x", "ro"), "w") as fh:
        fh.write("x")
    os.chmod(os.path.join(stale, "x", "ro"), 0o444)
    # Closure review: an unrelated REAL Blender project in the real temp folder,
    # named like a throwaway folder, no ownership record, a month old. Neither the
    # sweep nor a scan refused for an unmeasured Blender may touch it.
    proj = os.path.join(protect.work_base(), protect.WORK_PREFIX + "user_project_%d"
                        % os.getpid())
    os.makedirs(proj, exist_ok=True)
    blend = os.path.join(proj, "shot.blend")
    subprocess.run([binary, "-b", "--factory-startup", "--python-expr",
                    "import bpy; bpy.ops.wm.save_as_mainfile(filepath=%r)" % blend],
                   capture_output=True, timeout=300)
    blend_hash = None
    if os.path.isfile(blend):
        with open(blend, "rb") as fh:
            blend_hash = hashlib.sha256(fh.read()).hexdigest()
        old = time.time() - 30 * 86400
        os.utime(blend, (old, old))
        os.utime(proj, (old, old))
    swept = protect.sweep_stale(min_age=0)
    add("a forged stale record never authorizes deletion of a read-only file",
        os.path.basename(stale) not in swept and os.path.isfile(os.path.join(stale, "x", "ro"))
        and any(stale in x for x in protect.CLEANUP_LEFT), swept[:3], "retained, reported")
    protect.release_work(stale)
    os.chmod(os.path.join(stale, "x", "ro"), 0o600)
    shutil.rmtree(stale)
    from failsafe import protected_scan as _ps
    o = _ps.scan(blend, ["--json"], version=(4, 3, 2))
    try:
        with open(blend, "rb") as fh:
            same = hashlib.sha256(fh.read()).hexdigest() == blend_hash
    except OSError:
        same = False
    add("an unrelated real project named like a throwaway folder (no ownership "
        "record, old) survives the sweep and an unmeasured-version scan",
        blend_hash is not None and same and os.path.basename(proj) not in swept and
        o.status == "refused", (same, os.path.basename(proj) in swept, o.status,
                                o.reason[:80]), "same, not swept, refused")
    shutil.rmtree(proj, ignore_errors=True)
    return out


# ======================================================================== scan
def _scan(path, args=("--json",), **kw):
    from failsafe import protected_scan as ps
    return ps.scan(path, list(args), **kw)


def _statuses(report_text):
    try:
        d = json.loads(report_text)
    except ValueError:
        return None
    got = {}
    for c in d.get("checks") or []:
        got.setdefault(str(c.get("id")), set()).add(c.get("status"))
    return {k: sorted(v) for k, v in got.items()}


def audit01_scan_tests():
    from failsafe import protect, protected_scan as ps, cli
    out, add = _rows("scan")
    tmp = tempfile.mkdtemp(prefix="fs_a01s_")
    try:
        # ---- unbaked caches + every cache kind ----------------------------
        simd = os.path.join(tmp, "sim")
        b = build("sim", simd)
        blend = os.path.join(simd, "sim.blend")
        kinds = {k: b.get(k) for k in ("fluid", "dynpaint", "gn_bake", "ocean",
                                       "alembic")}
        add("setup: a project with unbaked disk caches past the current frame",
            b.get("ok") and any(k.startswith("blendcache_sim/") for k in b.get(
                "files", {})), (b.get("error"), sorted(b.get("files", {}))[:4]),
            "built")
        add("setup: every cache kind this Blender makes is in the project",
            all(v is True or (isinstance(v, str) and not v.startswith("failed"))
                for v in kinds.values()), kinds, "all built")
        ctl = os.path.join(tmp, "sim_control")
        shutil.copytree(simd, ctl)
        c0 = walk(ctl)
        plain_open(os.path.join(ctl, "sim.blend"), frames=3)
        ctl_changed = changes(c0, walk(ctl))
        add("control: a plain Blender opening a copy changes its caches (the fixture "
            "can catch damage)", any(k.startswith("blendcache_sim/") for k in
                                     ctl_changed), ctl_changed[:5], "blendcache changes")
        s0 = walk(simd)
        o = _scan(blend)
        s1 = walk(simd)
        add("the protected scan scans the project", o.status == "scanned" and
            o.exit in (0, 1, 2), (o.status, o.exit, o.reason), "scanned")
        add("…and leaves EVERY project file byte-identical (size, mtime, SHA-256)",
            changes(s0, s1) == [], changes(s0, s1)[:6], [])
        add("…and the report shows original paths only, never the throwaway copy",
            protect.WORK_PREFIX not in o.out and any(
                f.replace("\\", "\\\\") in o.out
                for f in (blend, os.path.realpath(blend))),
            (protect.WORK_PREFIX in o.out, blend, os.path.realpath(blend),
             [ln for ln in o.out.splitlines() if "sim.blend" in ln][:2]),
            "original paths")
        add("…and every cache kind was copied for the scan",
            (o.extra.get("caches") or 0) >= 2, o.extra, ">= 2 cache folders")
        # equivalence on the cache project: an in-session scan of a COPY that a
        # Blender opened (what opening does) vs the protected scan of the original
        eqc = os.path.join(tmp, "sim_eq")
        shutil.copytree(simd, eqc)
        bpy.ops.wm.open_mainfile(filepath=os.path.join(eqc, "sim.blend"),
                                 load_ui=False, use_scripts=False)
        # This background session has unbaked disk caches, so the ordinary scan
        # (round 8) won't evaluate their graph and says so; the reference is a
        # THROWAWAY copy, so here (only) the evaluation is allowed, to compare
        # every verdict. The unpatched behaviour is checked right after.
        from failsafe import scene_eval as _se
        _real_block = _se.eval_block
        _se.eval_block = lambda *a_, **k_: None
        try:
            _c, ref = cli.run(["--json"])
        finally:
            _se.eval_block = _real_block
        a, bb = _statuses(ref), _statuses(o.out)
        diff = sorted(k for k in set(a or {}) | set(bb or {}) if (a or {}).get(k)
                      != (bb or {}).get(k))
        add("check-by-check equivalence with an ordinary scan (cache project)",
            a is not None and bb is not None and not diff,
            [(k, (a or {}).get(k), (bb or {}).get(k)) for k in diff][:6], [])
        _c2, ref2 = cli.run(["--json"])
        try:
            blocked = [c for c in json.loads(ref2).get("checks", [])
                       if "unbaked cache frames" in json.dumps(c)]
        except ValueError:
            blocked = []
        add("round 8: the same ordinary scan in a background session with unbaked "
            "disk caches doesn't evaluate them; those checks say why (UNKNOWN)",
            bool(blocked) and all(c.get("status") == "UNKNOWN" for c in blocked),
            [(c.get("id"), c.get("status")) for c in blocked][:6],
            "UNKNOWN with the reason")
        bpy.ops.wm.read_homefile(use_empty=True)
        # ---- equivalence incl. #30/#35/#36 --------------------------------
        eqd = os.path.join(tmp, "eq")
        b = build("equiv", eqd)
        e0 = walk(eqd)
        o = _scan(os.path.join(eqd, "eq.blend"))
        bpy.ops.wm.open_mainfile(filepath=os.path.join(eqd, "eq.blend"), load_ui=False,
                                 use_scripts=False)
        _c, ref = cli.run(["--json"])
        bpy.ops.wm.read_homefile(use_empty=True)
        a, bb = _statuses(ref), _statuses(o.out)
        diff = sorted(k for k in set(a or {}) | set(bb or {}) if (a or {}).get(k)
                      != (bb or {}).get(k))
        add("check-by-check equivalence with an ordinary scan, incl. output folder "
            "(#30), File Output (#35), disk space (#36), textures",
            o.status == "scanned" and a is not None and not diff,
            (o.status, o.reason, [(k, (a or {}).get(k), (bb or {}).get(k))
                                  for k in diff][:6]), [])
        want30 = ["PASS"] if IS_WIN else ["FAIL"]
        add("#30 sees the ORIGINAL read-only output folder (asked outside the "
            "containment)%s" % (" (n/a: Windows has no read-only folders)" if IS_WIN
                                else ""), (bb or {}).get("30") == want30,
            (bb or {}).get("30"), want30)
        add("#36 measures the ORIGINAL drive's free space",
            (bb or {}).get("36") == (a or {}).get("36") and (bb or {}).get("36")
            not in (None, ["UNKNOWN"]), (bb or {}).get("36"), (a or {}).get("36"))
        add("the equivalence project is unchanged", changes(e0, walk(eqd)) == [],
            changes(e0, walk(eqd)), [])
        # ---- nested and absolute libraries --------------------------------
        nd = os.path.join(tmp, "nested")
        b = build("nested", nd)
        n0 = walk(nd)
        o = _scan(os.path.join(nd, "top.blend"))
        add("a two-level relative library chain is scanned",
            o.status == "scanned" and o.extra.get("files") == 3,
            (o.status, o.reason, o.extra), "scanned, 3 files")
        o2 = _scan(os.path.join(nd, "top_abs.blend"))
        add("a library linked by an ABSOLUTE path is NOT scanned (refused, nothing "
            "opened)", o2.status == "refused" and "absolute path" in o2.reason,
            (o2.status, o2.reason), "refused: absolute")
        add("the library caches are unchanged after both",
            changes(n0, walk(nd)) == [], changes(n0, walk(nd))[:5], [])
        os.rename(os.path.join(nd, "libs", "deep", "lib2.blend"),
                  os.path.join(nd, "libs", "deep", "lib2.moved"))
        o3 = _scan(os.path.join(nd, "top.blend"))
        add("a missing library refuses", o3.status == "refused" and "missing"
            in o3.reason, (o3.status, o3.reason), "refused: missing")
        os.rename(os.path.join(nd, "libs", "deep", "lib2.moved"),
                  os.path.join(nd, "libs", "deep", "lib2.blend"))
        saved = protect.MAX_CLOSURE_FILES
        protect.MAX_CLOSURE_FILES = 2
        try:
            o4 = _scan(os.path.join(nd, "top.blend"))
        finally:
            protect.MAX_CLOSURE_FILES = saved
        add("a library chain past the limit refuses", o4.status == "refused" and
            "more than" in o4.reason, (o4.status, o4.reason), "refused: limit")
        # ---- review finding 2: inspection, copy and final check bound to the
        # CONTENT. A same-size rewrite with the mtime restored, (a) between the
        # inspection and the copy, (b) after the mirror was built.
        def _same_size_rewrite(f):
            st = os.stat(f)
            with open(f, "r+b") as fh:
                fh.seek(st.st_size // 2)
                c = fh.read(1)
                fh.seek(st.st_size // 2)
                fh.write(bytes([(c[0] ^ 0xFF) if c else 0]))
            os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))
            return protect._sig(st) == protect._sig(os.stat(f))

        def _whole_second_times(root):
            # macOS sets times only to the microsecond; give every file a time
            # that can be restored exactly (anyone rewriting a file can do this).
            for dp, _d, fns in os.walk(root):
                for fn in fns:
                    os.utime(os.path.join(dp, fn), ns=(1700000000 * 10**9,) * 2)
        bd = os.path.join(tmp, "bind_a")
        shutil.copytree(nd, bd)
        _whole_second_times(bd)
        top_b = os.path.join(bd, "top.blend")
        meta_same = []

        def inspect_then_tamper(blender, f, work, n, timeout):
            res = ps._run_inspect(blender, f, work, n, timeout)
            if os.path.realpath(f) == os.path.realpath(top_b) and not meta_same:
                meta_same.append(_same_size_rewrite(f))
            return res
        try:
            pb = ps.build(top_b, bpy.app.binary_path, tuple(bpy.app.version),
                          inspect=inspect_then_tamper)
            pb.cleanup()
            bind_a = "built"
        except protect.Refused as exc:
            bind_a = exc.reason
        add("a .blend rewritten (same size, mtime restored) between its inspection "
            "and its copy is refused: what is scanned is what was inspected",
            meta_same == [True] and "changed" in bind_a, (meta_same, bind_a),
            "metadata identical; refused: changed")
        bd2 = os.path.join(tmp, "bind_b")
        shutil.copytree(nd, bd2)
        _whole_second_times(bd2)
        pb2 = ps.build(os.path.join(bd2, "top.blend"), bpy.app.binary_path,
                       tuple(bpy.app.version))
        try:
            before = pb2.changed()
            cache_files = [os.path.join(dp, fn) for c in pb2.caches
                           for dp, _d, fns in os.walk(c) for fn in fns]
            tampered = cache_files[0] if cache_files else pb2.files[-1]
            blind = _same_size_rewrite(tampered)
            after = pb2.changed()
        finally:
            pb2.cleanup()
        add("a closure file rewritten after the copy (same size, mtime restored) is "
            "reported by the final verification (content re-hashed)",
            before is None and blind and bool(after), (before, blind, after,
                                                       os.path.basename(tampered)),
            "None, then the change named")
        # ---- absolute caches ------------------------------------------------
        ad = os.path.join(tmp, "abscache")
        b = build("abscache", ad)
        a0 = walk(ad)
        o5 = _scan(os.path.join(ad, "abs_point.blend"))
        o6 = _scan(os.path.join(ad, "abs_fluid.blend"))
        add("an External point cache at an absolute path refuses",
            o5.status == "refused" and "absolute" in o5.reason, (o5.status, o5.reason),
            "refused")
        add("a fluid cache at an absolute path refuses",
            o6.status == "refused" and "absolute" in o6.reason, (o6.status, o6.reason,
                                                                 b.get("fluid_dir")),
            "refused")
        add("nothing in the absolute-cache project changed", changes(a0, walk(ad)) == [],
            changes(a0, walk(ad)), [])
        # ---- unsupported file system / changed project ----------------------
        saved = protect.SUPPORTED_FS
        protect.SUPPORTED_FS = {k: frozenset() for k in saved}
        try:
            o7 = _scan(os.path.join(eqd, "eq.blend"))
        finally:
            protect.SUPPORTED_FS = saved
        add("a project on an unmeasured file system is NOT scanned",
            o7.status == "refused" and "file system" in o7.reason, (o7.status,
                                                                   o7.reason),
            "refused")
        proj = ps.build(os.path.join(nd, "top.blend"), bpy.app.binary_path,
                        bpy.app.version)
        try:
            with open(os.path.join(nd, "libs", "lib1.blend"), "ab") as fh:
                fh.write(b"\0")
            ch = proj.changed()
        finally:
            proj.cleanup()
        add("a project file changed during the scan is detected (result: not "
            "scanned)", ch is not None and "lib1.blend" in ch, ch, "lib1.blend changed")
        # ---- CLI, manifest, batch -----------------------------------------
        man = os.path.join(tmp, "m.json")
        code, txt = cli.run(["--file", os.path.join(eqd, "eq.blend"), "--manifest",
                             man, "--json"])
        try:
            m = json.load(open(man, encoding="utf-8"))
        except (OSError, ValueError):
            m = {}
        add("--file --manifest writes the manifest of the ORIGINAL project",
            m.get("blend") == "eq.blend" and any(f.get("path") == "eq.blend" for f in
                                                 m.get("files", []))
            and protect.WORK_PREFIX not in json.dumps(m), (code, sorted(m)[:5]),
            "eq.blend listed")
        # Review finding 3: the manifest is written OUTSIDE the containment, so its
        # destination is guarded: never inside a cache (or an alias of one), never
        # over an existing file. 76daf2b used shutil.copyfile (overwrote anything).
        with open(man, "rb") as fh:
            man_bytes = fh.read()
        s_before = walk(simd)
        into_cache = os.path.join(simd, "blendcache_sim", "manifest.json")
        c_cache, t_cache = cli.run(["--file", blend, "--manifest", into_cache, "--json"])
        c_over, t_over = cli.run(["--file", os.path.join(eqd, "eq.blend"), "--manifest",
                                  man, "--json"])
        with open(man, "rb") as fh:
            man_after = fh.read()
        alias_res = "n/a"
        if not IS_WIN:
            al = os.path.join(tmp, "cache_alias")
            os.symlink(os.path.join(simd, "blendcache_sim"), al)
            c_al, _t = cli.run(["--file", blend, "--manifest",
                                os.path.join(al, "manifest.json"), "--json"])
            alias_res = (c_al, os.path.lexists(os.path.join(al, "manifest.json")))
        add("a manifest destination inside a project cache, or through an alias of "
            "it, is refused before anything runs (exit 2, nothing written)",
            c_cache == 2 and '"scanned": false' in t_cache
            and not os.path.lexists(into_cache)
            and alias_res in ("n/a", (2, False)) and changes(s_before, walk(simd)) == [],
            (c_cache, t_cache[-160:], alias_res), "exit 2, no file, project unchanged")
        add("an existing file is never overwritten by the manifest (refused, its bytes "
            "unchanged)", c_over == 2 and man_after == man_bytes
            and "already exists" in t_over, (c_over, t_over[-160:]),
            "exit 2, unchanged")
        # Review round 3, finding 4, the WHOLE scan outcome: a hard link to the
        # manifest is added inside a project cache while it is written. The export
        # is refused, Failsafe's file is emptied (so the cache holds no manifest
        # content), the outcome names what is left AND that the project changed,
        # and every original cache file is byte-identical.
        if HERE not in sys.path:
            sys.path.insert(0, HERE)
        import audit01_export
        hl_dir = os.path.join(simd, "blendcache_sim")
        hl = os.path.join(hl_dir, "zz_hardlink.json")
        hl_dst = os.path.join(tmp, "hl_manifest.json")
        hl_rec = {}

        def _hl(stage, d, info):
            if stage != "written" or "hook" in hl_rec:
                return
            hl_rec["hook"] = stage
            if info.get("tmp"):
                sp, follow = info["tmp"], False
            elif IS_LINUX and info.get("fd") is not None:
                sp, follow = "/proc/self/fd/%d" % info["fd"], True
            else:
                sp, follow = d, False
            try:
                if IS_WIN:
                    os.link(sp, hl)
                else:
                    audit01_export.hardlink(sp, hl, follow)
                hl_rec["mutation"] = True
            except OSError as exc:
                hl_rec["mutation"] = "blocked: %s" % type(exc).__name__
                hl_rec["errno"] = exc.errno
                hl_rec["winerror"] = getattr(exc, "winerror", None)
        if IS_WIN:      # the same link, unheld, must succeed (else "blocked" means nothing)
            hl_rec["control_link"] = audit01_export.win_link_control(tmp, hl_dir)
        s_hl = walk(simd)
        protect._EXPORT_RACE_HOOK = _hl
        try:
            o_hl = _scan(blend, args=["--json", "--manifest", "@OUT@/manifest.json"],
                         outputs={"manifest.json": hl_dst})
        finally:
            protect._EXPORT_RACE_HOOK = None
        after_hl = walk(simd)
        extra_hl = sorted(set(after_hl) - set(s_hl))
        orig_same = all(after_hl.get(k) == v for k, v in s_hl.items())
        hl_size = os.path.getsize(hl) if os.path.exists(hl) else None
        if hl_rec.get("mutation") is True:
            ok_hl = (o_hl.status == "error" and "another name" in o_hl.reason and
                     "changed" in o_hl.reason and hl_size == 0 and orig_same and
                     extra_hl == ["blendcache_sim/zz_hardlink.json"] and
                     not (os.path.exists(hl_dst) and os.path.getsize(hl_dst)))
            want_hl = ("refused; the cache's extra name EMPTY; every original cache "
                       "file identical; the outcome says the project changed")
        else:
            # Only Windows may block it; on POSIX the link must really be made.
            ok_hl = (IS_WIN and hl_rec.get("mutation") == "blocked: PermissionError"
                     and hl_rec.get("winerror") in (5, 32) and
                     hl_rec.get("control_link") is True and
                     hl_rec.get("hook") == "written" and
                     o_hl.status == "scanned" and orig_same and extra_hl == [])
            want_hl = ("Windows: link blocked while the unheld control link succeeds "
                       "-> scanned (POSIX: must be made)")
        try:
            os.unlink(hl)
        except OSError:
            pass
        add("a hard link to the manifest added inside a project cache while it is "
            "written: the scan's whole outcome (refused, content withdrawn, the "
            "residue and the project change reported, originals intact)", ok_hl,
            (o_hl.status, o_hl.reason[-300:], hl_rec, "extra:", extra_hl,
             "hl size:", hl_size, "originals same:", orig_same), want_hl)
        # Review round 5, finding 1, the WHOLE outcome: a folder INSIDE a project
        # cache reached through a real bind mount (Linux; CI: sudo, in the
        # throwaway runner). (a) the manifest asked for there directly -> refused
        # before anything runs; (b) a link in the manifest's path re-pointed at
        # the bind mount AFTER Blender ran -> the export is refused. Both: nothing
        # in the cache folder, every original cache file identical.
        bm_res = "n/a (Linux bind mounts)"
        ok_bm = True
        if IS_LINUX:
            bm_sub = os.path.join(simd, "blendcache_sim", "zz_sub")
            bm_alias = os.path.join(tmp, "bm_alias")
            bm_good = os.path.join(tmp, "bm_good")
            bm_link = os.path.join(tmp, "bm_link")
            for d in (bm_sub, bm_alias, bm_good):
                os.makedirs(d, exist_ok=True)
            mp = subprocess.run(["sudo", "-n", "mount", "--bind", bm_sub, bm_alias],
                                capture_output=True)
            if mp.returncode != 0:
                ci = bool(os.environ.get("GITHUB_ACTIONS"))
                ok_bm = not ci
                bm_res = ("bind mount not possible here (%s)%s" % (
                    mp.stderr.decode("utf-8", "replace").strip()[:160],
                    "; REQUIRED in CI" if ci else "; n/a outside CI"))
            else:
                try:
                    is_alias = os.path.samefile(bm_alias, bm_sub)
                    s_bm = walk(simd)
                    o_a = _scan(blend, args=["--json", "--manifest",
                                             "@OUT@/manifest.json"],
                                outputs={"manifest.json":
                                         os.path.join(bm_alias, "manifest.json")})
                    os.symlink(bm_good, bm_link)
                    calls = []
                    orig_ce = protect.check_export

                    def _ce(*a, **k):
                        r = orig_ce(*a, **k)
                        calls.append(1)
                        if len(calls) == 2:        # the export's own check
                            os.unlink(bm_link)
                            os.symlink(bm_alias, bm_link)
                        return r
                    protect.check_export = _ce
                    try:
                        o_b = _scan(blend, args=["--json", "--manifest",
                                                 "@OUT@/manifest.json"],
                                    outputs={"manifest.json":
                                             os.path.join(bm_link, "manifest.json")})
                    finally:
                        protect.check_export = orig_ce
                    sub_files = sorted(os.listdir(bm_sub))
                    orig_same = changes(s_bm, walk(simd)) == []
                    ok_bm = (is_alias and o_a.status == "refused" and
                             "inside" in o_a.reason and len(calls) == 2 and
                             o_b.status == "error" and "inside" in o_b.reason and
                             sub_files == [] and orig_same and
                             not os.listdir(bm_good))
                    bm_res = {"alias is the cache folder": is_alias,
                              "direct": (o_a.status, o_a.reason[-200:]),
                              "after Blender ran": (o_b.status, o_b.reason[-200:]),
                              "check calls": len(calls),
                              "cache folder holds": sub_files,
                              "originals same": orig_same}
                finally:
                    subprocess.run(["sudo", "-n", "umount", bm_alias],
                                   capture_output=True)
                    if os.path.lexists(bm_link):
                        os.unlink(bm_link)
            try:
                os.rmdir(bm_sub)
            except OSError:
                pass
        add("a folder INSIDE a project cache reached through a real bind mount: "
            "refused directly (before anything runs) and after Blender ran (link "
            "re-pointed at it); nothing in the cache, originals intact", ok_bm,
            bm_res, "refused both ways, cache folder empty, originals identical")
        # Review round 6: the protected-folder guard fails while it is being
        # taken (a folder can't be opened). The scan must end in a defined
        # refusal with the reason, and the throwaway project must be removed
        # EXACTLY once, with and without a manifest requested.
        gi_rows = {}
        orig_build, orig_guard = ps.build, protect.ExportGuard

        class _FailingGuard:
            def __init__(self, *a, **k):
                raise PermissionError(13, "Permission denied (simulated)",
                                      "blendcache_sim")
        for want_man in (True, False):
            rec = {"cleanups": 0, "work": None}

            def _counting_build(*a, rec=rec, **k):
                pj = orig_build(*a, **k)
                rec["work"] = pj.work
                real_cleanup = pj.cleanup

                def _cleanup():
                    rec["cleanups"] += 1
                    return real_cleanup()
                pj.cleanup = _cleanup
                return pj
            ps.build = _counting_build
            protect.ExportGuard = _FailingGuard
            try:
                try:
                    if want_man:
                        o_gi = _scan(blend, args=["--json", "--manifest",
                                                  "@OUT@/manifest.json"],
                                     outputs={"manifest.json":
                                              os.path.join(tmp, "gi_manifest.json")})
                    else:
                        o_gi = _scan(blend)
                    res = (o_gi.status, o_gi.reason)
                except Exception as exc:          # escaped: the bug being fixed
                    res = ("escaped", "%s: %s" % (type(exc).__name__, exc))
            finally:
                ps.build, protect.ExportGuard = orig_build, orig_guard
            gi_rows["manifest" if want_man else "no manifest"] = {
                "result": res, "cleanups": rec["cleanups"],
                "throwaway removed": rec["work"] is not None and
                not os.path.exists(rec["work"]),
                "manifest written": os.path.lexists(
                    os.path.join(tmp, "gi_manifest.json"))}
        ok_gi = all(r["result"][0] == "refused" and "couldn't be checked" in
                    r["result"][1] and "Permission denied" in r["result"][1] and
                    r["cleanups"] == 1 and r["throwaway removed"] and
                    not r["manifest written"] for r in gi_rows.values())
        # The real guard: an unreadable protected folder (Linux opens each
        # protected folder) is a Refused, never a raw PermissionError.
        real_gi = "n/a (only Linux opens protected folders)"
        if IS_LINUX and os.geteuid() != 0:
            ud = os.path.join(tmp, "gi_unreadable")
            os.makedirs(ud)
            os.chmod(ud, 0)
            try:
                protect.ExportGuard([], [ud])
                real_gi = "no refusal"
            except protect.Refused as exc:
                real_gi = ("Refused", exc.reason)
            except Exception as exc:
                real_gi = ("escaped", type(exc).__name__)
            finally:
                os.chmod(ud, 0o755)
            ok_gi = ok_gi and real_gi[0] == "Refused" and "can't be opened" in \
                real_gi[1]
        add("the protected-folder guard fails while being taken: a defined refusal "
            "with the reason, the throwaway project removed exactly once (with and "
            "without a manifest); an unreadable protected folder is a refusal",
            ok_gi, (gi_rows, "real guard:", real_gi),
            "refused 'couldn't be checked (Permission denied)'; cleanups == 1; "
            "throwaway removed; no manifest; Linux: Refused 'can't be opened'")
        # Review round 4, finding 2, the WHOLE outcome: a link in the manifest's
        # path is re-pointed after the folder was opened. The manifest is written
        # complete in the verified folder; the scan returns THAT location and
        # says the request moved; the CLI exits 3 naming the real location.
        lk_good = os.path.join(tmp, "lk_good")
        lk_other = os.path.join(tmp, "lk_other")
        os.makedirs(lk_good)
        os.makedirs(lk_other)
        lk = os.path.join(tmp, "lk")
        loc_rows = []
        for via in ("scan", "cli", "text"):
            if os.path.lexists(lk):
                audit01_export._rm_link(lk)
            audit01_export._mk_link(lk, lk_good)
            for f in os.listdir(lk_good):
                os.unlink(os.path.join(lk_good, f))
            lrec = {}

            def _swap(stage, d, info, lrec=lrec):
                if stage == "bound" and "hook" not in lrec:
                    lrec["hook"] = stage
                    audit01_export._rm_link(lk)
                    audit01_export._mk_link(lk, lk_other)
            req = os.path.join(lk, "manifest_%s.json" % via)
            protect._EXPORT_RACE_HOOK = _swap
            try:
                if via == "scan":
                    o_lk = _scan(os.path.join(eqd, "eq.blend"),
                                 args=["--json", "--manifest", "@OUT@/manifest.json"],
                                 outputs={"manifest.json": req})
                    res_lk = (o_lk.status, o_lk.files, o_lk.extra.get("output_moved"))
                else:
                    res_lk = cli.run(["--file", os.path.join(eqd, "eq.blend"),
                                      "--manifest", req] +
                                     (["--json"] if via == "cli" else []))
            finally:
                protect._EXPORT_RACE_HOOK = None
            real = os.path.join(lk_good, "manifest_%s.json" % via)
            ok_file = os.path.isfile(real) and os.path.getsize(real) > 0
            if via == "scan":           # checked now: the next pass empties lk_good
                try:
                    sc_same = len(res_lk[1]) == 1 and os.path.samefile(res_lk[1][0],
                                                                       real)
                except OSError:
                    sc_same = False
            loc_rows.append((via, lrec.get("hook"), res_lk if via == "scan" else
                             (res_lk[0], res_lk[1][:200]), ok_file,
                             os.path.lexists(req)))
            if via == "cli":            # the WHOLE output must be one JSON object
                try:
                    jd = json.loads(res_lk[1])
                except ValueError as exc:
                    jd = {"_unparsable": str(exc)}
                try:
                    j_same = os.path.samefile(jd.get("manifest_actual") or "", real)
                except OSError:
                    j_same = False
                j_ok = (isinstance(jd, dict) and jd.get("overall_exit") == 3 and
                        jd.get("scanned") is True and "NOT at" in jd.get("error", "")
                        and jd.get("manifest_requested") == os.path.abspath(req) and
                        j_same and isinstance(jd.get("report"), dict))
                loc_rows.append(("cli-json", j_ok, {k: jd.get(k) for k in (
                    "overall_exit", "error", "manifest_requested", "manifest_actual",
                    "_unparsable")}))
        sc, cl, cj, tx = loc_rows
        o_files, o_moved = sc[2][1], sc[2][2] or {}
        ok_loc = (sc[1] == "bound" and sc[2][0] == "scanned" and sc_same and
                  list(o_moved.values()) == o_files and sc[3] and not sc[4] and
                  cl[1] == "bound" and cl[2][0] == 3 and cl[3] and not cl[4] and
                  cj[1] is True and
                  tx[1] == "bound" and tx[2][0] == 3 and
                  tx[2][1].startswith("Failsafe: the manifest is complete at") and
                  "NOT at" in tx[2][1] and tx[3] and not tx[4])
        add("a link in the manifest's path re-pointed while it is written: the scan "
            "returns the REAL location and says the request moved; the CLI exits 3 "
            "naming it (--json: ONE parseable object with both locations)", ok_loc,
            loc_rows, "scanned, files = the verified file, output_moved set; CLI exit 3;"
            " JSON parses with error/requested/actual/overall_exit; text says 'NOT at'")
        code, txt = cli.run(["--file", os.path.join(nd, "top_abs.blend"), "--json"])
        try:
            d = json.loads(txt)
        except ValueError:
            d = {}
        add("--file on a refused project: exit 2, 'not scanned', the reason",
            code == 2 and d.get("scanned") is False and "absolute" in d.get("error", ""),
            (code, d.get("error")), "exit 2")
        bd = os.path.join(tmp, "batch")
        os.makedirs(bd)
        shutil.copy(os.path.join(eqd, "eq.blend"), os.path.join(bd, "a_clean.blend"))
        shutil.copytree(os.path.join(nd, "libs"), os.path.join(bd, "libs"))
        shutil.copy(os.path.join(nd, "top_abs.blend"), os.path.join(bd, "b_abs.blend"))
        code, txt = cli.run(["--batch", bd, "--json"])
        try:
            d = json.loads(txt)
        except ValueError:
            d = {}
        fl = {os.path.basename(f["file"]): f for f in d.get("files", [])}
        add("batch: a refused file is NOT scanned (exit 2) and the others are",
            fl.get("b_abs.blend", {}).get("refused") is True and
            fl.get("b_abs.blend", {}).get("exit") == 2 and
            fl.get("a_clean.blend", {}).get("protected") is True,
            {k: (v.get("exit"), v.get("error")) for k, v in fl.items()},
            "b_abs refused, a_clean protected")
        add("no throwaway folder is left behind", leftovers() == [], leftovers(), [])
    finally:
        try:
            bpy.ops.wm.read_homefile(use_empty=True)
        except Exception:
            pass
        shutil.rmtree(tmp, ignore_errors=True)
    return out


# ==================================================================== snapshot
def audit01_snapshot_tests():
    from failsafe import scene_eval as se, protect
    out, add = _rows("snapshot")
    tmp = tempfile.mkdtemp(prefix="fs_a01n_")
    safe = tuple(bpy.app.version[:3]) in se.SAVE_COPY_SAFE
    try:
        sd = os.path.join(tmp, "snap")
        b = build("snap", sd)
        add("setup: every cache kind built and listed for the before/after check",
            b.get("ok") and len(b.get("dirs") or []) >= 2,
            (b.get("error"), b.get("dirs")), ">= 2 cache folders")
        ch = b.get("changed") or []
        if safe:
            add("R3: on this Blender the session copy changes NO project cache file, "
                "for every cache kind", b.get("ok") and ch == [], ch[:6], [])
            add("round 10: …but the guard still refuses for an unbaked fluid domain "
                "(a copy at its first frame deletes its frames on this family)",
                bool(b.get("unbaked_fluid")) and
                b.get("would_touch") == b.get("unbaked_fluid"),
                (b.get("would_touch"), b.get("unbaked_fluid")),
                "exactly the unbaked fluid domains")
        else:
            unb = {"blendcache_sim", "cache_fluid"}
            add("R3: on this Blender the copy only touches unbaked point/fluid caches "
                "(never GN bakes, ocean, Alembic, baked files)",
                b.get("ok") and all(c.split("/")[0] in unb for c in ch), ch[:6],
                "only unbaked caches")
            add("R3: …and the guard refuses before any copy is written",
                bool(b.get("would_touch")), b.get("would_touch"), "non-empty")
        # Round 10: with the play head on the caches' first frame the guard
        # refuses on EVERY version, and a copy written anyway changes only the
        # unbaked caches (on 4.5.9/5.0.1 it deletes the fluid frames).
        cs = b.get("changed_start") or []
        add("round 10: at the caches' first frame the session copy is refused on "
            "every version (what a copy written anyway changes is only unbaked "
            "caches)", b.get("ok") and bool(b.get("would_touch_start")) and
            all(c.split("/")[0] in {"blendcache_sim", "cache_fluid"} for c in cs),
            {"guard": b.get("would_touch_start"), "copy changed": cs[:6]},
            "refused; only unbaked caches")
        # Round 10: the same refusal, at the first frame, through the test
        # render and the ordinary scan, and neither changes a project file.
        from failsafe import test_render as tr_s, engine as en_s
        import shutil as _sh
        sd2 = os.path.join(tmp, "snap_start")
        _sh.copytree(sd, sd2)
        bpy.ops.wm.open_mainfile(filepath=os.path.join(sd2, "sim.blend"),
                                 load_ui=False, use_scripts=False)
        scs = bpy.context.scene
        for f in range(1, 4):
            scs.frame_set(f)
        scs.frame_set(1)
        w0 = walk(sd2)
        trr = tr_s.start_test_render(frame=1, timeout=120)
        if not isinstance(trr, dict):
            trr = trr.cancel()
        try:
            en_s.run_all(bpy.context)
            scan_err = None
        except Exception as exc:
            scan_err = "%s: %s" % (type(exc).__name__, exc)
        r_ev = se.evaluate({scs.name: list(scs.objects)})
        w1 = walk(sd2)
        chg = sorted(k for k in set(w0) | set(w1) if w0.get(k) != w1.get(k))
        add("round 10: at the first frame the test render and the scan don't run "
            "the session copy and change no project file",
            trr.get("status") == "not run" and scan_err is None and
            r_ev.error is not None and chg == [] and leftovers() == [],
            {"test render": (trr.get("status"), (trr.get("message") or "")[:120]),
             "scan": scan_err, "evaluation": str(r_ev.error)[:120],
             "changed": chg[:6]}, "both refused, nothing changed")
        # Round 10: the throwaway folder of the in-session copy swapped for a
        # link right before Blender saves by name is caught (the evaluation is
        # refused, nothing is believed), and a throwaway folder that couldn't be
        # removed is reported, never silent.
        clean = os.path.join(tmp, "clean", "clean.blend")
        os.makedirs(os.path.dirname(clean))
        subprocess.run([bpy.app.binary_path, "-b", "--factory-startup",
                        "--python-expr", "import bpy\nbpy.ops.wm.save_as_mainfile("
                        "filepath=%r)" % clean], capture_output=True, timeout=300)
        bpy.ops.wm.open_mainfile(filepath=clean, load_ui=False, use_scripts=False)
        scc = bpy.context.scene
        decoy = os.path.join(tmp, "decoy")
        os.makedirs(decoy)
        from pathlib import Path
        from audit01_option_b import state
        for name in ("snapshot.blend", "snapshot.blend1", "transforms.json"):
            (Path(decoy) / name).write_bytes(b"existing")
        original = state(Path(decoy))
        real_ws = se.write_snapshot
        swapped = []

        def swap_then_save(path, data):
            wd = os.path.dirname(path)
            os.rename(wd, wd + "_aside")
            os.symlink(decoy, wd)
            swapped.append(wd)
            return real_ws(path, data)
        mark = list(protect.CLEANUP_LEFT)
        if os.name == "nt":
            # Making links needs a privilege the Windows runners don't give;
            # the swap check itself is the same code (verify_held).
            r_sw = types.SimpleNamespace(error="n/a protect (Windows links)")
            swapped, noted = ["n/a"], ["n/a"]
        else:
            se.write_snapshot = swap_then_save
            try:
                r_sw = se.evaluate({scc.name: list(scc.objects)})
            finally:
                se.write_snapshot = real_ws
            noted = [x for x in protect.CLEANUP_LEFT if x not in mark]
        swapped = [w for w in swapped if w != "n/a"] or swapped
        for wd in [w for w in swapped if w != "n/a"]:
            if os.path.islink(wd):
                os.unlink(wd)
            if os.path.isdir(wd + "_aside"):
                os.rename(wd + "_aside", wd)
            if os.path.isdir(wd) and not protect.rmtree_force(wd):
                shutil.rmtree(wd, ignore_errors=True)
        add("round 10: the session copy's throwaway folder swapped for a link right "
            "before the save is caught: the evaluation is refused, and the folder "
            "left at its name is reported",
            state(Path(decoy)) == original and bool(swapped) and r_sw.error is not None and
            "protect" in str(r_sw.error).lower() and bool(noted),
            {"swapped": bool(swapped), "error": str(r_sw.error)[:160],
             "reported left": noted[:2]}, "refused and reported")
        # The ordinary case, with cleanup failing: reported too (it was ignored).
        real_rm = protect.rmtree_force
        mark = list(protect.CLEANUP_LEFT)
        protect.rmtree_force = lambda *a, **k: False
        try:
            r_ok = se.evaluate({scc.name: list(scc.objects)})
        finally:
            protect.rmtree_force = real_rm
        noted2 = [x for x in protect.CLEANUP_LEFT if x not in mark]
        for n in leftovers():
            fp = os.path.join(protect.work_base(), n)
            if not real_rm(fp):
                shutil.rmtree(fp, ignore_errors=True)
        add("round 10: an evaluation folder that couldn't be removed is reported "
            "(control: the evaluation itself succeeded)",
            r_ok.error is None and bool(noted2) and leftovers() == [],
            {"error": r_ok.error, "reported left": noted2[:2]}, "reported")
        # Review finding 1: the save-copy guard trusts EXACT builds only. On an
        # unmeasured patch of each "safe" family, and on a version given without
        # its patch number, it must list the unbaked caches (76daf2b trusted them).
        wu = b.get("would_touch_unmeasured") or {}
        add("R3: the guard does NOT trust an unmeasured patch release of a safe "
            "family (x.y.999) or a version without its patch number",
            b.get("ok") and bool(wu) and all(bool(v) for v in wu.values())
            and bool(b.get("would_touch_no_patch")),
            (wu, b.get("would_touch_no_patch")), "non-empty for every one")
        # PHYS-04a contained: a linked library's cache is never written, even by
        # an evaluation that would write it uncontained.
        nd = os.path.join(tmp, "nested")
        build("nested", nd)
        n0 = walk(nd)
        bpy.ops.wm.open_mainfile(filepath=os.path.join(nd, "top.blend"),
                                 load_ui=False, use_scripts=False)
        n1 = walk(nd)
        sc = bpy.context.scene
        other = bpy.data.scenes.new("Other")
        for c in sc.collection.children:
            other.collection.children.link(c)
        objs = [o for o in bpy.data.objects if o.library is not None and
                o.type == "MESH"]
        # Round 8: in a background session with unbaked disk caches no session
        # copy is written at all (a pending edit makes 4.x/5.0 rewrite the
        # current frame). That refusal is checked first; this file was just
        # opened (nothing pending), so the contained evaluation itself is then
        # exercised with that one gate lifted, as before.
        r_bg = se.evaluate({"Other": objs})
        n_bg = walk(nd)
        add("round 8: in a background session with unbaked disk caches the isolated "
            "evaluation writes no session copy and says why (nothing changed)",
            r_bg.error is not None and (
                "unbaked cache frames" in str(r_bg.error) or
                # 5.2.3 (not in SAVE_COPY_SAFE) is refused one step earlier
                (not safe and "rewrite unbaked disk-cache files" in str(r_bg.error)))
            and n_bg == n1, (str(r_bg.error)[:160], n_bg == n1),
            "refused with the reason; nothing changed")
        _real_block = se.eval_block
        se.eval_block = lambda *a_, **k_: None
        try:
            r = se.evaluate({"Other": objs})
        finally:
            se.eval_block = _real_block
        n2 = walk(nd)
        if safe:
            unk = (getattr(r, "unknown", None) or {}).get("Other") or {}
            # On Windows + Blender 5.0 (CI) the contained evaluation couldn't read
            # a linked library at its original location (4.2/4.5 could; cause not
            # established): each such object must then be "couldn't verify"
            # NAMING the library (fail closed, never a value). A known limit.
            win_lib_unread = (protect.IS_WIN and r.error is None and unk and
                              all("couldn't be read there" in str(v) for v in unk.values()))
            add("PHYS-04a: the isolated evaluation runs contained and answers (Windows: "
                "or names the linked library it couldn't read)",
                (r.error is None and bool(r.values.get("Other"))) or win_lib_unread,
                (r.error, sorted(r.values.get("Other", {}))[:3],
                 str(getattr(r, "unknown", None))[:300]), "values")
        else:
            add("PHYS-04a: on this Blender the unbaked library cache stops the copy "
                "(couldn't verify, nothing written)", "rewrite unbaked" in
                str(r.error) and not r.values, r.error, "refused: caches")
        add("PHYS-04a: the library caches are unchanged by it", changes(n1, n2) == [],
            changes(n1, n2)[:5], [])
        bpy.ops.wm.read_homefile(use_empty=True)
        add("(the in-session open itself is the user's own; recorded only)", True,
            len(changes(n0, n1)), "recorded")
        # PHYS-04a refuses rather than run uncontained
        saved = protect.SUPPORTED_BLENDER
        protect.SUPPORTED_BLENDER = frozenset()
        try:
            fx = os.path.join(tmp, "fx.blend")
            bpy.ops.mesh.primitive_cube_add()
            bpy.ops.wm.save_as_mainfile(filepath=fx)
            o2 = bpy.data.scenes.new("O2")
            ob = bpy.context.active_object
            o2.collection.objects.link(ob)
            r = se.evaluate({"O2": [ob]})
        finally:
            protect.SUPPORTED_BLENDER = saved
        add("PHYS-04a refuses (couldn't verify) when protection isn't available",
            "couldn't be protected" in str(r.error) and not r.values,
            r.error, "couldn't be protected")
        # test render contained: a linked library with an unbaked cache
        from failsafe import test_render as tr
        bpy.ops.wm.open_mainfile(filepath=os.path.join(nd, "top.blend"),
                                 load_ui=False, use_scripts=False)
        t0 = walk(nd)
        # Round 9: in this background session with unbaked disk caches the test
        # render refuses first (an edit could be pending); the file was just
        # opened, nothing is pending, so the contained render is then exercised
        # with that one rule lifted.
        res_bg = tr.run_test_render(frame=5, timeout=600)
        real_eb = se.eval_block
        se.eval_block = lambda *a, **k: None
        try:
            res = tr.run_test_render(frame=5, timeout=600)
        finally:
            se.eval_block = real_eb
        t1 = walk(nd)
        if safe:
            add("the test render refuses in a background session with unbaked "
                "caches, then (rule lifted) runs contained (passes, or names missing "
                "add-ons)", res_bg.get("status") == "not run" and
                res.get("status") in ("passed", "unverified"),
                (res_bg.get("status"), res.get("status"), res.get("message")),
                "not run, then passed/unverified")
        else:
            add("the test render doesn't copy a session with unbaked caches on this "
                "Blender", res.get("status") == "not run" and "rewrite" in
                res.get("message", ""), res.get("message"), "not run: caches")
        add("…and leaves the linked library's caches unchanged",
            changes(t0, t1) == [], changes(t0, t1)[:5], [])
        saved = protect.SUPPORTED_BLENDER
        protect.SUPPORTED_BLENDER = frozenset()
        try:
            res = tr.run_test_render(frame=1, timeout=60)
        finally:
            protect.SUPPORTED_BLENDER = saved
        add("the test render doesn't run when it can't be protected",
            res.get("status") == "not run" and "protected" in res.get("message", ""),
            res.get("message"), "not run")
        add("no throwaway folder is left behind", leftovers() == [], leftovers(), [])
        # AUDIT-01 round 8 (outside review, critical): the ordinary in-session
        # scan must not evaluate a graph that deletes unbaked disk-cache frames.
        # A fresh child Blender builds each case, runs the real Failsafe code,
        # and lists every cache frame before the first evaluation and after.
        ins = build("insession", os.path.join(tmp, "insession"))
        cases = ("pending_evaluate", "pending_scan", "inactive_unbaked",
                 "inactive_baked")
        setup_ok = ins.get("ok") and all(
            isinstance(ins.get(c), dict) and ins[c].get("frames_before", 0) >= 10
            for c in cases) and all(ins.get(c, {}).get("open_scene") == "Empty"
                                    for c in cases[2:])
        add("in-session setup: each case has 10+ cache frames on disk (inactive "
            "cases: the empty scene is the open one)", setup_ok,
            {c: {k: (ins.get(c) or {}).get(k) for k in ("frames_before", "open_scene",
                                                        "setup_error")}
             for c in cases} if ins.get("ok") else ins.get("error"), "ok")

        def kept(c):
            r = ins.get(c) or {}
            dd = r.get("diff") or {}
            return bool(r) and not dd.get("removed") and not dd.get("modified") and \
                r.get("frames_after") == r.get("frames_before")
        add("in-session: an edit still pending when Failsafe evaluates another scene "
            "deletes no cache frame", kept("pending_evaluate"),
            {"diff": (ins.get("pending_evaluate") or {}).get("diff"),
             "same steps without Failsafe": (ins.get("pending_noop") or {}).get(
                 "diff")}, "nothing removed")
        add("in-session: an ordinary scan with an edit still pending deletes no cache "
            "frame", kept("pending_scan"),
            (ins.get("pending_scan") or {}).get("diff"), "nothing removed")
        iu = ins.get("inactive_unbaked") or {}
        add("in-session: an ordinary scan of a simulation in a scene that isn't open "
            "deletes no cache frame, and the check that would need it says why it "
            "couldn't verify",
            kept("inactive_unbaked") and any(
                "UNKNOWN" in st and "unbaked" in m for st, m in iu.get("check3", [])),
            {"diff": iu.get("diff"), "check3": iu.get("check3")},
            "nothing removed; check 3 UNKNOWN naming unbaked caches")
        # AUDIT-01 round 9 (outside review): the automatic pre-render check and
        # the test render, with the same pending edit, in this background session.
        rc = ins.get("pending_render_check") or {}
        add("round 9: the automatic pre-render check (the render handler) with an "
            "edit still pending changes no cache frame (content or time), and the checks that need the graph couldn't "
            "verify", rc.get("frames_before", 0) >= 10 and kept("pending_render_check")
            and (rc.get("result") or {}).get("unknown", 0) > 0,
            {"before": rc.get("frames_before"), "diff": rc.get("diff"),
             "result": rc.get("result"), "error": rc.get("error")},
            "10+ frames, nothing removed, couldn't-verify > 0")
        tr_ = ins.get("pending_test_render") or {}
        add("round 9: the test render with an edit still pending changes no cache "
            "file (content or time), attempts no session copy, and doesn't run",
            tr_.get("frames_before", 0) >= 10 and
            kept("pending_test_render") and
            (tr_.get("result") or {}).get("status") == "not run" and
            (tr_.get("result") or {}).get("copies_attempted") == 0,
            {"before": tr_.get("frames_before"), "diff": tr_.get("diff"),
             "result": tr_.get("result"), "error": tr_.get("error")},
            "10+ frames, nothing changed, no copy attempted, not run")
        # Round 9: a test render whose baked-cache copy fails leaves nothing.
        from failsafe import test_render as tr2
        bd = os.path.join(tmp, "baked_tr")
        os.makedirs(bd)
        bpy.ops.wm.read_homefile(use_empty=True)
        sc = bpy.context.scene
        sc.frame_start, sc.frame_end = 1, 5
        bpy.ops.mesh.primitive_ico_sphere_add()
        em = bpy.context.active_object
        em.modifiers.new("P", "PARTICLE_SYSTEM")
        em.particle_systems[0].settings.frame_end = 5
        em.particle_systems[0].point_cache.frame_end = 5
        bf = os.path.join(bd, "baked.blend")
        bpy.ops.wm.save_as_mainfile(filepath=bf)
        pc = em.particle_systems[0].point_cache
        pc.use_disk_cache = True
        with bpy.context.temp_override(scene=sc, point_cache=pc, object=em,
                                       active_object=em):
            bpy.ops.ptcache.bake(bake=True)
        bpy.ops.wm.save_mainfile()
        nbaked = len(os.listdir(os.path.join(bd, "blendcache_baked"))) \
            if os.path.isdir(os.path.join(bd, "blendcache_baked")) else 0
        real_copy2 = protect.copy_checked
        calls = []

        def failing_copy(a, b, *k, **kw):
            if a.endswith('.bphys'):
                calls.append(b)
            if len(calls) > 1:
                raise OSError(28, "No space left on device (simulated)")
            return real_copy2(a, b, *k, **kw)
        protect.copy_checked = failing_copy
        try:
            try:
                rr = tr2.run_test_render(frame=1, timeout=60)
                got = (rr.get("status"), rr.get("message", "")[:120])
            except Exception as exc:
                got = ("ESCAPED", "%s: %s" % (type(exc).__name__, exc))
        finally:
            protect.copy_checked = real_copy2
        add("round 9: a test render whose baked-cache copy fails says it didn't run "
            "and leaves no throwaway folder", nbaked >= 2 and len(calls) >= 2 and
            got[0] == "not run" and leftovers() == [],
            {"baked files": nbaked, "copies tried": len(calls), "result": got,
             "left": leftovers()}, "not run, nothing left")
        # Round 10 (supplemental review): a leftover throwaway folder is SHOWN to
        # the user by the test-render interface, not only recorded in the result.
        # (a) The real operator, refused after its folder exists (cache copy
        # fails) and cleanup can't prove the folder: panel text and the text
        # reported to the status bar name the leftover.
        import failsafe as fs_pkg
        from failsafe import operators as ops10
        wm = bpy.context.window_manager
        reg10 = False
        try:
            fs_pkg.register()
            reg10 = True
        except Exception:
            pass                       # already registered
        real_rm = protect.rmtree_force
        reported = []

        class _Recorder:
            """Stands in for the operator instance so the operator's own
            execute() runs unchanged and what it reports is recorded (Blender
            gives report() through its own data layer; it can't be replaced)."""
            _show = staticmethod(ops10.FAILSAFE_OT_test_render._show)

            def report(self, lv, msg):
                reported.append((sorted(lv), msg))
        calls.clear()
        protect.copy_checked = failing_copy
        protect.rmtree_force = lambda *a, **k: False
        try:
            try:
                r10 = list(bpy.ops.failsafe.test_render('EXEC_DEFAULT'))
            except Exception as exc:
                r10 = ["ESCAPED %s: %s" % (type(exc).__name__, exc)]
            panel_op = getattr(wm, "failsafe_test_render_message", "")
            calls.clear()
            try:
                r10b = sorted(ops10.FAILSAFE_OT_test_render.execute(
                    _Recorder(), bpy.context))
            except Exception as exc:
                r10b = ["ESCAPED %s: %s" % (type(exc).__name__, exc)]
        finally:
            protect.copy_checked = real_copy2
            protect.rmtree_force = real_rm
        left10 = leftovers()
        panel = getattr(wm, "failsafe_test_render_message", "")
        # The real button: its panel text names its own leftover folder. The
        # operator's execute (second refusal): status-bar text == panel text.
        named = len(left10) == 2 and \
            sum(n in panel_op for n in left10) == 1 and \
            sum(n in panel for n in left10) == 1
        shown_a = ("CANCELLED" in r10 and "left in place" in panel_op and named and
                   r10b == ["CANCELLED"] and len(reported) == 1 and
                   reported[0][1] == panel and "left in place" in panel and
                   reported[0][0] == ["WARNING"])
        for n in left10:                # the real cleanup now; it made them
            fp = os.path.join(protect.work_base(), n)
            if not real_rm(fp):
                shutil.rmtree(fp, ignore_errors=True)
        add("round 10: the test-render button, refused with a throwaway folder it "
            "couldn't remove, shows the leftover and where it is in the panel and "
            "the status bar", shown_a and leftovers() == [],
            {"op": r10, "exec": r10b, "left": left10, "panel": panel_op[-200:],
             "reported": [(lv, m[-200:]) for lv, m in reported[:1]]},
            "warning with the folder, both places")
        # (b) A finished job, here really cancelled, whose folder can't be
        # removed; then the operator's own display of passed / failed / crashed /
        # timed-out results carrying a leftover, and a control without one.
        real_rm = protect.rmtree_force
        job = None
        try:
            job = tr2.start_test_render(frame=1, timeout=120)
            if isinstance(job, dict):
                cres = job
            else:
                protect.rmtree_force = lambda *a, **k: False
                cres = job.cancel()
        finally:
            protect.rmtree_force = real_rm
        cl = list(cres.get("cleanup_left") or [])
        shown = {}
        st0 = wm.failsafe_test_render_status
        cases = [("cancelled", cres)] + [
            (st, {"status": st, "message": "The test render %s." % st,
                  "seconds": 1.0, "cleanup_left": ["/x/fs_x_%d" % i
                                                   for i in range(7)]})
            for st in ("passed", "failed", "crashed", "timed out")]
        for name, res in cases:
            text = ops10.FAILSAFE_OT_test_render._show(wm, res, bpy.context.scene)
            want = res.get("cleanup_left") or []
            shown[name] = (bool(want) and text == wm.failsafe_test_render_message
                           and "left in place" in text and want[0] in text and
                           text.startswith(res.get("message") or ""))
        ctl = ops10.FAILSAFE_OT_test_render._show(
            wm, {"status": "passed", "message": "Frame 1 rendered in 1.0 s.",
                 "seconds": 1.0}, bpy.context.scene)
        wm.failsafe_test_render_status = st0
        for fp in cl + [os.path.join(protect.work_base(), n) for n in leftovers()]:
            if os.path.isdir(fp) and not real_rm(fp):
                shutil.rmtree(fp, ignore_errors=True)
        if reg10:
            try:
                fs_pkg.unregister()
            except Exception:
                pass
        add("round 10: a cancelled test render whose folder can't be removed, and "
            "finished results with leftovers, show the warning; a clean result "
            "doesn't", cres.get("status") == "cancelled" and bool(cl) and
            all(shown.values()) and "left in place" not in ctl and
            "rendered" in ctl and leftovers() == [],
            {"cancel": {k: cres.get(k) for k in ("status", "cleanup_left")},
             "shown": shown, "control": ctl[:160]},
            "all shown; control clean")
        # Round 10 (outside reviews of ad02b93): Esc pressed after the child
        # Blender already finished, but before the next poll, gives the job's
        # own complete result exactly once and cleans up (it returned None and
        # left the copy behind).
        job = tr2.start_test_render(frame=1, timeout=120)
        if isinstance(job, dict):
            esc = ("NOT STARTED", job.get("message"))
            esc_ok = False
        else:
            job.proc.wait()
            r1 = job.cancel()
            r2 = job.cancel()
            esc = (r1 and r1.get("status"), r1 is r2, leftovers())
            esc_ok = isinstance(r1, dict) and r1 is r2 and \
                r1.get("status") in ("passed", "failed", "crashed") and \
                leftovers() == [] and job not in tr2._ACTIVE
        add("round 10: Esc after the test render's child already finished gives "
            "its result once and removes the copy", esc_ok, esc,
            "a result, the same both times, nothing left")
        # Quitting Blender, opening another file, switching the add-on off, or
        # Blender ending the operator: the running child is stopped and its
        # copy removed (the child ran on, the copy stayed).
        from failsafe import handlers as h10
        stops = {}
        try:
            fs_pkg.register()
            reg10 = True
        except Exception:
            reg10 = False
        stops["load_pre handler installed"] = \
            h10.failsafe_stop_test_renders in bpy.app.handlers.load_pre
        stops["quit hook"] = callable(getattr(tr2, "_at_exit", None))
        jl = tr2.start_test_render(frame=1, timeout=300)
        if isinstance(jl, dict):
            stops["file load"] = ("NOT STARTED", jl.get("message"))
        else:
            h10.failsafe_stop_test_renders(None)       # what opening a file runs
            stops["file load"] = (jl.proc.poll() is not None and
                                  jl not in tr2._ACTIVE and leftovers() == [])
        jq = tr2.start_test_render(frame=1, timeout=300)
        if isinstance(jq, dict):
            stops["quit"] = ("NOT STARTED", jq.get("message"))
        else:
            tr2._at_exit()                             # what quitting runs
            stops["quit"] = (jq.proc.poll() is not None and leftovers() == [])

        class _OpStub:
            _show = staticmethod(ops10.FAILSAFE_OT_test_render._show)
            _timer = None
        jo = tr2.start_test_render(frame=1, timeout=300)
        if isinstance(jo, dict):
            stops["operator cancel"] = ("NOT STARTED", jo.get("message"))
        else:
            stub = _OpStub()
            stub._job = jo
            ops10.FAILSAFE_OT_test_render.cancel(stub, bpy.context)
            stops["operator cancel"] = (jo.proc.poll() is not None and
                                        leftovers() == [] and
                                        wm.failsafe_test_render_status == "cancelled")
        wm.failsafe_test_render_status = st0
        try:
            fs_pkg.unregister()
            stops["handler removed with the add-on"] = \
                h10.failsafe_stop_test_renders not in bpy.app.handlers.load_pre
        except Exception as exc:
            stops["handler removed with the add-on"] = "unregister: %s" % exc
        if not reg10:
            try:
                fs_pkg.register()            # it was registered before: as it was
            except Exception:
                pass
        add("round 10: a running test render is stopped and its copy removed when "
            "a file is opened, Blender quits, the add-on is switched off or Blender "
            "ends the operator", all(v is True for v in stops.values()), stops,
            "all True")
        # Round 9: an inactive point-cache slot's folder is protected.
        from failsafe import protected_scan as ps9
        sd9 = os.path.join(tmp, "slots")
        sl = build("slots", sd9)
        ext = os.path.join(sd9, "ext_missing")
        dests = None
        try:
            pj = ps9.build(sl.get("blend") or os.path.join(sd9, "slots.blend"),
                           bpy.app.binary_path, tuple(bpy.app.version[:3]))
            try:
                dests = [os.path.normcase(x) for x in pj.cache_dests]
            finally:
                pj.cleanup()
        except Exception as exc:
            dests = "%s: %s" % (type(exc).__name__, getattr(exc, "reason", exc))
        add("round 9: the inspection lists the folder of an INACTIVE point-cache slot",
            sl.get("ok") and sl.get("slots") == 2 and isinstance(dests, list) and
            os.path.normcase(os.path.normpath(ext)) in dests,
            {"setup": {k: sl.get(k) for k in ("ok", "slots", "active", "inactive",
                                              "error")}, "dests": dests},
            "2 slots, ext_missing listed")
        o9 = _scan(os.path.join(sd9, "slots.blend"),
                   args=["--json", "--manifest", "@OUT@/manifest.json"],
                   outputs={"manifest.json": ext})
        add("round 9: a manifest can't take the name of an inactive cache slot's "
            "missing folder", o9.status == "refused" and not os.path.lexists(ext),
            (o9.status, o9.reason[-140:], os.path.lexists(ext)),
            "refused, nothing at the name")
        okm = os.path.join(sd9, "manifest_ok.json")
        o9b = _scan(os.path.join(sd9, "slots.blend"),
                    args=["--json", "--manifest", "@OUT@/manifest.json"],
                    outputs={"manifest.json": okm})
        add("round 9 control: the same project's manifest elsewhere is written",
            o9b.status == "scanned" and os.path.isfile(okm),
            (o9b.status, o9b.reason[-140:]), "scanned, written")
        ib = ins.get("inactive_baked") or {}
        add("in-session control: with the cache baked the same scan still evaluates "
            "that scene (check 3 finds the overlap) and changes nothing",
            kept("inactive_baked") and any("WARNING" in st or "FAIL" in st
                                           for st, _m in ib.get("check3", [])),
            {"diff": ib.get("diff"), "check3": ib.get("check3")},
            "nothing removed; check 3 reports the overlap")
    finally:
        try:
            bpy.ops.wm.read_homefile(use_empty=True)
        except Exception:
            pass
        shutil.rmtree(tmp, ignore_errors=True)
    return out
