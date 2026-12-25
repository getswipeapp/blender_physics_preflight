# AUDIT-01: can a scan avoid writing to the user's project? (investigation)

Status: **investigation only, nothing implemented.** Implementing any of the
proposals below needs Keith's authorization (relayed reviewer recommendation,
2026-12-15). `failsafe/batch.py` is frozen under the AUTO-05 review.
All evidence is builder-reported CI. Blender was never run on the owner's Mac.

## How it was measured

Throwaway branch `rpf-tmp-iso` (rounds 1 and 2), created in a separate git worktree.
Runs: round 1 `49705843032` (Linux + macOS) and `49705843029` (Windows); round 2
`49707962793` and `49707962710`. Coverage: Linux, macOS and Windows on Blender 4.2.9,
4.5.9, 5.0.1 and 5.2.3. All 12 combinations ran, and they agree with each other on
every row below.

Fixtures, each built fresh in its own temp root (`tests/investigations/isolation_child.py` and
`isolation_driver.py`, kept as evidence; not part of the suite. The throwaway
branch only added a temporary `main()` that printed the driver's JSON). Every cache is unbaked, on disk, and filled by playing frames 1-20:

| kind | where the cache lives |
|---|---|
| `rel` | `proj/blendcache_rel` next to the file |
| `symlink` | `proj/blendcache_symlink` is a (relative) symlink to `outside/` |
| `linked` | the object is linked from `lib/lib.blend`; its cache is `lib/blendcache_lib` |
| `linkedsim` | as `linked`, plus a data-API scene with an animated physics object (forces the PHYS-04a snapshot) |
| `absfluid` | a gas fluid domain, cache type Replay, `cache_directory` at an ABSOLUTE path |

Integrity check: the whole temp root is snapshotted (every file's size, SHA-256 and
mtime, plus additions and deletions) before and after each step. The root includes
the library, the symlink target and the absolute cache folder.

## Findings

| # | what was done | result (all 12 combinations) |
|---|---|---|
| F1 | open the original (scripts off) | `rel`: 19 of 20 cache frames **deleted**. `symlink`: the 19 frames are deleted **in the symlink target** |
| F2 | link a library object into a file and evaluate it (fixture build) | 19 of 20 frames of the **library's** cache deleted. So opening any file that links a library with an unbaked disk cache damages that library |
| F3 | copy only the `.blend` to a temp folder, open and evaluate the copy | no change to anything, in every kind |
| F4 | copy the `proj/` folder (symlinks kept as links), open and evaluate | no change in these fixtures. The symlink was relative, so in the copy it dangled. An **absolute** symlink would still reach the original (not tested) |
| F5 | never open: blank session, `bpy.data.libraries.load(file)` of its objects (append, and link), nothing put in a scene | no change to anything. It still reports every point cache's disk/baked/external state, absolute fluid cache folders, and linked libraries with their paths |
| F6 | session copy opened by a child Blender, frames 1 and 5 set (the PHYS-04a / test-render shape) | `linked`, `linkedsim`: the child **wrote into the library's cache** (one frame added, one rewritten). On 5.2.3 the save also rewrote a frame's mtime (the known rev 31 effect) |
| F7 | product `test_render.run_test_render(frame=5)` on `linked` and `linkedsim` | **4.2, 4.5, 5.0: wrote into the library's cache** (frame added, frame rewritten), on all three OSes, although the render itself failed (fixture has no camera). 5.2.3: refused by the rev 31 guard |
| F8 | product `engine.run_all` on `linkedsim` (PHYS-04a ran: `evaluate` called once) | no write measured. The child evaluates only the current frame, which existed. **Not proof of safety** |
| F9 | `absfluid`, every mode | no write measured. The children only set frames whose cache existed. **Not proof of safety** for an absolute cache folder |

## What this means

- **Batch scanning, both modes** (`batch.py` isolated workers, `cli.run_batch`
  in-process): both open the original, so F1 and F2 apply. A batch scan deletes
  unbaked cache frames in the project, in symlink targets, and in linked libraries.
- **Single-file CLI** (`blender -b -Y shot.blend ...`): the documented command opens
  the original, so F1 and F2 apply as well. Blender does this, not Failsafe. The
  documentation has to say so, or the command has to change.
- **Test render (RPF-17):** a new P0 on 4.2, 4.5 and 5.0 (F7). The rev 31 guard only
  refuses on 5.2.3.
- **PHYS-04a:** no write measured (F8). It shares the shape of F6, so it should fail
  closed on the same condition.
- **The opposite direction is safe** (F3, F5). A copy that cannot reach the project
  does not write to it, and `libraries.load` can read a file's cache and library
  layout without opening it.

## Proposed design (for Keith's decision)

1. **Pre-read gate (F5)**, before any original is opened. A child Blender appends
   (or links) the file's objects into an empty session and reports:
   - unbaked disk caches, including on linked objects;
   - External caches;
   - absolute or `..` cache paths;
   - fluid cache folders;
   - linked libraries;
   - whether `blendcache_<name>` (or any cache folder) is a symlink or resolves
     outside the project.

   The parent decides from that report alone.
2. **Isolated scan:** copy the `.blend`, and its relative `blendcache_*` folders
   dereferenced into real files, into a fresh temp folder. Open only the copy, with
   `-Y`. The integrity check (size, SHA-256, mtime, adds and deletes) runs over the
   project folder and every resolved library and cache path, and fails the file if
   anything changed.
3. **Refuse before opening** when the copy can't be isolated:
   - a linked library with an unbaked disk cache (F2/F6);
   - an absolute or outside-reaching cache path;
   - a symlinked cache folder whose target can't be copied;
   - an unreadable pre-read.

   The file is reported as **not scanned**, with the reason and a fix (bake, or turn
   off Disk Cache). It counts as an UNKNOWN-class exit and is never treated as clean.
4. **Same condition for the in-session paths:** `scene_eval.snapshot_would_touch_project`
   and the test render also refuse on any version when a cache belongs to a linked
   library or resolves outside the throwaway copy. This extends the rev 31 guard,
   which only covers 5.2.3.
5. **Linked libraries without caches:** the copy's relative library paths break, so
   the scan would see missing libraries, which is a false finding. Option (a): refuse
   these too. Option (b): pass the copy absolute library paths. F2 shows that linking
   evaluates the library's caches, so (b) is safe only when the pre-read finds no
   unbaked disk cache in any library. This needs one more measurement before it is
   chosen.
6. **Consolidation:** built on `6af944c` (SEC-01: `-Y` in workers, `use_scripts=False`
   in-process) and `0493082` (AUTO-05) as a new candidate branch. The frozen commits
   and their review evidence are not modified.

## Tests the implementation would need

Discriminating, cross-platform (Linux, macOS, Windows; 4.2 to 5.2.3):

- every F-row above as a regression: each project kind times each scan path (both
  batch modes, single-file CLI, PHYS-04a, test render);
- for each path, the integrity check over contents, mtimes, additions and deletions,
  including library, symlink-target and absolute-cache roots;
- a positive control in each run (a plain open of the original deletes frames), so
  the integrity check is shown to see writes;
- refusals happen before any Blender process opens the original (the pre-read
  child's own integrity check, and no worker spawned for a refused file);
- a run against the pre-change code that fails on behaviour.

## Not yet measured

- an absolute symlink inside the project;
- a fluid or rigid-body cache whose current frame is missing (F8/F9 only set frames
  that existed);
- Alembic/USD cache files and VDB volume sequences;
- nested libraries;
- Windows junction points.

## Reviewer conditions (relayed 2026-12-16) and how the design answers them

The reviewer conditionally accepted this design for development, **pending Keith's
authorization**. Nothing below is implemented. Each condition, and the design change
it needs:

1. **Isolation before Blender opens or evaluates project data.** The integrity check
   only proves a write didn't happen; it isn't the protection. The protection is that
   no Blender process opens, links or evaluates an original:
   - the pre-read child reads library and cache settings with `libraries.load` only
     (F5: nothing is put in a scene, nothing is evaluated);
   - every scan opens a mirrored copy (item 2), never the original.
2. **Recursive libraries, absolute paths, symlinks, shared caches, unresolved
   dependencies.** The pre-read becomes a closure walk:
   - it pre-reads each library file in turn (de-duplicated by real path, with a depth
     limit) and collects every cache and library path in the whole closure;
   - **mirrored closure:** the `.blend` files of the closure and their relative cache
     folders are copied into one temp root, at the same relative positions under the
     closure's common ancestor. Relative library links in the copy then resolve to
     the copies, not the originals. Symlinks and junctions are dereferenced into real
     files, so nothing in the mirror can point back at project data;
   - refuse before open when the closure can't be mirrored:
     - an absolute library path or absolute cache path (this is how caches shared
       between shots are usually set up);
     - a missing or unreadable library;
     - a symlink cycle or unreadable target;
     - a closure over the size limit;
     - a pre-read error or timeout.
3. **Fail closed.** Every refusal reports the file as **not scanned**, with the
   reason, and exits UNKNOWN-class (exit 2), never clean. The same applies to:
   - any path the pre-read can't classify;
   - any Blender version outside the measured table.
4. **Single-file CLI.** The documented form `blender -b shot.blend --python-expr
   "...cli.main()"` has Blender open the original before Failsafe runs. F1 shows that
   this open alone deletes unbaked cache frames, so the documented form can't be made
   safe. Redesign:
   - New form: `blender -b --factory-startup -Y --python-expr "...cli.main()" --
     --file shot.blend`. It runs the same pre-read, mirror and child path as a batch
     of one.
   - When `main()` finds a file already open, it can't undo what Blender did. It
     reports "opened by Blender before Failsafe could protect it; rerun with
     `--file`" and exits 2 (unverified). A file opened by Failsafe's own child is
     recognised by its marker, so this message is not shown for it.
   - The README and the help text change to the new form.
5. **Both batch modes, and every snapshot and render path:**
   - the isolated batch and the in-process (`--no-isolate`) batch both open only the
     mirror;
   - the in-session snapshot, the PHYS-04a child and the test render keep the
     extended guard from design item 4: they refuse on every version when a cache
     belongs to a linked library or resolves outside the throwaway copy.
6. **SEC-01 and AUTO-05:**
   - the build starts from `6af944c` + `0493082` in a separate worktree;
   - the pre-read child, the mirror opens and the workers all run with `-Y` and
     `use_scripts=False`;
   - the SEC-01 regression rows stay in the suite;
   - the frozen commits and their evidence are not touched.
7. **Behavioural tests on all 12 configurations:**
   - the "Tests the implementation would need" list above, plus one row for each
     refusal reason in item 2;
   - a row checking that the old CLI form exits 2;
   - a discriminating run against the pre-change code that fails on behaviour.

**Measurements needed before or during the build** (CI only), added to the list above:
- whether `libraries.load` on the top file lists indirect libraries, or whether each
  library has to be pre-read itself;
- whether opening a mirrored top file whose relative links resolve to mirrored
  libraries leaves the originals untouched in every combination. This is the
  positive proof that the mirror isolates.

## Revision 2: reviewer verdict NEEDS CHANGE (relayed 2026-12-16)

The verdict asks for five more requirements before implementation. Nothing is
implemented, and implementation still needs Keith's authorization. The integrity
tests are **evidence only**; the protection is items R1 and R2 below.

### R1. Blender never holds an original, and the OS enforces it where it can

**Copy before Blender reads anything.** The pre-read changes: Blender no longer reads
original files at all.
- The parent (plain Python, no Blender) opens each original read-only
  (`O_RDONLY`, `O_NOFOLLOW` where a link isn't expected) and copies its bytes into the
  mirror.
- The pre-read child then reads **the copy**. `libraries.load` lists library and cache
  paths as strings and does not open the libraries.
- The parent resolves those strings against the original's folder, copies the next
  files, and repeats.

Every Blender process gets only mirror paths, `--factory-startup` and `-Y`.

**OS enforcement on the Blender children**, where it can be measured to work:

| OS | Mechanism | Allows writes only to | Status |
|---|---|---|---|
| Linux | Landlock (kernel 5.13+, set up in a small launcher via `ctypes` before `exec`) | the mirror and a private temp folder | to measure: kernel support on CI runners; that Blender starts under it |
| macOS | `sandbox-exec` with a profile that denies `file-write*` outside the mirror and temp | the same | to measure: still works on current macOS (deprecated, but present); Blender starts under it |
| Windows | a low-integrity token for the child (`CreateProcessAsUser` via `ctypes`), with the mirror labelled low integrity | the mirror only (by default a low-integrity process can't write to the user's files) | to measure: Blender starts and renders at low integrity |

**Equivalent containment where OS enforcement isn't available.** This is the
proof-by-construction case:
- Blender holds only mirror paths;
- R2's validation shows that every writable path the mirror can reach resolves inside
  the mirror.

This is weaker than OS enforcement for one reason: R2 depends on a complete list of
Blender's writable path properties (see R2), and an unknown one would escape it.
**Decision for Keith and the reviewer:** whether a platform without measured OS
enforcement runs on containment-by-construction, or refuses (R5). The builder
recommends refusing until enforcement is measured on that platform.

### R2. Path containment, complete dependencies, junctions, changes during copying

- **Containment check.** After mirroring, a sandboxed child pre-reads the mirror
  again. The parent then checks every path Blender could write to, resolved with
  `realpath`, case-folded on macOS and Windows, with junctions and reparse points
  resolved. Each must be inside the mirror root; if not, the file is refused.
  - The list of writable paths is a table, per Blender version, of every property
    that names a write location:
    - point caches, including linked objects;
    - fluid domain cache folders;
    - Geometry Nodes bake folders;
    - Ocean modifier bake folders;
    - Dynamic Paint output;
    - simulation and physics bake folders;
    - render output and File Output nodes;
    - sequencer proxies and the movie-clip cache;
    - Alembic/USD export targets set on the scene.
  - A test row fails if a Blender version exposes a path property the table doesn't
    classify, found by walking RNA for `subtype == 'DIR_PATH'/'FILE_PATH'`. An
    unclassified property means refusal.
- **Dependencies are complete.**
  - The closure walk ends only when the mirror's own pre-read lists no library that
    hasn't been copied.
  - Any missing, unreadable or over-limit library refuses the file.
  - A library cycle is fine: libraries are de-duplicated by resolved identity, which
    is device + inode, or the file ID on Windows.
- **Symlinks and Windows junctions.**
  - Each path component is checked with `lstat`. On Windows,
    `st_file_attributes & FILE_ATTRIBUTE_REPARSE_POINT` and the reparse tag are also
    checked.
  - Symlinks and junctions inside the closure are dereferenced into real files in the
    mirror.
  - An unknown reparse tag (cloud placeholders, dedup and so on), a link cycle, or a
    target that can't be read refuses the file.
- **Changes between inspection and copy.**
  - Each file is copied from an open descriptor. `fstat` (size, mtime, inode/file ID)
    and SHA-256 are recorded before and after the read.
  - If they differ, the file is copied again once, then refused.
  - After the scan, the parent `stat`s the originals again. Any change makes the
    result **UNKNOWN**: "the project changed during the scan".

### R3. The mirror's findings mean the same as the original's

The mirror differs from the original in these ways:
- its location (`//` paths, `bpy.data.filepath`);
- symlinks are dereferenced;
- permissions and ownership;
- only `.blend` files and caches are copied, not textures or other inputs.

Every check is classified once, in a table that a test keeps complete:
- **Location-independent** (scene settings, materials, physics settings): the mirror
  result is used as it is.
- **Location-dependent** (missing or relative files, output-folder writability, cache
  presence and size, symlink checks, absolute-path checks):
  - the child reports the paths in mirror space;
  - the parent maps them back to original paths and evaluates the check against the
    original through a read-only `stat` or `access`;
  - if it can't, for example a network path or permission denied, the check is
    **UNKNOWN**, never clean.
- **Checks that can't be classified**, or that need the original opened: **UNKNOWN**,
  with the reason.

Equivalence evidence:
- a test-only corpus of fixtures where opening the original is harmless (no unbaked
  caches);
- each fixture is scanned twice, as an original open and through the mirror, and the
  reports must match row by row, apart from the path mapping;
- one fixture per location-dependent check shows the mapped-back result is right
  (for example, a texture missing in the original is reported missing; a texture
  present is not reported missing just because it wasn't copied).

### R4. All rev 31 and rev 32 safety fixes are kept

The candidate is built in a separate worktree from the dev branch tip
(`rpf-guard02r-rpf16`, which holds rev 31 and 32), with SEC-01 `6af944c` and AUTO-05
`0493082` brought in. The frozen branches and commits are not modified.

The changes that must survive, each with its regression row in the suite:
- `d2bfb22`: F12 can't be hidden by a profile, and the test render runs with `-Y`;
- `102a576`: the snapshot fails closed on 5.2.3 (`SAVE_COPY_SAFE`), the test render
  is built from a save copy without `libraries.write`, and the project-write audit
  group exists;
- `795af05`: audit round 2;
- `17243f2`: the manifest text limit;
- `48a02ba`, `72f9b28`, `fbcdbf1`: the discriminating test rows;
- SEC-01: `-Y` in the workers, and `use_scripts=False` in-process;
- AUTO-05 behaviour.

Where the two lines conflict, the stricter behaviour wins and the conflict is written
up. Before the candidate is offered, all 12 configurations must pass on it, and every
rev 31 discriminating row must still fail on the pre-rev-31 code.

### R5. Unsupported isolation configurations fail closed

A configuration is supported only when it's in a **measured table**: OS, Blender
version, OS-enforcement mechanism and file-system kind. Anything outside the table
is refused before any copy or open, and reported as **not scanned** (exit 2):
- an unmeasured Blender version;
- OS enforcement unavailable, unless Keith decides otherwise under R1;
- a network or cloud-sync file system;
- a file system that can't hold the mirror (no space, a case or name collision);
- a temp root that sits inside the project, or a project inside the temp root.

### Measurements needed first (CI only, temporary branches in separate worktrees)

1. Landlock, `sandbox-exec` and a low-integrity token: whether Blender 4.2 to 5.2.3
   starts, pre-reads and renders under each, and whether a write outside the mirror
   is actually denied (a positive control).
2. Whether `libraries.load` on a copied top file lists indirect libraries, or whether
   each library needs its own pass.
3. The RNA path-property table per version (4.2.9, 4.5.9, 5.0.1, 5.2.3).
4. Windows junctions and absolute symlinks in the closure.
5. The equivalence corpus run (R3).

## Revision 3: experiment plan (reviewer: "ready for experimental testing", relayed 2026-12-16)

Status:
- Nothing is implemented, and no CI experiment has been run. CI experiments need
  Keith's authorization.
- The reviewer recommends **R1 fail-closed, with no unprotected fallback**. That is a
  recommendation; Keith's confirmation is still the decision. This plan assumes it.
- The final architecture is chosen only after the measurements below.

### Two tiers

| Tier | What it does | Protection needed |
|---|---|---|
| **Ordinary scan** | In-session checks on the file the user opened themselves (the panel and F12 checks): reads scene data; no open, no save, no snapshot, no frame change, no evaluation beyond what Blender already holds | Always available. It must stay independent of the protected tier. A project-write audit row proves it writes nothing, and a static row proves it calls none of `open_mainfile`, `frame_set`, `save*`, `libraries.write` or the snapshot helpers |
| **Protected evaluation** | Anything that opens, links or evaluates project data: both batch modes, CLI `--file`, the PHYS-04a child, the test render | Only on a configuration whose containment is measured **and** confirmed at runtime on that machine (below). Otherwise it refuses, the rows it would have filled are UNKNOWN, and ordinary-scan results stay as they are |

To measure: whether a **pre-read-only batch** (`libraries.load` on byte copies in
temp, no open, no evaluation) can give a subset of static checks without containment.
F5 found no writes from it, but under fail-closed it is treated as protected until
it's measured inside containment too.

### Per-OS mechanism: what to investigate

**Windows: AppContainer first, low integrity only as a measured comparison.**
- A per-process AppContainer SID gets no access to the user's files unless an ACL
  grants it. The child is started with `PROC_THREAD_ATTRIBUTE_SECURITY_CAPABILITIES`
  (`ctypes`; no bundled binary).
- Access is granted only to the mirror and the private temp folder. Both are folders
  Failsafe creates and owns, so no admin rights should be needed (to measure).
- Questions to measure:
  - Can Blender start under it, given the Python runtime, the DLL search and
    `--factory-startup` (which avoids `%APPDATA%` config)? Can Cycles render on the
    CPU?
  - Can it read the Blender install folder? `Program Files` normally grants
    ALL APPLICATION PACKAGES read access. A portable or zip install in the user's
    folders would need a read ACL added, which is a persistent change to the user's
    install. Under fail-closed, the builder recommends refusing there and saying why;
    that's for Keith to decide.
  - Does creating an AppContainer profile leave a per-user registry and
    `%LOCALAPPDATA%\Packages` entry? If so, delete it after the run, or reuse one
    named profile.
- CI caveat: GitHub's Windows runners run as an administrator. Each experiment also
  runs as a standard local user created on the runner, so an admin-only success isn't
  mistaken for support.

**macOS: `sandbox-exec` is the only no-install option; it's deprecated.**
- The alternatives, and why each is ruled out:
  - **App Sandbox** needs entitlements in the signature of the binary that runs.
    Re-signing Blender is not acceptable.
  - **Endpoint Security** needs an Apple-granted entitlement and a system extension:
    a heavy install, and not something an extension can ship.
  - **A separate unprivileged user** needs an admin to install.
  - **A virtual machine** (Virtualization.framework) costs too much and brings its
    own install.
- So the candidate is `sandbox-exec` with a deny-by-default `file-write*` profile.
  Its sustainability risk is handled by the runtime check below: if Apple removes or
  breaks it, the protected tier refuses. It never quietly falls back.
- To measure:
  - Does Blender start and render under the profile on 4.2 to 5.2.3?
  - Does nesting fail when Blender itself was launched sandboxed (App Store or Steam
    builds)?
  - Does the profile allow only what Blender needs: its bundle, the mirror and temp?

**Linux: Landlock ABI 3 or later, plus a seccomp filter for metadata.**
- Landlock is unprivileged: it needs `PR_SET_NO_NEW_PRIVS` and a kernel built with
  Landlock enabled in the active LSM list.
- Coverage by ABI version:

  | ABI | Kernel | Adds |
  |---|---|---|
  | v1 | 5.13 | write, remove, make |
  | v2 | 5.19 | REFER: rename or link across folders |
  | v3 | 6.2 | TRUNCATE |
  | v5 | — | device ioctl |

- Per the `landlock(7)` man page, Landlock **does not restrict** some metadata calls
  such as `chmod`. It doesn't meet the "metadata changes" requirement by itself.
- Proposed answer: add a seccomp-BPF filter (also unprivileged under no-new-privs)
  that returns `EPERM` for the `chmod`/`chown`/`utime*`/`*xattr` syscall families,
  whatever the path.
  - To measure: whether Blender needs any of these on its own temp files.
  - The BPF program is built in plain Python, which keeps it reviewable.
- Kernel below 6.2, Landlock disabled, or the seccomp setup fails: refuse.
- User-namespace sandboxes (bubblewrap) aren't the primary choice: Ubuntu 24.04
  restricts unprivileged user namespaces.

### Write-denial matrix (each OS, each mechanism, each Blender version)

The child, and a **grandchild process** it starts (to cover subprocesses), each try
every operation below against a canary folder outside the mirror:
- create a file;
- write, and append;
- `O_TRUNC` open, and `truncate()`;
- delete a file, and delete a folder;
- rename within a folder, and across folders;
- hard link, and symlink create;
- `mkdir`;
- `chmod`, `chown`, `utime`;
- set an extended attribute;
- on Windows also: alternate data streams, `SetFileInformationByHandle` rename and
  delete, and ACL change.

**Every one must be denied. As a positive control, every one must succeed inside the
mirror.** Any gap means that mechanism is unsupported on that OS or version.

### Runtime verification on the user's machine (not only CI)

Every protected run starts with a short probe in the **same** sandbox setup:
- the parent creates a canary folder in the user's temp folder, never in the project;
- the child and a grandchild try a reduced matrix (create, write, truncate, delete,
  rename, a metadata change) against the canary;
- they write once inside the mirror as the positive control.

If any denial fails, the positive control fails, or the sandbox setup itself fails,
the whole protected run refuses with "protection could not be confirmed on this
machine". The probe's cost is measured.

### Selection measurements (before choosing the final architecture)

- **Performance:**
  - sandbox and probe overhead per run;
  - copy time per GB of closure;
  - Blender start time inside the sandbox per file;
  - batch throughput against today's isolated batch.
- **Installation friction:**
  - no admin rights;
  - no downloads;
  - no persistent system changes (AppContainer profile leftovers, ACLs on user files);
  - behaviour for a portable or zip Blender install.
- **Marketplace compatibility** (extensions.blender.org):
  - extensions must be self-contained, with no downloaded components and reviewable
    code. The plan uses plain-Python `ctypes`, with no bundled binaries;
  - the moderation canned responses point developers to `subprocess` rather than
    threads;
  - nothing found addresses `ctypes`, `sandbox-exec` or seccomp directly. Getting a
    written answer from the moderators is outward communication, and needs Keith's
    approval;
  - the platform also allows self-hosting, outside its rules.

### Experiments (all need Keith's authorization; CI only; temporary branches in separate worktrees)

| # | Experiment | Platforms |
|---|---|---|
| E1 | Blender 4.2 to 5.2.3 starts, pre-reads, evaluates and renders 1 CPU frame inside each mechanism | 12 combinations |
| E2 | Full write-denial matrix, including the grandchild, plus the positive control | 12 combinations |
| E3 | Windows as a standard user, not only as admin; profile and ACL leftovers after the run | Windows |
| E4 | Linux kernel and Landlock ABI on the runners; seccomp metadata filter compatibility | Linux |
| E5 | The runtime probe: cost, and that it refuses when the mechanism is deliberately disabled | 12 combinations |
| E6 | Performance: copy, start-up and throughput | 12 combinations |
| E7 | Earlier open items: `libraries.load` indirect libraries, the RNA path-property table, junctions and absolute symlinks, the equivalence corpus | as listed above |
| E8 | The ordinary scan's write audit and static no-open/no-evaluate rows | 12 combinations |

**Not covered by CI:**
- customer kernels and OS configurations other than the runners';
- corporate endpoint-security products that may block `sandbox-exec` or AppContainer;
- marketplace moderation decisions.

The runtime probe (E5) exists because of the first two.

## Experiment round 1 results (2026-12-16; authorized by Keith; free GitHub runners)

**Runs:**
- `49745330589` (first run);
- `49749580237` (rerun after fixing a launch bug in the Windows low-integrity
  comparison).

Both ran on the temporary branch `exp-contain`, in a separate worktree. The scripts
are kept as evidence in `tests/investigations/contain_{driver,probe,ops}.py`.
Builder-reported; this is not independent verification.

**Method:**
- The driver (system Python) lays out canary folders in a stand-in project folder.
- It starts Blender (`-b --factory-startup -Y`) inside each mechanism. Inside, both
  Blender and a grandchild Python process try 17 operations on the canaries:
  - create, write, append, `O_TRUNC` open, `truncate`;
  - delete a file, delete a folder;
  - rename in the same folder, across folders, and out of the folder;
  - hard link, symlink, `mkdir`;
  - `chmod`, `chown`, `utime`, `xattr`;
  - Windows only: alternate data stream write and ACL change (replacing `chown`
    and `xattr`, which don't apply there).
- They also do the same operations inside the mirror (positive control).
- Blender then: frame-evaluates, saves a copy, pre-reads it with `libraries.load`,
  and renders one Cycles CPU frame.
- The canaries are compared before and after: listing, size, mtime, mode, SHA,
  xattrs and ADS.

**Results (identical in both runs):**

| OS (runner) | Mechanism | Outside the mirror (child + grandchild) | Inside the mirror | Blender works (4.2.9, 4.5.9, 5.0.1, 5.2.3) | Blender run time |
|---|---|---|---|---|---|
| all | none (control) | all 34 allowed; the canaries changed | all allowed | yes | 0.6–7 s |
| Linux (kernel 7.0, Landlock ABI 8) | Landlock only | **`chmod`, `chown`, `utime`, `xattr` allowed** (8 leaks, 6 canary changes); everything else denied | all allowed | yes | 0.5–0.7 s |
| Linux | **Landlock + seccomp** | **all denied, 0 canary changes** | metadata calls denied (by design); the rest allowed | **yes, 4/4** | 0.5–0.8 s |
| macOS 15 (Darwin 24.6) | **`sandbox-exec`** | **all denied, 0 canary changes** | all allowed | **yes, 4/4** | 1.1–2.5 s |
| Windows Server 2025 (runner is admin) | **AppContainer** | **all denied, 0 canary changes** | all allowed except symlink (no privilege in the container; Failsafe doesn't need it) | **yes, 4/4** | 1.1–2.0 s |
| Windows | low integrity | Blender didn't start: exit `0xC0000135` (DLL not found) | — | no | — |

**What this shows:**
- **R1 is feasible on all three OSes, on all four Blender versions,** with no admin
  rights on Linux and macOS:
  - Linux: Landlock + seccomp;
  - macOS: `sandbox-exec`;
  - Windows: AppContainer.

  Writes are denied for the sandboxed Blender **and for processes it starts**, and
  Blender still evaluates, saves a copy, pre-reads and renders.
- **Landlock alone is not enough:** it leaks the metadata calls, as the man page
  says. The seccomp filter closes the gap. This confirms the Revision 3 design.
- The control run shows the probe does see writes when no mechanism is active, so a
  runtime probe in this form would refuse an unprotected run (E5).
- Overhead is within noise: the sandboxed runs took about the same time as the
  control.
- Low integrity is not pursued. AppContainer is the Windows candidate, as the
  reviewer recommended.

**Not covered yet:**
- **E3:** Windows as a standard (non-admin) user, a Blender folder without the read
  ACL grant (CI granted it on the portable zip), and leftover AppContainer
  profile/ACL entries.
- Only kernel 7.0 on Linux; older Landlock ABIs and kernels without Landlock are
  untested. Under R5 they refuse.
- Heavier Blender work inside the sandbox: disk-cache bakes, fluid, linked libraries
  in the mirror, and Geometry Nodes bakes. Only basic evaluation, save, pre-read and
  render were tested.
- **E6:** copy and throughput timing on real projects.
- **E7:** indirect libraries, the RNA path table, junctions, the equivalence corpus.
- **E8:** ordinary-scan write-audit rows.
- Customer machines: corporate endpoint-security software, and App Store or Steam
  Blender builds on macOS.

## Round two results (2026-12-16; Keith-authorized; GitHub CI only; builder-reported)

**Runs:**

| Run | What it was |
|---|---|
| `49845683680` | first pass; found bugs in the test code |
| `49853603523` | fixes |
| **`49857346623`** | **final pass**, with test projects whose simulation frames really are on disk; the 3 macOS jobs that got no runner were re-run in the same run, and all 4 macOS versions passed |

**Branch, scripts and scope:**
- Branch: `exp-contain`, in a separate worktree.
- Scripts kept as evidence: `tests/investigations/contain2.py` (driver),
  `contain2_blender.py` (inside Blender) and `contain2_probe.py` (the runtime probe).
- Every row below is Linux, macOS and Windows on Blender 4.2.9, 4.5.9, 5.0.1 and
  5.2.3, unless it says otherwise.
- AUDIT-01 is **not** implemented or complete. These are experiments on prototypes
  of the design's pieces.

### E3: Windows standard user, no lasting permission changes
- The experiment ran as a new local account that is **not an administrator**
  (`whoami` confirms). It was started with `Start-Process -Credential`.
- **Blender installed under Program Files:**
  - AppContainer starts without any ACL grant (Program Files already allows app
    containers to read it);
  - the probe result was **protected**;
  - the mirrored project was opened and rendered;
  - the Blender folder's ACL was **unchanged** before and after.
- **Portable Blender in the user's own folders, no grant:** the container can't
  start Blender's Python, so the probe result was **refuse**. This is the fail-closed
  path. Failsafe does **not** add the grant, so the user's install is never changed.
  - Defect found: the refusal came only after the probe's 120 s timeout, because the
    blocked process hangs rather than exiting. The product needs a short probe
    timeout and a Job object, so the whole process tree is killed.
- **AppContainer profile:**
  - the registry mapping exists after a run;
  - `DeleteAppContainerProfile` removes it (HRESULT 0), and it was gone afterwards;
  - the same held for the admin runs, including the `Packages` folder.

### E5: runtime verification and deliberately broken containment

The probe uses Blender's **bundled Python** inside the sandbox, not a Blender start.
It runs the op matrix in the child and in a grandchild against a canary in temp, and
writes inside the copy as a positive control.

**Probe cost:** 0.1–0.9 s, with one Windows outlier of 3.8 s.

**Decisions were as expected on every runner:**

| Variant | Decision |
|---|---|
| Proper containment | **protected** |
| No containment | **refuse** (34 ops allowed outside) |
| A hole: the canary folder allowed by mistake | **refuse** |
| Linux: Landlock without seccomp | **refuse** (metadata leak) |
| Linux: Landlock unavailable (forced ABI 0) | **refuse** before launch |
| macOS: `sandbox-exec` missing | **refuse** |
| Windows: AppContainer setup failure | **refuse** |

### E4: Linux ABI levels and unsupported configurations

**Landlock ABI, forced down on the runner:**

| ABI | Result | Why |
|---|---|---|
| 1 | **refuse** | `truncate` leaks; cross-folder rename is denied even inside the copy |
| 2 | **refuse** | `truncate` leaks |
| 3 | **protected** | — |

So the requirement is **ABI ≥ 3 (kernel ≥ 6.2), plus seccomp**.

**Kernels tested:** the runners had 6.8 (Ubuntu 22.04) and 7.0 (Ubuntu 24.04), both
protected. Real kernels older than 6.2 are not on free runners, so they were only
**simulated** by forcing the ABI.

**File-system classification:**

| Location | Type found | Supported |
|---|---|---|
| Linux local disks | ext4, tmpfs | yes |
| Linux `/proc` | proc | no |
| macOS | apfs | yes |
| Windows local disks | fixed NTFS | yes |
| Windows **real SMB share** (`\\localhost\fsshare`) | network (UNC) | **no** |

### E6: realistic simulation and large projects

**Simulation project** (cloth, particles, rigid body, a smoke domain, unbaked disk
caches on disk):
- the full pipeline (closure, mirror, sandboxed open, 20 frames, Cycles render) left
  **the originals untouched**: 0 changes;
- the mirror took the writes: 55 changes;
- the same work **without** containment changed 56 entries in the project's cache
  folder;
- total time per file was 1.1–2.6 s.

**Large project** (≈1.38 GB: a ≈300 MB `.blend` plus 1 GB of cache data):

| | Linux | Windows | macOS |
|---|---|---|---|
| Copy speed | 710–1120 MB/s | 500–770 MB/s | 280–520 MB/s |
| Time to copy 1 GB | ≈1–3 s | ≈1–3 s | ≈1–3 s |
| Sandboxed open vs plain open (wall time) | 2.7–3.1 s vs 2.6–2.9 s | 14.2–17.3 s vs 14.7–17.6 s | 16–27 s vs 21–29 s |

Containment adds no measurable open-time overhead. Copying is the main cost.

### E7: recursive dependencies, links, equivalence, path table

**Library chain** `top → libs/lib1 → libs/deep/lib2` (lib2 has unbaked particle
caches):
- **The closure walk found all three files and lib2's cache folder.** Each copy was
  inspected in the sandbox, and each library's own direct libraries were read when
  its turn came.
- **Scanning the mirror left the originals untouched** (0 changes); 22 changes landed
  in the mirror.
- **The uncontained control** (the same scan on a plain copy) changed 10 of lib2's
  cache frames and **deleted** frames 11–20. This is F2/F6 reproduced: exactly the
  damage the design prevents.
- **`top_abs.blend`** (lib1 linked by an absolute path) is **refused** before any
  scan. The originals were untouched by the inspection too: it ran on a copy, in the
  sandbox, even though Blender resolved the absolute path to the original library.

**Links:**
- The copier dereferences absolute and relative symlinks and **Windows junctions**
  into real files: no link is left in the mirror.
- A **symlink cycle** is refused.
- A link **deliberately left in the mirror** that points outside: writing, creating
  and deleting through it were **denied** on all three OSes.

**Diagnostic equivalence** (Failsafe's own 42 checks, original against mirror):
- The texture, library and output fixture: 0 differences everywhere.
- The simulation project:
  - Linux: 0 differences.
  - macOS and Windows: **check 30** (render output location) is PASS on the original
    and FAIL on the mirror. The sandbox makes `/tmp` look read-only (macOS), or
    `C:\tmp`'s drive look missing (Windows).
  - Windows also: **check 36** (disk space) is PASS on the original and NOT
    APPLICABLE on the mirror.
- This is the location-dependent class R3 predicted. **Checks 30 and 36 must be
  evaluated by the parent against the original paths, or reported UNKNOWN. They must
  never be taken from the sandboxed child.**

**Path-property table** (writable STRING properties with a file or directory
subtype):

| Blender | Properties |
|---|---|
| 4.2 | 61 |
| 4.5 and 5.0 | 64 |
| 5.2 | 65 |

The list for 5.2.3 is in the run artifacts. It includes `NodesModifier.bake_directory`,
`NodesModifierBake.directory`, `OceanModifier.filepath`,
`DynamicPaintSurface.image_output_path`, `SequenceEditor.proxy_dir`,
`CompositorNodeOutputFile.directory` and `PointCache.filepath`. The list grows
between versions, which confirms that the table must be built per version, and that
any unclassified entry means refusal (R2).

### E8: the ordinary scan

- On a simulation file and on a two-scene rigid-body file, Failsafe's ordinary scan
  of an already-open file **changed nothing** after the open, and **started no
  subprocess**.
- The static inventory of the product code locates every place that opens, saves,
  steps frames, writes libraries or starts processes:
  - `cli.py`: `open_mainfile`, used by batch;
  - `batch.py`: subprocesses;
  - `scene_eval.py` (PHYS-04a): `save_as_mainfile`, `libraries.write`, `frame_set`,
    subprocesses;
  - `test_render.py`: the same kinds of call.

  These are exactly the protected-tier paths, and the ordinary-scan modules contain
  none of them.

### Crash and hang cleanup
- **Crash:** Blender exiting with code 134 inside the sandbox left the canary
  untouched.
- **Hang:** a hanging Blender was killed at its timeout, and no Blender process was
  left behind.
- **Cleanup** removed every work folder, including a stale one "from an earlier
  crash", on Linux and macOS.
- On **Windows, 5 folders survived cleanup.** The matrix's `chmod` sets the
  read-only attribute, and `rmtree` doesn't clear it. Product cleanup must clear
  read-only attributes. This is a test-harness gap, not a containment failure.

### Installation friction and marketplace
- **No admin rights on any OS.** No downloads, and no compiled binaries: everything
  is standard-library Python plus OS calls through `ctypes`. Nothing persists after
  cleanup.
- **The one friction case:** a portable or zip Blender on Windows refuses the
  protected tier. The ordinary scan stays available.
- **Marketplace:** still not asked, as Keith decided. The extension would contain no
  bundled binaries.

### Still not covered
- Real Linux kernels older than 6.2 (only simulated).
- Network shares mounted on Linux and macOS (NFS/SMB): only the Windows UNC case was
  measured.
- App Store or Steam Blender builds on macOS, and corporate endpoint-security
  software.
- Geometry Nodes bakes, Alembic/USD and external or absolute point-cache paths
  inside a scanned project. Absolute paths are refused by design, but only the
  absolute *library* case was exercised.
- The windowed (non-`-b`) Blender case.

## Reviewer verdict on round two (relayed 2026-12-16)

**Verdict:** round-two feasibility **PASS**. The reviewer recommends implementing
AUDIT-01, **subject to Keith's authorization**. This is not an owner decision.

**Mandatory implementation requirements** (the reviewer's list; builder notes in brackets):
1. **Checks #30 and #36 are evaluated against the original project's conditions.**
   [The parent evaluates them against the original paths, or reports UNKNOWN. They
   are never taken from the sandboxed child.]
2. **Fix the Windows refusal delay and the read-only temp-file cleanup.**
   [Use a short probe timeout and a Job object that kills the whole process tree.
   Cleanup clears the read-only attribute before deleting.]
3. **The initial in-session snapshot itself must not damage caches before
   containment begins.**
   [Audit every step that runs in the user's open session before handoff: the
   snapshot and save-copy path (rev 31 `SAVE_COPY_SAFE`), and any `frame_set` or
   depsgraph evaluation. Prove with a before/after test that original cache
   directories are byte-identical.]
4. **Test the remaining simulation types, absolute cache paths and unsupported
   file systems.**
   [Covers Geometry Nodes bakes, dynamic paint, ocean, Alembic/USD caches, absolute
   and external point-cache paths (expected to refuse), and network shares on
   Linux and macOS where CI allows.]
5. **Keep ordinary read-only scanning available wherever it is safe.**
6. **Consolidate AUTO-05, SEC-01 and every later safety correction** (rev 31 fixes included).
7. **Full cross-platform CI (12 configurations) and independent review before AUDIT-01 is closed.**

**Standing rules:**
- Unsupported configurations fail closed.
- GitHub CI only.
- No merge, publication or spending.

## Implementation (branch `rpf-audit01`; Keith-authorized 2026-12-16; builder-reported, pending independent review)

**Status: AUDIT-01 OUTSTANDING until independent review.** Nothing here is merged.

**Authorization (relayed, verbatim):** "Keith: Yes, I authorize building AUDIT-01
under all seven requirements. Continue through implementation, regression testing,
cross-platform CI and documentation without unnecessary approval checkpoints.
Preserve all earlier safety fixes and frozen review candidates. Fail closed whenever
protection cannot be guaranteed. Free GitHub CI only. No Blender testing on my Mac,
spending, merging or publication. Submit the completed candidate for independent
review."

### What a protected scan does (`failsafe/protect.py`, `failsafe/protected_scan.py`)
1. **Probe** (once per process): a contained child tries every kind of write
   outside its folder (and so does a grandchild), must be refused every one, must
   succeed inside, and must recognise itself as contained. Any other outcome
   refuses ("not scanned", exit 2). Containment: Linux Landlock ABI >= 3 plus
   seccomp; macOS `sandbox-exec`; Windows AppContainer plus a kill-on-close Job
   object. A process knows it is contained from a canary folder it may normally
   write to (POSIX; judged from the folder's own permission bits, because macOS's
   sandbox answers `access()` itself) or from its own AppContainer token (Windows).
2. **Inspect** a copy of each .blend (contained, `--factory-startup -Y`, scripts
   off) to list linked libraries, caches (point, fluid, Geometry Nodes bake,
   ocean), inputs (Mesh Cache, Alembic/USD CacheFile) and every file-path property.
   A file-path property Failsafe hasn't classified refuses (`PATH_PROPS`).
   Libraries are followed by relative path only.
3. **Refuse** absolute cache paths, files on different drives, unsupported or
   network filesystems (`SUPPORTED_FS`), overlaps with the work folder, and
   projects over the size/count limits.
4. **Mirror** the closure (.blends, caches, inputs) into a throwaway folder padded
   to the original root's depth, so `//..` paths stay inside it and map back.
5. **Scan the mirror** in a contained Blender (`-b -Y <mirror> --factory-startup`).
   Everything not mirrored (textures, output folders, the baseline sidecar) is read
   at the ORIGINAL through the uncontained parent (`location.py` oracle over
   stdout/stdin): the contained child never needs read access to user folders
   (required on Windows), and on every OS a missing answer gives UNKNOWN, never a
   guess. Writability and free space (#30, #35, #36) are answered by the parent
   for the original folder (requirement 1).
6. **Compare** the original project (size, mtime, SHA-256 of every file in the
   closure) with its state before the scan; then delete the throwaway folder
   (read-only entries made writable first; requirement 2).

### Paths that use it
- `--file <f.blend>` (CLI) and `--batch` (each file protected, own process,
  timeout). A file opened on Blender's own command line is refused with exit 2;
  `--in-process` was removed.
- PHYS-04a isolated evaluation and the test render run contained. The in-session
  snapshot is guarded (`SAVE_COPY_SAFE`) and checked before/after: if writing it
  changed any cache folder of the session (own or linked library), the result is
  "couldn't verify" (requirement 3).
- The ordinary in-session scan of a file the user already has open stays as it
  was: read-only, no subprocess (requirement 5).

### Known limitation (Windows + Blender 5.0, open for the reviewer)
The PHYS-04a evaluation snapshot is written into the throwaway folder, but objects
LINKED from other .blend files are loaded from those files at their original
location. In CI on Windows with Blender 5.0 the contained evaluation couldn't read
the linked library (`C:\Users\RUNNER~1\AppData\Local\Temp\...\libs\lib1.blend`),
so those objects were reported "couldn't verify", naming the library: fail-closed,
never a value. On Windows with 4.2 and 4.5 the same objects WERE evaluated, so the
cause is not established (not simply "AppContainer can't read user folders"; one
untested hypothesis is the 8.3 short path form). The regression accepts, on Windows
only, either values or a reason naming the unreadable library for every object.
Copying the library closure into the throwaway folder for the evaluation (as the
protected scan does) would remove the dependency; not built in this candidate.

### Tests (`tests/audit01_tests.py`, `tests/audit01_child.py`)
Four groups: unit (26), runtime (9), scan (26), snapshot (11). The scan group
builds projects with cloth, particles, rigid body, fluid, dynamic paint,
Geometry Nodes bake, ocean and Alembic caches, recursive libraries (relative and
absolute), absolute cache paths, and a read-only output folder, then checks:
the control (a plain open damages a copy), the protected scan leaves every file
byte-identical, the report shows original paths, the results equal an in-session
scan of an opened copy, and unsupported configurations refuse. The earlier batch
tripwire (a batch removes what an open removes) became a regression: the batch
leaves every project file byte-identical and really scans.

### CI
Results are recorded in the handoff for this candidate. Builder-reported CI is
not independent verification.

## Review round 1 (relayed 2026-12-17: preliminary independent review of `76daf2b` = NEEDS CHANGE)
`76daf2b` stays frozen; the fixes are on branch `rpf-audit01-r2`.
1. **Measured versions only.** `protect.SUPPORTED_BLENDER` and
   `scene_eval.SAVE_COPY_SAFE` now hold EXACT builds (4.2.9, 4.5.9, 5.0.1, 5.2.3;
   save-copy safe: 4.2.9, 4.5.9, 5.0.1). An unmeasured patch release (e.g. 5.2.999)
   or a version without its patch number refuses, and the save-copy guard doesn't
   trust it. Callers pass Blender's full version.
2. **Content, not metadata.** Every closure file and cache file is recorded with
   its SHA-256 (`protect.content_sig`: one descriptor, metadata checked before and
   after the read). The .blend copied into the mirror must hash to exactly what was
   inspected, or the scan refuses; the final verification re-reads and re-hashes
   every original (`Project.changed`). The in-session cache before/after check uses
   the same signatures. Cost: each original is read twice more (copy, final check).
3. **Outputs outside the containment.** The manifest is written by
   `protect.export_file`: the destination is checked before anything runs and again
   when written. Refused when it already exists (never overwritten), names a project
   file, or is (by folder identity, so links, junctions and other case spellings
   count) inside a cache folder or the throwaway folder. Written with exclusive
   create, never following a link.
4. **Legacy command form.** README, `--help`, the CLI docstring and the refusal
   message say plainly that a file named on Blender's own command line is refused
   only AFTER Blender opened it, which may already have changed its caches.

Discriminating checks against the frozen code (plain Python, run locally on the
builder's Mac — not Blender): `76daf2b` accepts 5.2.999, 4.2.10 and "5.2"; misses a
same-size rewrite with restored mtime in a .blend and in a cache file. The fixed
code refuses / catches each. The Blender-level regressions run in CI.

## Review round 2 (relayed 2026-12-18: preliminary independent review of `98aee9e` = NEEDS CHANGE)
Version enforcement and content-change detection passed the reviewer's reproductions.
Remaining blocker: `export_file` checked the destination by PATH and then created it
by path, so a parent-folder link re-pointed into a cache in between made the
manifest land there (`O_EXCL|O_NOFOLLOW` protect only the last component).
`98aee9e` stays frozen; the fix is on `rpf-audit01-r3`.

The export is now bound to the folder it is created in, not to its path:
- **POSIX (Linux, macOS):** the destination folder is opened once (`dfd`). It is
  judged by walking up from that open folder through `..` (`openat`), the file is
  created with `openat(dfd, name, O_CREAT|O_EXCL|O_NOFOLLOW)`, and after writing
  the chain is judged again through the same `dfd` (catches the folder itself being
  moved into a cache) and the name is checked to still be the written file. On any
  failure the file is removed through `dfd`.
- **Windows:** the destination folder is held open without delete sharing (it and
  the folders above it can't be renamed while held), its final path (links and
  junctions resolved) is judged and used to create the file (`CREATE_NEW`, reparse
  point not followed); the created file's own handle must show it in that folder,
  else it is deleted through the handle.
- After the export, the scan re-verifies the whole project once more
  (`Project.changed`, cache listings included).

Regressions (unit group, all three OSes; Windows uses junctions): link re-pointed
right after the path check (`98aee9e` wrote into the cache; now refused); link
re-pointed after the folder was opened (written into the verified folder, cache
empty); the verified folder moved into the cache (POSIX: detected and removed;
Windows: the move is blocked by the held folder).

## Review round 3 (relayed 2026-12-18: independent review of `8ed7c4e` = NEEDS CHANGE)
The symlink race was resolved in the reviewer's Linux reproduction. Six findings
remained: (1) the cleanup could delete someone else's file (rename the manifest
while it is written, put another file at its name: the `finally` unlinked that
file); (2) `os.write`'s return value was ignored, so a short write exported a
partial file and reported success; (3) `_prot_idents` silently dropped a protected
folder whose path no longer resolved, so renaming the cache and pointing the
output link at its new name let the export land inside it; (4) a hard link to the
output added inside a cache while it was written was not noticed; (5) Windows:
`open_osfhandle` sat outside the cleanup, the delete result was ignored, and the
final-path test compared strings, not identities; (6) regressions B and C could
pass without their mutation happening. `8ed7c4e` stays frozen; fixes are on
`rpf-audit01-r4`.

**Threat model (now written down in `protect.py` above `ExportGuard`).** The
destination's path may contain links or junctions, and other processes of the
same user may change folders and files while the export runs. Guarantees: the file
is created only in the folder that was opened and judged; protected folders are
recognised by the identity taken at inspection, and a missing identity refuses;
the output is published under its name only complete and only by an operation that
never replaces an entry; Failsafe never deletes by name anything it can't prove is
its own; a detected concurrent change refuses the export. Not claimed: detection
can't undo a change another process made (that process can write into the caches
itself); what is guaranteed is that Failsafe's own output never stays in a
protected folder WITH CONTENT, and that the user is told what is left.

What changed:
- **Protected identities kept (finding 3).** `ExportGuard` takes the protected
  folders' identities (and the protected files' folder + name) once, right after
  inspection and mirroring, and the scan passes it to `check_export` and
  `export_file`. Before each check it is revalidated: a protected folder that no
  longer has its identity at its path, or one that appeared, refuses. A folder that
  can't be checked when the guard is taken refuses.
- **Publication (findings 1 and 4).** POSIX: the output is written into an
  unpublished file in the opened folder (Linux: `O_TMPFILE`, no name at all; else a
  random hidden `.failsafe-export-*.part` created exclusively), checked (complete,
  folder chain, link count, staged name still this file), then published by
  `linkat` (Linux) or a no-replace rename (`renameat2(RENAME_NOREPLACE)`,
  `renameatx_np(RENAME_EXCL)`), which never replace an entry, so no cleanup of the
  final name is ever needed. After publishing: the name must be this file, with one
  link, and the folder chain is judged again. On ANY failure Failsafe deletes
  nothing: it empties its own file through its descriptor (whatever name or extra
  link it has by then) and the refusal names what is left. Windows: unchanged
  creation in the held folder (no sharing, so the file can't be renamed or replaced
  while written) plus the checks below.
- **Write-all (finding 2).** `_copy_into` continues after a short write, refuses a
  write that makes no progress, and requires the result's size to equal both the
  bytes read and the source's size; then `fsync`.
- **Windows cleanup (finding 5).** The handle conversion is inside the cleanup
  block; the delete's result is checked and a failed delete is reported with the
  path (the file is emptied first); the created file's folder is compared with the
  held folder by IDENTITY; an extra hard link refuses.
- **Scan outcome.** A refused export also reports whether the project changed.

Regressions (`tests/audit01_export.py`, 17 rows in the unit group, plain Python so
the same rows run against earlier candidates): every row records that its hook ran
and what the mutation did; path attacks have negative controls (the same mutation
against a naive path writer, or with nothing held, reaches the cache). Rows: link
re-pointed after the check / after binding; the folder, or an ancestor, moved into
the cache; the file renamed and replaced while written (the other file survives);
one-byte writes, zero-progress write, error after progress; the protected folder
renamed and the link pointed at it; a protected folder gone; a hard link into the
cache; the staged-file publish; the name taken while writing; Windows handle
conversion failure and delete failure; case-sensitive folders (Windows via
`fsutil setCaseSensitiveInfo` where the runner allows it); the folder moved after
publishing. Scan group: the hard-link attack end to end (refused, the cache's extra
name empty, originals identical, the project change reported). Local plain-Python
run on macOS (builder-reported): 17/17 on this branch, 6/17 on `8ed7c4e`, 4/17 on
`98aee9e`.

## Review round 4 (relayed 2026-12-18: independent review of `1614f12` = NEEDS CHANGE)
The six round-3 findings were judged substantially addressed (the reviewer re-ran the
plain-Python rows on Linux: 17/17, 6/17, 4/17, and reconstructed the source tree from
the bundle). Five findings remained: (1) the published output truncated before the
post-checks was still reported as exported (size checked only before publishing);
(2) after a link in the path was re-pointed, the file landed correctly in the
verified folder but `export_file` returned the request, which no longer led to it;
(3) the exact path of a protected folder that didn't exist could receive an emptied
file (`check_absent` judged only the parent); (4) Windows "blocked" branches accepted
any OS error; (5) the threat model over-claimed. `1614f12` stays frozen; fixes are on
`rpf-audit01-r5`.

- **Content re-verified (1).** `_copy_into` also returns the SHA-256 of what was
  written; the staged file (POSIX, O_RDWR) / created file (Windows, GENERIC_READ
  added) is re-read through Failsafe's own descriptor as the LAST check
  (`_verify_content`): exact size and hash, else refused (and emptied).
- **Usable location (2).** `export_file` returns a path verified by identity to lead
  to the output: the request, else the opened folder's path then (POSIX
  `realpath` at open; current path via `/proc/self/fd` / `F_GETPATH`), else refused.
  Windows returns the created file's final path if the request's folder no longer
  resolves to the held folder. `scan()` records `output_moved`; the CLI exits 3
  naming where the manifest actually is.
- **Exact absent path (3).** `check_absent` judges the destination itself.
- **Windows classification (4).** A Windows "blocked" result counts only as
  `PermissionError` with winerror 5/32 (or `FileExistsError` 80 for a taken name),
  the native code is recorded, and each blocked mutation has a control showing the
  same operation succeeds on something not held.
- **Threat model (5)** rewritten in `protect.py`: per-platform behaviour, the moment-
  of-check boundary, failed withdrawal reported, possible residue, Windows final name
  existing during writing.

Regressions: 4 new export rows (truncation, same-size rewrite — each with a negative
control that disables the re-check and is reported as a success —; returned
location; exact absent path) and one scan-level row (the moved output end to end:
scan result and CLI exit 3). Local macOS run (builder-reported): 21/21 on this
branch; 17/21 on `1614f12` (exactly the four new rows fail).

## Review round 5 (relayed 2026-12-19: independent review of `a0e8903` = NEEDS CHANGE)
The round-4 reproductions were confirmed fixed (the reviewer re-ran the plain rows on
Linux: 21/21, 17/21, 6/21). Five findings remained: (1) BLOCKER: a folder INSIDE a
protected cache, exposed through a bind mount outside it, received the complete
manifest (`..` from a bind mount's root leads out of the mount, so the walk never met
the cache's identity), although the threat model claimed bind-mount protection;
(2) a protected folder that didn't exist could still get an emptied file when the
destination's folder was redirected after the path check (the absent check judged
the path, not the folder actually opened); (3) `--json` with a moved manifest
prepended plain text, so the output didn't parse; (4) Windows chose the returned
location by comparing spellings (`normcase`), which merges distinct case-sensitive
folders; (5) the Windows hard-link "blocked" fallback had no matching unheld control.
`a0e8903` stays frozen; fixes are on `rpf-audit01-r6`.

- **Folders inside protected folders (1).** `ExportGuard.check_inside`: whenever the
  destination folder is judged (path check, after it is opened, after writing, after
  publishing), every folder inside each protected folder is listed by identity
  (links and junctions not followed; anything unlistable refuses) and the opened
  folder's identity must not be among them. On Linux, additionally, the opened
  folder's place INSIDE its filesystem (`/proc/self/fdinfo` mount id ->
  `/proc/self/mountinfo` root + mount point) is compared with each protected
  folder's (taken at inspection); this also covers a cache folder hidden under
  another mount but reachable through an earlier bind mount, which the listing
  can't see. If it can't be established, refused. Stated boundary: a filesystem
  that re-exports a folder under new identities (FUSE pass-through, a network share
  of a local folder) is not recognised; the scan's final project re-verification
  remains the backstop there.
- **Absent name, by the opened folder (2).** For each protected folder that doesn't
  exist the guard records its nearest existing parent (identity) and the first
  missing name. Creating that name in the folder actually opened is refused when
  the folder is that parent by its inspected identity or by what the parent's path
  is now; checked after opening and again immediately before the name is created
  (POSIX: before publishing; Windows: right before `CreateFileW`).
- **JSON (3).** A moved (or missing) manifest returns ONE JSON object with `error`,
  `manifest_requested`, `manifest_actual`, `overall_exit` (3), `scan_exit` and the
  scan's own `report`; text mode unchanged.
- **Windows location by identity (4).** Windows now uses the same
  `_usable_location` as POSIX: the request if it leads to the created file by
  identity, else the file's final path, else refused.
- **Hard-link control (5).** Before a Windows hard-link attempt counts as "blocked",
  the same `os.link` on an unheld file into the same cache must succeed
  (`win_link_control`), in the plain row and in the scan row.

Combinations (the reviewer asked for rules tested together, not only alone):
absent name + redirection after the check; case-sensitive sibling folders + moved
location; redirection after the check + bind mount; absent name + its parent reached
through a bind mount; cache folder hidden under another mount + earlier bind mount;
and, at scan level, a bind mount both as the direct destination and as the target of
a link re-pointed after Blender ran. Each row has a negative control (the same
mutation with the protecting check switched off reaches the protected place). The
Linux bind-mount rows run in a private mount namespace (`unshare -rm`, else
`sudo -n unshare -m` dropping back to the user after mounting); on Linux they FAIL if
no namespace can be made. Local macOS run (builder-reported): 27/27 here (bind rows
and the case-sensitive row n/a on macOS); `a0e8903` 26/27 (the absent + redirection
combination fails); `1614f12` 22/27. Linux and Windows discrimination: CI.

## Review round 7: independent closure review of `b951a1d` (NEEDS CHANGE) and the fix (branch `rpf-audit01-r8`)

`b951a1d` is frozen (branch `rpf-audit01-r7`). Builder-reported until independently reviewed.

| Finding | Change |
|---|---|
| 1. CRITICAL: the stale-folder sweep removed any folder in the temp folder whose name began `failsafe_protect_` once it was old, when its ownership record was missing or unreadable (falling back to the folder's age); it ran before the version check. The reviewer lost a real project folder this way during a batch scan refused for an unmeasured Blender. | `new_workdir` writes a versioned ownership record (`OWNER_MAGIC`, pid, time, and the folder's own identity). `sweep_stale` removes a folder only when `_owned_record` proves ownership: a real folder (not a link or junction), owned by this user (POSIX), holding a plain-file record (not a link, opened with `O_NOFOLLOW`) in the current format whose identity is the folder's own. A missing, unreadable, malformed, old-format, linked or copied record means the folder is never touched. The sweep now runs only after the project was accepted (version, containment, inspection). `rmtree_force` removes a link given to it (never its target) and never calls `chmod` on a link (it followed the link; reproduced on macOS by the builder). |
| 2. HIGH: a cache folder the project names but that doesn't exist yet was dropped in `_build` (only existing folders were kept), so the export guard never protected it and the manifest could take its name. | `_build` keeps every named cache folder in `Project.cache_dests` (point caches' default `blendcache_<file>`, external point caches, fluid, configured GN bake folders, `<file>_bake` when none is set, ocean), separately from `caches` (what is copied). `scan()` gives all of them to `ExportGuard`, which already refuses an absent protected folder's name (round 5). |
| 3. HIGH: the manifest destination was not held to the supported-file-system list. | `check_export` refuses an unsupported destination folder by path; `check_fs_bound` judges the OPENED folder itself right after opening and again right before anything is created (Linux: the descriptor's mount in mountinfo; macOS: `fstatfs` on the descriptor; Windows: the held folder's final path). |

Regressions (`tests/audit01_closure.py`, 20 plain-Python rows, also run in the suite's unit group; plus one real-Blender runtime row):
- Sweep: unrelated folders named like throwaway folders with no record, a malformed record, an old-format record, a record copied from a genuine folder, a record that is a link (POSIX), and a link named like a throwaway folder leading to a project: all untouched. Controls: a genuine folder of a dead Failsafe IS removed (read-only file too); a live one is kept. `rmtree_force` on a link leaves the target; macOS immutable link: target permissions unchanged.
- Integrated scan (real `build`, guard, export and final comparison; only the inspection result and the contained worker are stand-ins): a manifest at a missing point cache's default folder, a missing configured fluid folder, a missing configured bake folder's first missing part, and the point and fluid cases reached through a link to the project folder: refused, nothing created. Control: an ordinary manifest is written.
- File systems: unsupported destination refused by path; unsupported only after the folder was opened (hook at "bound") refused; integrated scan with a simulated network destination refused; nothing created in each. Control: a supported destination is written.
- Runtime (real Blender, real temp folder): a real `.blend` saved by Blender in a month-old folder named `failsafe_protect_user_project_<pid>` with no record survives the sweep and a scan refused for Blender 4.3.2, byte-identical.

Local macOS (builder-reported): fix 20/20; `b951a1d` 4/20 (only the four controls pass; corrected in round 8, the original text said 3/20). The 27 export rows still pass (27/27) and the round-6 harness 4/4. Linux and Windows: CI.

Stated limits: an abandoned folder from before this change (old-format record) is no longer swept automatically (left, never deleted); the default GN bake folder name `<file>_bake` follows the existing copy rule and was not separately measured; the macOS `fstatfs` struct is read at its 64-bit-inode layout (Apple silicon and Intel `$INODE64`), Intel not run in CI.

## Review round 8: outside closure reviews of `a238138` (NEEDS CHANGE) and the fix (branch `rpf-audit01-r9`)

`a238138` is frozen (branch `rpf-audit01-r8`). Two outside reviews: one NEEDS CHANGE with nine findings, one withholding closure with no new defect. Builder-reported until independently reviewed.

| Finding | Change |
|---|---|
| 1. CRITICAL: cleanup deleted files outside the folder Failsafe made (a project bind-mounted inside a genuine abandoned throwaway folder; a project put at the name of a throwaway folder renamed away before removal). | `rmtree_force(path, ident)` removes a folder only while it is still the folder Failsafe made: its (dev, ino) from creation (`new_workdir` remembers it) or from the proved ownership record. POSIX: everything is removed through held directory descriptors (`openat` with `O_NOFOLLOW`, `unlinkat`, `fchmod`; on Linux an `O_PATH` descriptor for a folder that can't be opened), never following a link, never entering another device or, on Linux, another mount id (a same-device bind mount), never changing a permission through a link; the folder itself is removed by name only once empty (`rmdir` can't remove a replacement that holds anything). Windows: the folder is held open (no delete sharing) so it can't be renamed away, its identity is checked, links and junctions (mounted volumes too) are removed and never entered, entries on another volume are left. Whatever can't be proved is left and named (`CLEANUP_LEFT`); a scan reports it (`cleanup_left`; CLI warning; batch field). |
| 2. CRITICAL: the ordinary in-session scan evaluated dependency graphs that deleted unbaked disk-cache frames before any snapshot decision (an edit still pending; a simulation in a scene that isn't open). | `scene_eval.eval_block(scene, active)` decides from saved settings only, before anything is evaluated: inside a protected scan always safe; the open scene's own graph in the interactive app is safe (Blender brings it up to date after every event, before Failsafe runs); otherwise (a background session; a scene that isn't open; another view layer = a new graph) safe only when no cache in the file has unbaked disk frames. `ScanContext` no longer evaluates on construction; a blocked graph raises `EvalBlocked`, and that check is UNKNOWN naming the caches ("bake them, or use the batch scan, which checks a protected copy"). `trusted_driver_values` no longer refreshes the open scene when that is blocked (no driver value is reused then). The legacy `cli.run_batch` helper refuses outside a protected copy (review scope note). |
| 3. HIGH: cache destinations missed. | External point caches are protected whether or not Disk Cache is on (and held to the relative-path rule, so an absolute one is refused); a named Ocean folder is held to the rule whether or not caching is on; a GN bake with no folder protects Blender's default `blendcache_<file>` (and `<file>_bake`); a linked object's disk cache protects the linking file's `blendcache_<top>` (library path off) and the name the library is linked by (library path on). |
| 4. HIGH: the first missing part of a cache path reached through a link was not protected; a link made above it during the export was not noticed. | `ExportGuard` protects the first missing part of the RESOLVED path too (by the identity of the folder it would be made in), and re-judges every absent folder's whole resolved chain in `revalidate` and before each name is given; any change refuses. |
| 5. HIGH: checks #30/#36 false PASS (a `.blend` opened through a link was mirrored under its real name; a saved output path climbing past the top of the drive escaped the mirror into the throwaway folder). | The project is mirrored under the names it was opened and linked by (links kept), so `//` paths, default cache names and outputs resolve where Blender resolves them; identity checks still use the real files, and one file reached by two names is refused. The mirror is padded `MIRROR_PAD` (8) levels beyond the root's depth, so a path climbing past the drive's top maps to the top (as Blender stops there); a path that escapes the padding is UNKNOWN, never answered about the throwaway folder (`location._escaped`). |
| 6. HIGH: source files on unsupported file systems accepted (file bind mount, folder mounted inside a cache, cache file linked to unsupported storage, missing cache under unsupported storage, non-Latin mount names). | Every file copied is judged by its OPEN descriptor (Linux: mount id → mountinfo; macOS: `fstatfs`; Windows: the volume of its path via `GetVolumePathNameW`, so a volume mounted in a folder is judged as itself); every folder copied likewise; a missing named cache folder's nearest existing folder is checked; Linux mountinfo is read as bytes and unescaped exactly. |
| 7. HIGH: the final comparison missed a cache folder created, removed or replaced. | Every named cache folder's state (absent, or its identity and link target) is recorded when first seen and compared on every return, with each copied cache's sub-folders. |
| 8. MEDIUM: a failure writing the ownership record escaped and left a folder. | `new_workdir` owns the folder from creation: if the record can't be written the folder is removed again and the result is a refusal (`R_WORKDIR`). |
| 9. MEDIUM: the Windows fast-refusal test used a missing program, not the original existing-but-inaccessible portable install. | New runtime row: this Blender's own Python and DLLs copied into the user's profile under a unique name, launched contained: refused (or failed to start) within 30 s, and no process of it left (tasklist). |

Regressions: `tests/audit01_round8.py` (33 plain-Python rows, in the suite's unit group; Linux bind-mount and ramfs rows run in a private mount namespace), five real-Blender in-session rows (snapshot group: the two outside-review cases measured from before the first evaluation, plus a baked control that must still evaluate and report the overlap), and the Windows portable row (runtime group). Local (builder-reported): macOS 33/33 vs `a238138` 12/33 (the 12 are controls and Linux-only n/a rows); Linux container 33/33 vs 5/33 (controls only). Blender rows and Windows: CI.

Found while running CI (builder-reported): with an edit still pending in a background session, writing the session copy for the isolated evaluation of other scenes made Blender 4.2.9, 4.5.9 and 5.0.1 rewrite the current frame's unbaked disk-cache file in the project (measured: the same steps without Failsafe left it untouched). `scene_eval.evaluate` now writes no session copy outside the interactive app while any unbaked disk cache exists (the same `eval_block` rule); those objects are UNKNOWN with the reason. The PHYS-04a snapshot row checks that refusal (nothing changed) before exercising the contained evaluation with that one gate lifted (the file was just opened, nothing pending); the cache-project equivalence row likewise compares against a throwaway copy with the gate lifted, and a new row checks the unlifted scan reports UNKNOWN with the reason. Opening a file in a background session itself drops unbaked frames past the saved current frame (Blender, not Failsafe), so the in-session fixtures are saved at their last frame. CI: all 12 configurations (Linux, macOS, Windows × 4.2.9, 4.5.9, 5.0.1, 5.2.3) pass 1742/1742 (builder-reported).

Stated limits: the test render (a user button) makes the same kind of session copy and does not yet apply the background-session rule (in the interactive app there is no pending edit; a script that edits and then calls it on 4.2.9/4.5.9/5.0.1 could have the current frame's unbaked cache file rewritten); in a background session the open scene's graph is not evaluated when any unbaked disk cache exists in the file, so its geometry-dependent checks are UNKNOWN there (the batch scan checks a protected copy instead); the interactive app relies on Blender having refreshed the open scene before an operator runs; the Windows mount check judges the volume by path (no bind mounts exist on Windows).


## Review round 9: outside closure reviews of `ab28d5b` (one NEEDS CHANGE, one PASS) and the fix (branch `rpf-audit01-r10`)

`ab28d5b` is frozen (branch `rpf-audit01-r9`). One outside review returned NEEDS CHANGE (2 critical, 6 high, 1 medium); the other returned PASS with one LOW finding and five notes. Builder-reported until independently reviewed.

| Finding | Change |
|---|---|
| 1. CRITICAL: cleanup still deleted an unrelated folder. The sweep proved a genuine abandoned folder's record, then took the identity of whatever was at the name with a second `lstat`; a replacement made in between was removed. The inspection folder's cleanup took the identity of whatever was at its name. | `_owned_ident` returns the identity named in the proved record (which `p` had when proved), never a second look. Removal holds the folder, checks that identity, and re-reads the same record through the held folder (`openat` + `O_NOFOLLOW`; Windows: through the held folder), so a folder that merely got the old inode number back isn't it. `rmtree_force` has no fallback any more: a folder whose identity Failsafe didn't record at creation is never removed (noted). `new_workdir` reads the new folder's identity through a held descriptor and accepts it only while it is a real, empty folder owned by this user; `make_owned_dir` does the same for sub-folders (the inspection folder). |
| 2. CRITICAL: the automatic "Check before render" handler asked for an evaluated graph without the round-8 gate (reviewer: 10 → 2 frames on 4.3.2 with a pending emitter edit). | `handlers._HandlerCtx` asks for the graph only on first use and only through `scene_eval.eval_block` (the open scene in the interactive app is safe; a background render with unbaked disk caches, or another scene, is not); otherwise `EvalBlocked` makes those checks Couldn't verify. A graph the render itself hands over is used as given. `run_render_check` no longer asks for a graph up front. |
| 3. HIGH: cleanup changed a bind-mounted folder's permissions (0111 → 0700) before noticing the mount. | `_check_place` establishes, through an `O_PATH` descriptor (no permission needed), that a folder is still the expected identity, owned by this user and reached through the same mount as its parent, BEFORE any open or permission change; `_chmod_dir_nofollow` re-checks owner and mount on its own descriptor. The throwaway folder itself must be reached through the same mount as the temp folder. |
| 4. HIGH: the test render lacked the background pending-edit rule (the disclosed round-8 limit). | `start_test_render` applies the same `eval_block(scene, active=True)` refusal as the isolated evaluation before any session copy. |
| 5. HIGH: an inactive point-cache slot (external, missing folder) was not inventoried; a manifest was exported at its name. | The inspection lists EVERY slot of each point cache's list (`point_caches`), not only the active one. |
| 6. HIGH: #30/#36 false PASS for `//../d/renders/` (the mirror's padding folders are named `d`) and for a path climbing past the whole throwaway folder. | `location.frame_path` and `location.abspath` resolve a saved `//` path from the ORIGINAL .blend's folder (`_original_of_raw`), never by mapping the mirror's normalised answer back; only the file name (frame number, extension) is taken from Blender, and when Blender's folder isn't exactly the one the saved path names the check is UNKNOWN. The result is read in the mirror only when it is something mirrored. |
| 7. HIGH: a cache name holding a dangling link to a ramfs folder was accepted. | A named cache folder that doesn't EXIST (a dangling link included) is checked at the nearest existing folder of where it leads. |
| 8. HIGH: the final comparison missed an empty cache folder deleted and made again (inode reused) and a sub-folder replaced by another of the same name. | A folder's recorded state includes its change and modification times (and creation time where the OS has one) besides device and inode; `sub_dirs` records every folder's identity, the cache folder itself included, not only names. Nothing in a protected scan writes to an original folder, so any of these changing is a change. |
| 9. MEDIUM: a failed baked-cache copy in the test render left the session copy, record and read-only copies; an interrupted build left its folder; refused/failed results dropped cleanup warnings. | The test render owns the throwaway folder from creation to the running job: every failure (and any interruption) removes it and the result names anything left (`cleanup_left`), as the finished job does. `build` cleans up on any interruption (`BaseException`) and re-raises. `scan` reports leftovers with every outcome (refused at build, error, scanned) and turns an unexpected error into an error outcome after cleanup; the batch result carries `cleanup_left` for refused and failed files too, and the text report prints it. |
| Review 2 LOW: interruption between creating the folder and writing its record left an unrecorded folder. | `new_workdir` removes the folder on any interruption before the record is complete. |
| Review 2 note 3 (Windows): sub-folders were re-opened by path during cleanup. | Each sub-folder is held open (no delete sharing) and its identity re-checked while it is emptied. |

Regressions: `tests/audit01_round9.py` (19 plain-Python rows, in the suite's unit group; the bind-mount permission row drops the power to ignore folder permissions, as an ordinary user, before cleanup; mount rows run in a private mount namespace), and six real-Blender rows in the snapshot group (the pre-render check and the test render with a pending edit, measured from before the first evaluation; a test render whose baked-cache copy fails; an inactive cache slot inventoried, a manifest refused at its name, and a control written elsewhere). Local (builder-reported): macOS 19/19 vs `ab28d5b` 8/19 (the 8 are controls and Linux-only n/a rows); Linux container 19/19 vs 6/19. Round-8, closure and export rows unchanged: 33/33, 20/20, 27/27 on both.

Reviewer evidence (`AUDIT01_ab28d5b_Independent_Review.zip`, received 2026-12-21) also led to: the pre-render row calling the real render handler (no graph handed over, preference on); cache fingerprints in the in-session rows including modification times; the test-render row requiring that no session copy is even attempted on refusal; the Windows portable row counting the process listing only when `tasklist` itself succeeded.

Found while running CI (builder-reported): the stricter cleanup rule (no fallback identity) broke three test setups that asked cleanup to remove folders made by hand; they now make them with `make_owned_dir`. The new background rule makes the test render refuse in a background session with unbaked disk caches, so the two existing test-render rows (AUDIT-01 snapshot; RPF-17 "guarded") now check that refusal first and then exercise the contained render with that one rule lifted (the session was just opened and refreshed), as round 8 did for PHYS-04a. The inactive-slot control row had not asked the worker for a manifest. The 0111 bind-mount row runs as root through `sudo` on the CI runners, where the runner's 0700 test folders became impassable once the power to ignore permissions was dropped; the row now keeps them passable (reproduced locally in a container with the same ownership: `ab28d5b` 0111 → 0700, fix 0111 kept). CI runs: `fefd27f` cancelled; `c8705fe` failed on those test issues only (every new protection row passed on all 12); `4210c91` all 12 configurations 1768/1768, acceptance 147/147 ×3, real batch proof ×3. On the Linux runners (ext4) the folder made-again row did get the same inode number back ("inode reused": true) and was refused.

Stated limits: on the builder's machines (APFS, tmpfs) and on Windows the folder made-again row could not get the same inode number back in 50 tries, so there it shows the change-time check only together with a new inode; the Linux CI runners exercise the reuse case. A folder of this Failsafe that is interrupted or killed after it exists but before its record is written is removed on interruption; a hard kill (power loss) in that window still leaves it (no record, so never swept). The Windows hold of each sub-folder narrows, but does not remove, the time between looking at an entry and holding it.

## Review round 10: two outside reviews of `ad02b93` (both NEEDS CHANGE) and the fix (branch `rpf-audit01-r12`)

`ad02b93` is frozen (branch `rpf-audit01-r11`). Review A: 2 critical, 6 high, 2 medium, 1 low (F1–F11). Review B: 1 critical, 1 medium, 1 low (B1–B3). Builder-reported until independently reviewed.

| Finding | Change |
|---|---|
| F1 CRITICAL: after a sub-folder's own cleanup refused (replaced), the throwaway folder's cleanup deleted the folder put at its name; inode reuse; final name replaced. | Every recorded sub-folder is listed with its identity in the throwaway folder's `.failsafe_dirs` (written through the held folder). Cleanup (this process or a later sweep) leaves, and names, any entry at a recorded name that isn't that folder, and checks the folder's own name immediately before its final removal. |
| F2 CRITICAL: standalone `--manifest` followed a link at `<manifest>.tmp` and truncated a .blend. | Outside a protected scan the manifest is written whole in a throwaway folder of Failsafe's own and published only through the guarded export (never over anything, never at a project file or inside a named cache). |
| F3 HIGH: substituting the throwaway folder redirected writes; the session copy could be saved into a baked cache. | POSIX: throwaway folders are made and held through descriptors from creation (interrupts held back while made); copies, payloads and folders inside are written through the held folders without following links. Before and after every name-based use (the contained Blender, Blender's own save of the session copy) the folder must still be the one made (`verify_held`); the session copy must also not land in or over any session cache folder. Windows: every folder on the way is checked (no link or junction, same identity). A folder found moved is left untouched and reported. |
| F4 HIGH: #30/#36 wrong for a file in the output folder's way, a dangling output link and a folder without search permission. | Both checks ask once, outside the protected scan, about the ORIGINAL folder (`location.place_of`): links followed to where they lead (dangling included), a file on the way is "in the way", writable means write AND search, free space is that folder's volume; anything uncertain is Couldn't verify. |
| F5 HIGH: a manifest could be left in a cache sub-folder reached through a link. | The export guard's folder listing follows links and junctions inside protected folders: the folders they lead to are protected too. |
| F6 HIGH: a disk cache named after an intermediate library, and declared inputs that don't exist (yet), were unprotected. | A linked file's disk cache is protected under the name of every .blend in the closure; a declared input that isn't a present file is reserved (nothing Failsafe writes may take its name). |
| F7 HIGH: `///cache` meant different folders to the protection and to Blender. | A `//` path with extra slashes is refused (never guessed), with the spelling to use. |
| F8 HIGH: a ramfs stacked over a tmpfs was judged a tmpfs. | Linux and macOS judge the drive from the opened folder (mountinfo by mount id; `fstatfs`), never by matching the path against the mount table. |
| F9 MEDIUM: Esc after the child finished but before the poll returned nothing; the copy stayed. | `cancel()` finalizes exactly once: a child that already exited gives its own result, and cleanup runs. |
| F10 MEDIUM: a folder that couldn't be looked at counted as removed; evaluation and pre-render leftovers were silent. | Only confirmed absence counts as gone. Leftovers from Scan Scene, Verify, the automatic pre-render check (banner and console) and the command line are shown. |
| F11 LOW: an interruption before registration left an unrecorded folder. | Interrupts are held back while the folder is made and registered; one that arrived meanwhile is acted on before the folder is handed back, and removes the complete folder. |
| B1 CRITICAL: on 4.5.9/5.0.1 a session copy saved with the play head on the cache's first frame deleted the unbaked fluid frames. | No version is trusted with an unbaked fluid domain: the session copy (scan evaluation, test render) is refused for it everywhere. |
| B2 MEDIUM: quitting Blender, opening a file or switching the add-on off left the test-render child running and its copy behind. | Running test renders are stopped and cleaned up on file load (`load_pre`), add-on unregister, Blender exit (`atexit`) and when Blender ends the operator (`cancel`). |
| B3 LOW: the evaluation folder's cleanup result was ignored; the test render's leftover mark was taken after the containment probe. | Both reported. |
| Note: CI logs should name the commit. | Each suite log begins with "Commit under test: <sha>". |

Regressions: `tests/audit01_round10.py` (23 plain-Python rows in the unit group) and six real-Blender rows in the snapshot group (fluid first frame: guard on every version, test render and scan refused, nothing changed; the session copy's folder swapped for a link right before the save; an evaluation leftover reported; Esc after the child finished; file load, quit, add-on removal and operator end). Local (builder-reported): macOS and Linux container 23/23; round-9 19/19, round-8 33/33, closure 20/20, export 27/27.

Found while running CI (builder-reported): Windows wrote the ownership record in text mode (CR LF), so cleanup refused every folder as "record changed"; the record is now written byte-exact. On macOS the held throwaway folder was registered under `/var/...` while other paths use `/private/var/...`; it is registered by its real name. Folders made inside a throwaway folder on Windows are made plainly (as before) with their identity remembered; making them through the sub-folder record broke the contained child's access. Runs: `7334507` and `f925dd2` failed on those; `47ee110` passed all 12 configurations 1800/1800. The next run (on the research-note commit `0184176`) failed one Linux row once: an interrupt held back while a throwaway folder was made was acted on by Python only after the folder had been returned, so the folder stayed. Held-back interrupts are now taken off the queue and acted on inside the guarded block (`_Masked.__exit__`: `sigpending`, `sigwait`, then the Python handler), before control leaves it. The CI runs on the final candidate are listed in its review handoff.

Stated limits: Blender saves the session copy by name; a same-user process that swaps the throwaway folder in the instant between the identity check and the save is caught right after (refused, reported, nothing at the name touched), not prevented. Windows has no folder descriptors, so its checks are by name on each folder.

## Option B implementation · 2026-12-24

The twelve earlier candidates and all unresolved findings remain in scope. The starting
commit is `aa7f514aebfff333ab334116df93396bc7f3a35c`, tree
`db6f207c06bd8347a34235a57026ee3d2f718c04`. Codex (OpenAI) handled design, setup,
tests, implementation, integration and records since that point. The test-first
commit is `6aba6ef`. Authority is recorded externally as FS-FLEX-01-C04-20261222
and AUDIT01-OPTION-B-20261224. No product verdict has been counted.

Protect user projects, cache data, linked assets and unrelated files including
timestamps against unintended changes and concurrent interference by processes
running under the same account. Refuse an unproved operation before it starts.
Keep useful read-only checks independent of optional operations.

* Only the live creation journal and open handles authorize cleanup. Never adopt a
  folder's contents. Abort on unexpected names, changed markers, extra links or
  lost identity. Retire inspected names. Stale records can trigger warnings only.
  Ordinary Ctrl+C defers through registration without blocking on a signal.
* Contained inspections and scans receive read access. Results and manifests
  return on process pipes. Compute protected locations after the complete library
  traversal, including intermediate holders, missing parents and absolute inputs.
  Standalone export uses the same declarations. Judge access and capacity on
  the original resolved parent. Uncertain answers stay unknown.
* No Blender save from the live session. The isolated evaluation consumes a
  bounded numeric description of supported transforms. Unsupported animation
  remains unverified. The opt-in render uses a saved copy, with file exports
  disabled and only a dedicated PNG output. Existing save and script hazards
  still have disposable real-Blender controls in the matrix.
* The external ledger tracks attempts, full hashes, evidence and independent
  review. Builder verification pending. In particular POSIX removal uses an
  exclusive retirement name and a pinned identity check before unlink. A
  remaining last-operation race must not be mistaken for atomic deletion by
  handle. No certification claim.

### Option B verification history

All entries use the standard public GitHub runners and new disposable branches.
The Windows commit for each run adds only the matching temporary push trigger.
CI evidence is builder evidence. No outside review or release is authorized here.

* B01, commit `d9e17bafaf05cf34b16b77c453d3ea73c61da5d2`,
  tree `dd8ab3453234d9837b4da03d4c8e1c32a567b9a0`,
  POSIX run `51633340999`. Linux 4.5.9 reached 1,812 rows, failing 23.
  The free-space mock no longer reached the descriptor query. Background
  Blender reported a freshly loaded file dirty, blocking the render controls.
  Keep the descriptor and use disk_usage on it. Name the saved-file command
  explicitly, exclude unsaved edits, retain the pending cache guards.
* B01 Windows `1733422822102523df77ba37a732899328e5362d`,
  tree `37cce8f678da317cb013c5772a3d5d4316f055c9`, run `51633344892`.
  All four failed. 4.2.9 passed the containment probe. Other versions denied
  the staged read, cascading into missing groups. Record grants per pinned
  entry without inheritance. Preserve the blocked Windows move and explicitly
  simulate loss of pins before repeating it. Normalize the temporary base
  for warning paths and distinguish a missing drive from uncertain access.
* B01 continuation. Linux 4.2.9 and 5.0.1 each reproduced the 23 failures,
  Linux 5.2.3 failed only the free-space mock. macOS 4.2.9 had 65 failures
  and a short inventory. Successful directory removal was reported as failure,
  which blocked the protection check. Verify both names through the original
  directory and check the held directory's current path on macOS. Other macOS
  jobs still queued at the time of the next build.
* B02 Windows only. Product `844b6e2c070deee4a5f20e7ac116a0c3c1acf03c`,
  tree `2aba0fe4b06fae28135fc93a872d174587c1e04d`. Trigger
  `6fc3f99f81493e12837142184840181e8a50125f`,
  tree `e9e5b602c8af8a9780ba32316f15162788da5028`, run `51634663420`.
  Each version passed 1,812/1,813. Only the interrupt fixture missed the new
  marker writer. Exercise both sides of that write on every platform.
  Both product and trigger trees for B01 and B02 matched GitHub.
* B03 includes content verification of staged inputs, a held-folder check
  during both live scan paths with real baked frames, an explicit relative
  asset and real frame comparison. A plain render exercises File Output.
  The protected render disables those side exports and reports that limitation.
  Existing checks of timeouts, blocked scripts, read-only cleanup, unsupported
  storage, original destination and cache integrity remain required.

* B01 final. macOS 4.5.9, 5.0.1 and 5.2.3 never obtained a runner.
  GitHub's job annotations report limited hosted arm64 capacity for all three.
  No test result or time-out is attributed to these jobs.
* B03 product `dc72127cbfa29b68d5c1362b902a5ea22da0b925`, tree
  `0dc343dd3666bdd0efdf6dab70ecaec59425961e`, POSIX run `51635776689`.
  Windows `acbfdd399b1def012055d89948800f62481f1059`, tree
  `fa193d62e1b1109fec1b93f77edef6a49bf312f6`, run `51635781056`.
  All four Windows configurations passed 1,814/1,814. The inaccessible
  portable executable was refused in 0.08–0.09 s with no process left.
  Windows 5.2.3 also passed 147/147 and the real subprocess batch proof.
  Both remote trees matched. No results from B03 transfer to a newer commit.
  All four Linux versions passed 1,814/1,814, with 147/147 and the
  subprocess batch proof on 5.2.3. Three macOS jobs never obtained runners
  (4.2.9, 4.5.9 and 5.2.3). Each GitHub annotation cites hosted capacity.
  These are missing evidence, not product passes.
  macOS 5.0.1 passed 1,812/1,814. Both failures involved the same
  intentionally retained immutable-link fixture in the global temp location.
  The first-frame test had no file changes and both expected refusals, but
  also detected that fixture. Check retention and reporting in the fixture's
  own scope and preserve both global no-leftover checks unchanged.
* B04 also checks scratch storage before the probe and numeric evaluation,
  guards inactive cache slots, binds fresh subdirectories before publishing
  their predictable names, and returns frame-specific reserved names with
  the worker result. Missing declarations refuse export. The suite has 1,816
  rows. This is a builder candidate awaiting exact-tree CI evidence.

### Limits requiring verification

No verdict is claimed for safety under arbitrary concurrent replacement.
POSIX has no identity-conditional unlink here. Exclusive retirement, held
directories, content checks and postchecks reduce risk. In particular a
replacement of the random retirement entry after its last check and before
unlink is still an open concern. Windows uses handle disposition. Failed
volume discovery is exercised with a simulated API failure. A physical
exFAT volume mounted beneath NTFS has not been exercised. Holding one pin
per entry can hit operating system limits on large projects. Refuse on
lost proof and report leftovers. These limitations and the full inherited
requirements remain in scope for the next decision.

### 2026-12-25 · Option B disposal work · OPEN

Codex (OpenAI) is the builder for all changes since the frozen transition
baseline. B04 `a3877c85025adb15658b4e0e8fb1e84a453c5673` passed its earlier
matrix (51638531215 after a hosted runner cancellation, 51638533986).
The additional checks below were absent then. The cleanup branch starts
at that commit. No previous candidate, certification threshold or original
functional control has been replaced.

* C01 `759f1d4979259094139669f633bc65191fc9c16b` adds regression fixtures
  only. Linux job 159950481715 in run 51740637822 reported 1818/1822.
  Unrelated test data disappeared in each of the file, subdirectory and
  root cases. The protection probe changed temporary storage. The ordinary
  read-only cleanup control passed. Windows trigger `993da46`, run
  51740641294, passed on all four versions. Its hosted fixture uses a real
  read-only exFAT filesystem on a disposable virtual disk beneath NTFS.
  It does not exercise physical removable media.
* C02 adds `6566085` tests then `33d1779` storage checks. Windows trigger
  `3249cfa`, run 51741627467. Verify the filesystem and serial reported for
  each open source, scratch base or destination against the named volume.
  Unknown or conflicting information refuses. A serial is a consistency
  check, not proof of file identity. Retain handle identity checks.
* C03 adds refusal and ordinary scan tests (`b06d990`, `342d521`) before
  `8199c43`. Only the Windows backend offers disposal through the verified
  handle. On POSIX an open parent and a file descriptor do not bind a
  later removal by name to the verified entry. Stop before creating a
  workspace, including probe files. Never remove by name or change the
  stored timestamps to conceal activity. No automatic cleanup of old
  directories. Ordinary checks on the open scene still run.

This is an interim safety hold. Protected file and batch scans, evaluation
requiring a separate process and test renders cannot use this POSIX backend.
These are missing functions. A refusal cannot pass their positive tests.
The suite still requires 1826 results, including uncontended cleanup and
a working probe. It also requires the 147 acceptance cases and real batch
proof on each 5.2.3 platform. A future workspace must protect names from
other processes under the same user throughout its lifetime, allow relative
libraries and caches to resolve, and support safe disposal on interruption.
No helper, new account or permissions have been provisioned. Exact run
outcomes and tree identities belong in the external review ledger.

### 2026-12-25 · CI diagnostics after C03

The two C01 Mac jobs that ran (4.5.9 and 5.0.1) reproduced the same four
failures as Linux. The other two did not obtain runners. All four Windows
jobs succeeded on C02. C03 `9d40d82`, run 51742448473, and Windows trigger
`7ea06e6`, run 51742456587, remain separate evidence. Windows passed
1826/1826 per version, 147/147 and real batch on 5.2.3. Six C03 Linux
and Mac jobs stayed in the headless step far beyond baseline durations.
Mac 4.5.9 and 5.2.3 did not get runners.

CI-only diagnostic `d511a4a`, run 51747350348, changed only the temporary
workflow to observe the fixtures separately and print call stacks, with a
17-minute step limit to preserve evidence. It has no certification credit.
Linux showed the failed suite summary followed by an interpreter shutdown
wait. The interruption fixture tried to restore a native handler represented
by None. That raised before it could release its eight waiting threads.
The unsupported-storage fixture also put the scratch folder below the
project, so the existing overlap check refused first.

C05 always releases and joins the threads, checks that none remain alive,
and uses sibling folders for the refusal fixture. The probe must both
leave storage unchanged and return protected. All 32 interruption attempts,
time limits, functional requirements and the 1826-result inventory stand.
The POSIX workspace hold remains a blocker even when the harness exits.
