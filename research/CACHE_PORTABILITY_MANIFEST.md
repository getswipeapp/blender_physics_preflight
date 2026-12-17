# CACHE-08/09/10: cache portability, the upload manifest, job-copy verification

Owner direction (2026-12-13): "Continue CACHE-08/09/10 … complete the remaining
PHYS-04 and render-preflight gaps." Branch `rpf-table-stakes`.

## CACHE-10: the upload manifest (`failsafe/manifest.py`)

`blender -b -Y --factory-startup --python-expr "…cli.main()" -- --file shot.blend --manifest upload_manifest.json [--frames S-E]` (the manifest file must not exist yet, and may not be inside a cache folder; a file named on Blender's own command line is refused only after Blender has opened it, which may already have changed its caches)

### What it lists

Every file a render of the frame range reads:

- the .blend;
- linked libraries;
- external files: images (every UDIM tile, and **every image-sequence frame the render reads**, via #28's frame mapping, now shared as `checks_render.external_paths`), movie clips, sounds and fonts;
- for each disk cache (point caches, every Mantaflow stage, Geometry Nodes bakes), **exactly the cache frames that range reads**.

Each entry has its size and SHA-256. Paths are relative to the .blend's folder (POSIX),
or absolute when the file is outside the project and flagged `outside`. The JSON is
ASCII-only, so non-ASCII names are escaped.

### Which cache frames a range reads

| Render time | Cache frames read |
|---|---|
| Before the first cache frame | None: the simulation is at rest |
| After the last cache frame | The last frame, which Blender holds |
| On a stored frame | That frame |
| Between stored frames (a stepped cache) | The two stored frames around it |

With motion blur, the neighbouring frames are included, because the shutter reaches toward them.

### What is never dropped

- **Required files that are missing** are listed under `missing`, and the build exits 1.
- **Paths that can't be resolved** are listed under `unknown`: a relative path in an unsaved file, an unreadable file, or an image sequence whose read frames can't be determined. The build exits 2.

### Read-only

Building only reads. The single file written is the manifest the user asked for, and it
is written atomically.

## CACHE-09: verifying a farm job copy or an upload

**With Blender** (on the render node, with the job copy open):

`blender -b -Y --factory-startup --python-expr "…cli.main()" -- --file job_copy.blend --verify-manifest upload_manifest.json [--root <folder|zip>]`

**Without Blender** (standard library only):

`python3 failsafe/manifest.py verify upload_manifest.json <job-copy-folder | upload.zip> [--json]`

### Verdicts

One verdict per path:

| Verdict | Meaning |
|---|---|
| **verified here** | Size and SHA-256 match |
| **MISSING here** | The file isn't in the copy |
| **CHANGED here** | The size or contents differ |
| **couldn't verify** | The file couldn't be read, or it is an absolute path that can't be inside a zip |

### What verification handles

- **Zips:** a single top-level folder in the zip is detected.
- **Incomplete manifests:** an entry the manifest already lists as missing or unknown is carried over, so an incomplete manifest never verifies clean.
- **Exit codes:** the same as a scan: 0 all verified, 1 missing or changed, 2 couldn't verify, 3 usage.

## CACHE-08: cache portability

| Item | Status |
|---|---|
| Cloud-sync folder | Already #24 |
| Cache folder shared between sims | Already #21 |
| **Non-ASCII cache path** | **Ground truth: not a defect in Blender 4.2–5.2, so it is deliberately not flagged** |

### The non-ASCII probe

The throwaway workflow `dbg-nonascii` (deleted) ran on Windows × 4.2.9/4.5.9/5.0.1/5.2.3;
the same probe was also run locally on macOS 5.2.3. It covered two cases:

- **Cloth point cache:** the .blend in an ASCII folder, and in a folder named `caché_ü_日本`.
- **Mantaflow smoke:** the cache folder non-ASCII, and both the .blend and the cache non-ASCII.

Each case was baked, then reopened in a **fresh** Blender. Every case read back
identically to the ASCII control:

| What was compared | Result |
|---|---|
| Cloth | "6 frames on disk", the same evaluated position |
| Smoke | The same density sum as the control |

One step on 4.2.9 hit the known `ViewLayer.update()` SystemError while building the
fixture. That is unrelated to the path; the other non-ASCII smoke case on 4.2.9 matched
its control.

**Decision.** Flagging a non-ASCII path would be a false alarm. `cache08_nonascii_tests`
re-proves it on all 12 CI jobs, Linux included: a cloth baked into `caché_ü_日本` must be
read back by a fresh Blender, and Failsafe must pass it. If any Blender version starts
failing, the suite fails and the rule is revisited. The manifest and verification are
proven on non-ASCII paths and in zips too.

## Evidence

- `manifest_tests` (23):
  - frame arithmetic;
  - range exactness, with and without motion blur;
  - the .blend and an external texture;
  - SHA-256 and size;
  - read-only;
  - a missing frame inside vs outside the range;
  - the CLI build and its argument errors;
  - a complete, a partial and a moved job copy;
  - zips, with a top-level folder and with a missing file;
  - stdlib-only verify;
  - an incomplete manifest;
  - a non-manifest file;
  - an unsaved .blend.
- `cache08_nonascii_tests` (4).

**CI on `f9df55d`:** 1276/1276 in all 12 jobs (Windows, macOS and Linux × 4.2.9/4.5.9/5.0.1/5.2.3); acceptance 138/138 and real batch proof PASS on all three. Runs `49139364395` (macOS/Linux; the Linux 4.5.9 job was re-run once after `apt-get update` hit a 403 from the Microsoft package mirror, before any Failsafe step) and `49139366295` (Windows, temp branch `r7-win-ci`, deleted).
