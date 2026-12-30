# SPDX-License-Identifier: GPL-3.0-or-later
"""AUDIT-01 experiment 1. Run only on synthetic disposable Ubuntu Actions VMs.

The CI harness supplies an existing empty mount point. Only the tmpfs view
receives experiment files. No application removal, sweep, or explicit unmount.
The unaffected C05 extension still refuses POSIX workspaces.
"""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import select
import shutil
import signal
import struct
import subprocess as sp
import sys
import time

HERE = Path(__file__).resolve()
ROOT = HERE.parents[2]
BASE = Path.cwd()
CONTROL = BASE / "fixture"
VIEW = BASE / "view"
LIBC = ctypes.CDLL(None, use_errno=True)
UNMOUNT = 0x2000


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def report(*parts):
    print("A01", *parts, flush=True)


def snapshot(base):
    result = {}
    for p in [base, *sorted(base.rglob("*"))]:
        st = p.lstat()
        result[str(p.relative_to(base))] = (st.st_dev, st.st_ino, st.st_mode,
            st.st_size, st.st_mtime_ns, st.st_ctime_ns,
            hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None)
    return result


def command(path, mode):
    cmd = [os.environ["BLENDER"], "-b", "--factory-startup", "-Y",
           "--python-exit-code", "23"]
    if mode != "control":
        cmd.append(str(path / "project/main.blend"))
    return cmd + ["--python", str(HERE.with_name("a01_workspace_blender.py")), "--", mode]


def environment(path):
    out = path / "out"
    tmp = out / "tmp"
    tmp.mkdir(parents=True)
    home = path / "home"
    home.mkdir()
    return dict(os.environ, HOME=str(home), TMPDIR=str(tmp), TEMP=str(tmp),
                TMP=str(tmp), FS_TR_OUT=str(out), FS_TR_PNG=str(out / "frame_.png"),
                FS_TR_FRAME="1", PYTHONDONTWRITEBYTECODE="1")


def capability():
    return int(next(s.split()[1] for s in Path("/proc/self/status").read_text().splitlines()
                    if s.startswith("CapEff:")), 16)


def setup(mode, watch, host_ns, host_uid):
    # uid zero here maps only to the invoking non-root uid, never to host root.
    require(os.readlink("/proc/self/ns/mnt") != host_ns and
            Path("/proc/self/uid_map").read_text().split() == ["0", host_uid, "1"],
            "not in the requested private mount and user namespaces")
    sp.run(["mount", "-n", "-t", "tmpfs", "-o", "size=256M,nodev,nosuid,noexec,mode=0700",
            "tmpfs", str(VIEW)], check=True)
    require(VIEW.is_mount() and VIEW.stat().st_dev != BASE.stat().st_dev,
            "new filesystem missing")
    require(LIBC.inotify_add_watch(int(watch), os.fsencode(VIEW), UNMOUNT) == 1,
            "cannot monitor kernel unmount")
    os.close(int(watch))
    report("private tmpfs mounted", os.readlink("/proc/self/ns/mnt"), "mapped to", host_uid)
    os.execvp("setpriv", ["setpriv", "--bounding-set=-all", "--no-new-privs",
                          sys.executable, "-B", str(HERE), "worker", mode])


