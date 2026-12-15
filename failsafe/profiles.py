# SPDX-License-Identifier: GPL-3.0-or-later
"""RPF-10: workflow profiles. A profile changes how findings GATE for a kind of
work, never what the checks measure:

  * ``escalate``: a WARNING from these checks becomes a FAIL, because this workflow
    can't tolerate it;
  * ``local``: these checks measure THIS machine; where the work runs elsewhere a
    PASS becomes Couldn't verify (a WARNING or FAIL stays as it is);
  * ``not_part``: these checks are about a step this workflow doesn't have (an
    export never renders). Their findings become Not applicable, and the message
    keeps what they would have been.

Nothing else is ever lowered: no profile turns a FAIL or WARNING into a PASS, and a
FAIL only changes in a workflow the check is not part of. The default profile
changes nothing. At render time (F12) only escalations apply: nothing is lowered,
whatever the profile (see apply).
"""
from .engine import Status, Result, GROUP_RENDER, SEVERITY

PROFILES = {
    "default": {
        "label": "Default",
        "about": "Every check as Failsafe normally judges it.",
    },
    "animation": {
        "label": "Animation",
        "about": "A frame range rendered to image files. Frames that would be "
                 "skipped or overwritten, and caches that miss frames, block.",
        "escalate": {19: "every rendered frame needs its cached frame",
                     20: "a gap in the cache shows up as a jump in the animation",
                     31: "frames would be skipped or overwritten"},
    },
    "still": {
        "label": "Still",
        "about": "One frame rendered as an image. A changed frame rate since the "
                 "timing baseline doesn't matter for one frame.",
        "not_part": {23: "a still renders one frame, so playback timing doesn't "
                         "apply"},
    },
    "archviz": {
        "label": "ArchViz",
        "about": "Stills where materials must be exactly right: material and colour "
                 "warnings, and viewport/render differences, block.",
        "escalate": {33: "what the client approved in the viewport must render",
                     40: "a material that renders differently from how it's wired "
                         "is a visible defect"},
        "not_part": {23: "a still renders one frame, so playback timing doesn't "
                         "apply"},
    },
    "farm": {
        "label": "Render farm",
        "about": "Rendered on other machines: paths must be portable and caches "
                 "inside the project; this machine's disk space and memory say "
                 "nothing about a farm node.",
        "escalate": {22: "the farm only receives the project folder",
                     24: "a cloud-synced cache may be incomplete on the farm",
                     28: "the farm can't open a missing file",
                     34: "an absolute path doesn't exist on a farm node"},
        "local": {36: "free disk space was measured on this machine, not on the "
                      "farm",
                  41: "memory was measured on this machine, not on a farm node"},
    },
    "game": {
        "label": "Game export",
        "about": "Exported to a game engine: nothing is rendered in Blender, so "
                 "the render checks are not part of this workflow.",
        "not_part_groups": {GROUP_RENDER: "a game export doesn't render in "
                                          "Blender"},
    },
    "print3d": {
        "label": "3D print",
        "about": "Exported for printing: nothing is rendered, and real-world scale "
                 "must be right, so scale and size warnings block.",
        "escalate": {1: "unapplied scale changes the printed size",
                     8: "negative scale flips normals in the printed mesh",
                     9: "the printed object comes out the wrong size"},
        "not_part_groups": {GROUP_RENDER: "a 3D-print export doesn't render in "
                                          "Blender"},
    },
}

ORDER = ("default", "animation", "still", "archviz", "farm", "game", "print3d")


def names():
    return list(ORDER)


def get(name):
    """The profile called ``name`` (case-insensitive), or raise ValueError."""
    key = (name or "default").strip().lower().replace("-", "").replace(" ", "")
    key = {"3dprint": "print3d", "print": "print3d", "renderfarm": "farm"}.get(key, key)
    if key not in PROFILES:
        raise ValueError("unknown profile %r (choose from: %s)" % (
            name, ", ".join(ORDER)))
    return key, PROFILES[key]


def _copy(r, status, message):
    n = Result(r.check_id, r.check_name, r.group, status, message,
               object_name=r.object_name, hint=r.hint)
    n.scene = r.scene
    n.scenes = list(r.scenes)
    return n


def apply(results, name, at_render=False):
    """Results re-gated for the profile ``name``: a new list (the input is left as
    it is). The default profile returns the results unchanged.

    ``at_render``: the render-time check (F12 / a render job). A render IS happening
    on this machine, so the "not part of this workflow" and "this machine only"
    rules don't hold: only escalations apply, and no finding is ever lowered (a game
    or 3D-print profile must not hide a render blocker when you press F12)."""
    key, prof = get(name)
    if key == "default":
        return list(results)
    label = prof["label"]
    esc = prof.get("escalate", {})
    local = {} if at_render else prof.get("local", {})
    notp = {} if at_render else dict(prof.get("not_part", {}))
    groups = {} if at_render else prof.get("not_part_groups", {})
    for r in results:
        if r.group in groups and r.check_id not in notp:
            notp[r.check_id] = groups[r.group]
    out = []
    seen_np = set()
    for r in results:
        cid = r.check_id
        if cid in notp:
            if cid in seen_np:
                continue        # one Not applicable row per check
            seen_np.add(cid)
            worst = [x for x in results if x.check_id == cid]
            was = max((x.status for x in worst), key=lambda s: SEVERITY.get(s, 0))
            out.append(_copy(r, Status.NA, "Not part of the %s workflow: %s. "
                             "(Without this profile: %s.)" % (label, notp[cid], was)))
            continue
        if cid in esc and r.status == Status.WARNING:
            out.append(_copy(r, Status.FAIL, "[%s profile: blocks, because %s] %s" % (
                label, esc[cid], r.message)))
            continue
        if cid in local and r.status == Status.PASS:
            out.append(_copy(r, Status.UNKNOWN, "[%s profile: %s] %s" % (
                label, local[cid], r.message)))
            continue
        out.append(r)
    return out
