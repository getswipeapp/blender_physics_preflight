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