def worker(mode):
    require(capability() == 0 and VIEW.is_mount(), "unexpected privilege or mount")
    sys.path.insert(0, str(ROOT / "failsafe"))
    import protect
    report("worker CapEff", capability(), protect.mechanism(), protect.landlock_abi())
    env = environment(VIEW)
    source = CONTROL / "project"
    staged = VIEW / "project"
    shutil.copytree(source, staged, copy_function=shutil.copyfile)
    require({p.relative_to(source): p.read_bytes() for p in source.rglob("*") if p.is_file()}
            == {p.relative_to(staged): p.read_bytes() for p in staged.rglob("*") if p.is_file()},
            "fixture copy mismatch")
    before = snapshot(staged)
    marker = VIEW / "owned-marker"
    marker.write_bytes(b"synthetic-A01")
    env["FAILSAFE_CONTAINED"] = str(marker)
    png = Path(env["FS_TR_PNG"])
    png.touch(exist_ok=False)
    policy = {"allow": [env["TMPDIR"], env["HOME"]], "outputs": [str(png)]}
    launcher = [sys.executable, "-B", str(ROOT / "failsafe/protect.py"),
                "_ll", json.dumps(policy), "--"]
    sp.run(launcher + command(VIEW, mode), cwd=VIEW, env=env, check=True)
    unchanged = before == snapshot(staged)
    empty = not any(Path(env["TMPDIR"]).iterdir())
    report(mode, "staged inputs intact", unchanged, "Blender session gone", empty,
           "PNG bytes", png.stat().st_size, "owned marker still present", marker.exists())
    require(unchanged and empty and marker.is_file(), "unexpected staged or session state")
    require((mode == "normal" and png.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
            or (mode == "cancel" and png.stat().st_size == 0), "unexpected output")


def unmounted(fd):
    # An open mount-namespace descriptor would keep it alive. An inotify watch
    # instead reports IN_UNMOUNT when Linux tears down the watched filesystem.
    until = time.monotonic() + 8
    while select.select([fd], [], [], max(0, until - time.monotonic()))[0]:
        data = os.read(fd, 8192)
        i = 0
        while i < len(data):
            wd, mask, _, size = struct.unpack_from("iIII", data, i)
            i += 16 + size
            if wd == 1 and mask & UNMOUNT:
                return True
    return False


def trial(mode, reference):
    fd = LIBC.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
    require(fd >= 0, "no inotify")
    cmd = ["unshare", "--user", "--map-root-user", "--mount", "--propagation", "private",
           sys.executable, "-B", str(HERE), "setup", mode, str(fd),
           os.readlink("/proc/self/ns/mnt"), str(os.getuid())]
    report(mode, "starting")
    proc = sp.Popen(cmd, stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.STDOUT,
                    pass_fds=(fd,), start_new_session=True, text=True)
    ready = isolated = cancelled = session_clean = False
    frame = None
    try:
        for line in proc.stdout:
            line = line.strip()
            if line.startswith("A01_READY "):
                pid, temp = json.loads(line.split(" ", 1)[1])
                require(not ready and Path(temp).parent == VIEW / "out/tmp",
                        "invalid checkpoint")
                ready = True
                # Read-only visibility check of our own waiting Blender child's
                # synthetic session witness, from its normal same-UID parent.
                witness = Path(temp) / "session-witness"
                ordinary_hidden = not witness.exists() and not any(VIEW.iterdir())
                try:
                    data = (Path("/proc") / str(int(pid)) / "root" /
                            witness.relative_to("/")).read_bytes()
                    require(data == b"owned CI marker", "wrong witness")
                    visibility = "readable"
                except PermissionError:
                    visibility = "permission denied"
                except OSError as exc:
                    visibility = "inconclusive " + str(exc.errno)
                isolated = ordinary_hidden and visibility == "permission denied"
                report(mode, "Blender temp", Path(temp).name, "hidden via host path",
                       ordinary_hidden, "same-account witness", visibility)
                if mode == "forced":
                    os.killpg(proc.pid, signal.SIGKILL)
                else:
                    proc.stdin.write(mode + "\n")
                    proc.stdin.flush()
            elif line.startswith("A01_FRAME "):
                frame = line.split()[1]
            else:
                cancelled |= "A01 cancellation acknowledged" in line
                session_clean |= "Blender session gone True" in line
                if line and not line.startswith("Fra:"):
                    print(line, flush=True)
        rc = proc.wait(timeout=10)
        disposed = unmounted(fd) if ready else False
        functional = ready and ((mode == "normal" and rc == 0 and session_clean and frame == reference)
            or (mode == "cancel" and rc == 0 and session_clean and cancelled and not frame)
            or (mode == "forced" and rc == -signal.SIGKILL))
        report(mode, "exit", rc, "functional", functional, "frame", frame,
               "IN_UNMOUNT observed", disposed, "isolation check", isolated)
        return ready, functional and disposed and isolated
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
        os.close(fd)


def main():
    require(os.getuid() != 0 and capability() == 0, "require unprivileged runner")
    report("host UID", os.getuid(), "CapEff", capability())
    CONTROL.mkdir()
    (CONTROL / "project").mkdir()
    (CONTROL / "unrelated").write_bytes(b"unrelated CI data")
    VIEW.mkdir()
    env = environment(CONTROL)
    result = sp.run(command(CONTROL, "control"), env=env, cwd=CONTROL, timeout=100,
                    stdout=sp.PIPE, stderr=sp.STDOUT, text=True)
    if result.returncode:
        print(result.stdout[-3000:])
    result.check_returncode()
    ref, = [s.split()[1] for s in result.stdout.splitlines() if s.startswith("A01_FRAME ")]
    report("reference silhouette", ref, "cache files", len(list(CONTROL.rglob("*.bphys"))))
    before = snapshot(BASE)
    passed = True
    for mode in ("normal", "cancel", "forced"):
        ready, ok = trial(mode, ref)
        intact = before == snapshot(BASE)
        report(mode, "source, cache, unrelated data and host mount point intact", intact)
        require(intact, "host fixture changed")
        passed &= ok
        if not ready:
            report("missing prerequisite or checkpoint, later modes untested")
            break
    require(passed, "Experiment 1 criteria not met, see individual observations")


if __name__ == "__main__":
    require(os.getenv("GITHUB_ACTIONS") == "true" and
            os.getenv("GITHUB_REF_NAME") == "fs-ci-a01-linux-01" and
            sys.platform == "linux" and BASE == Path(os.environ["RUNNER_TEMP"]) / "a01-linux",
            "dedicated Linux CI only")
    signal.alarm(420)
    if sys.argv[1:2] == ["setup"]:
        setup(*sys.argv[2:])
    elif sys.argv[1:2] == ["worker"]:
        worker(sys.argv[2])
    else:
        main()
