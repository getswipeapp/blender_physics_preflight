# SPDX-License-Identifier: GPL-3.0-or-later
"""Report builders (shared by the GUI export, the headless CLI and the tests).

Three formats: a human plain-text report, a machine JSON report and a self-contained
HTML report. All are pure functions of the scan ``results`` (plus an optional
pre-enumerated cache list for the disk-size section), so they run identically in the
GUI and headless."""
import html
import json

import bpy

from . import location

from .engine import (CHECKS, Status, GROUP_SETUP, GROUP_CACHE, GROUPS, check_status,
                     summary_counts, display_name)

_ICON = {
    Status.PASS: "[ OK ]",
    Status.WARNING: "[WARN]",
    Status.FAIL: "[FAIL]",
    Status.UNKNOWN: "[ ?? ]",   # "Couldn't verify" — see the note under Summary
    Status.NA: "[ -- ]",
}

# (label, css-slug) per status, for the HTML report.
_HTML_STATUS = {
    Status.PASS:    ("Pass", "pass"),
    Status.WARNING: ("Warning", "warn"),
    Status.FAIL:    ("Fail", "fail"),
    Status.UNKNOWN: ("Couldn’t verify", "unknown"),
    Status.NA:      ("N/A", "na"),
}

_HTML_CSS = """
:root{color-scheme:light}
*{box-sizing:border-box}
body{margin:0;background:#f4f5f7;color:#1c1f24;font:15px/1.5 -apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif}
.wrap{max-width:820px;margin:0 auto;padding:28px 20px 56px}
.verdict{font-size:22px;font-weight:700;color:#fff;padding:16px 20px;border-radius:12px;margin:0 0 14px}
.v-fail{background:#c0392b}.v-warn{background:#c8860a}.v-unknown{background:#2f6fb0}.v-pass{background:#2e8b57}.v-na{background:#6b7280}
.meta{color:#5b6672;margin:0 0 4px}
.summary{font-size:16px;margin:0 0 6px}
.note{color:#5b6672;font-size:13px;margin:0 0 20px}
h2{font-size:14px;text-transform:uppercase;letter-spacing:.04em;color:#5b6672;border-bottom:1px solid #dce0e6;padding-bottom:6px;margin:26px 0 10px}
.check{background:#fff;border:1px solid #e3e7ec;border-left-width:4px;border-radius:8px;padding:10px 14px;margin:0 0 8px}
.c-fail{border-left-color:#c0392b}.c-warn{border-left-color:#c8860a}.c-unknown{border-left-color:#2f6fb0}.c-pass{border-left-color:#2e8b57}.c-na{border-left-color:#c2c8d0}
.badge{display:inline-block;font-size:11px;font-weight:700;color:#fff;border-radius:999px;padding:2px 8px}
.b-fail{background:#c0392b}.b-warn{background:#c8860a}.b-unknown{background:#2f6fb0}.b-pass{background:#2e8b57}.b-na{background:#9aa2ad}
.title{font-weight:600;margin-left:6px}
.findings{list-style:none;margin:8px 0 2px;padding:0}
.findings li{padding:4px 0 4px 2px;font-size:14px;border-top:1px solid #f0f2f5}
.obj{font-weight:600}
.hint{color:#5b6672;font-size:13px;margin:2px 0 2px 14px}
.usage{border-collapse:collapse;width:100%;font-size:14px}
.usage td{padding:5px 8px;border-bottom:1px solid #eceef1}
.usage .num{text-align:right;font-variant-numeric:tabular-nums}
.usage .total td{font-weight:700;border-top:2px solid #cfd4da}
.foot{color:#7a828c;font-size:12px;margin-top:26px;border-top:1px solid #dce0e6;padding-top:12px}
""".strip()


def _enumerate_caches(scene=None):
    """Enumerate caches, returning ``(entries, ok)``. ``ok`` is ``False`` when
    enumeration RAISED — the caller must then report cache usage as UNKNOWN, never
    as a verified zero (R29-2). A genuinely cache-free scene returns ``([], True)``;
    an enumeration that failed returns ``([], False)`` — the two are distinct."""
    try:
        from . import cache_inspect as ci
        if scene is None:
            # PHYS-04: the whole file — every scene, the open one first.
            return list(ci.enumerate_all_caches(ci.scan_scenes())), True
        return list(ci.enumerate_caches(scene)), True
    except Exception:
        return [], False


def _enumerate_caches_safe(scene=None):
    """Best-effort cache list for the informational text/HTML size section.
    Never raises; drops the ok flag (callers that need it use ``_enumerate_caches``)."""
    return _enumerate_caches(scene)[0]


def _cache_usage_block(entries, ok):
    """Build the JSON ``cache_disk_usage`` block honestly (R29-2 / R30-1).

    Two INDEPENDENT facts are reported, never conflated:

      * ``enumerated`` — did the cache INVENTORY enumeration succeed? ``False`` only
        when enumeration raised (R29-2). A genuinely cache-free scene is
        ``True`` with an empty ``items`` list.
      * ``measured`` — was the on-disk SIZE of EVERY enumerated cache actually
        measured? A populated cache whose size could not be read (``disk_bytes``
        is ``None`` — ``_dir_size`` / ``_point_cache_bytes`` returned ``None``
        while enumeration still succeeded) leaves this ``False``.

    ``total_bytes`` is a VERIFIED COMPLETE figure only when both are true; the
    moment any enumerated cache went unmeasured it is ``null`` (unknown), never a
    misleading ``0`` or an undercount presented as the whole (R30-1). The sum of
    the caches that WERE measured is still reported, explicitly labelled, as
    ``known_subtotal_bytes``, and every enumerated cache — measured or not —
    appears in ``items`` (an unmeasured one with ``bytes: null``), so an
    unmeasurable size is preserved as unknown rather than silently dropped."""
    if not ok:
        return {"enumerated": False, "measured": False, "total_bytes": None,
                "known_subtotal_bytes": None, "unmeasured": None, "items": [],
                "error": "cache enumeration failed"}
    items = []
    subtotal = 0
    unmeasured = 0
    for e in (entries or []):
        b = getattr(e, "disk_bytes", None)
        items.append({"object": e.obj_name, "system": e.system, "bytes": b})
        if b is None:
            unmeasured += 1
        else:
            subtotal += b
    measured = (unmeasured == 0)
    return {"enumerated": True,
            "measured": measured,
            # A verified complete figure ONLY when nothing went unmeasured;
            # otherwise null (unknown), never a fabricated/undercounted total.
            "total_bytes": (subtotal if measured else None),
            "known_subtotal_bytes": subtotal,
            "unmeasured": unmeasured,
            "items": items}


def cache_usage_evidence(scene=None):
    """The canonical ``cache_disk_usage`` block from an INDEPENDENT safe enumeration,
    for recording as child-side evidence that ANCHORS a certified report's
    ``cache_disk_usage`` (review R36-1). Read-only.

    Uses the exact same enumeration and honesty rules as the report's own block
    (``_enumerate_caches`` -> ``_cache_usage_block``), but is captured separately —
    inside the scan, before serialization. The certification gate then requires the
    report's ``cache_disk_usage`` to EQUAL this evidence, so a report whose inventory
    is swapped for an internally-consistent but fabricated one (e.g. an empty
    ``items: []`` with ``total_bytes: 0``) after the scan no longer matches what the
    caches actually were and is rejected. Because the scene is unchanged between the
    scan and this call, an honest report's block and this evidence are identical;
    only tampering makes them diverge. Legitimate zero / unknown / partial inventories
    are reproduced faithfully (they match).

    R37 reliability: the certification child pins a single authoritative cache
    enumeration (it enumerates once and makes ``cache_inspect.enumerate_caches`` return
    that snapshot), so the report's block and this evidence are built from identical
    raw entries and cannot diverge through a second re-read of a changing cache — the
    anchor rejects tampering, never an honest report."""
    entries, ok = _enumerate_caches(scene)
    return _cache_usage_block(entries, ok)


def _cache_size_rows(entries):
    """(label, human_size, raw_bytes) for every cache that has a measured size."""
    from . import cache_inspect as ci
    rows = []
    for e in entries or []:
        b = getattr(e, "disk_bytes", None)
        if b is None:
            continue
        rows.append((("%s — %s" % (e.obj_name, e.system)), ci.human_bytes(b), b))
    return rows


def scan_scope_line():
    """PHYS-04: one line naming what a whole-file scan covered — every scene, with
    the render view layers in each — or None for a single-scene, single-layer file
    (whose report is unchanged)."""
    try:
        from .engine import scan_targets
        targets = scan_targets(bpy.context)
    except Exception:
        return None
    if len(targets) <= 1 and all(len(t.layers) <= 1 for t in targets):
        return None
    parts = []
    for t in targets:
        layers = ", ".join(vl.name for vl in t.layers)
        parts.append("%s%s [%s]" % (t.scene.name, " (open)" if t.active else "",
                                    layers))
    return "Scanned %d scene(s): %s" % (len(targets), "; ".join(parts))


def scan_scope():
    """PHYS-04d: the structured scan scope — every scanned scene in scan order (the
    open one first) with its render role and render view layers."""
    from .engine import scan_targets, render_roles
    targets = scan_targets(bpy.context)
    roles = render_roles(bpy.context.scene)
    return {"scenes": [{"name": t.scene.name, "open": bool(t.active),
                        "role": roles.get(t.scene.name) or "none",
                        "view_layers": [vl.name for vl in t.layers]}
                       for t in targets]}


def finding_scenes(r, scope_names):
    """(scene, scenes) for one finding: ``scenes`` lists every scanned scene it was
    found in (scan order); ``scene`` is that scene's name when it is exactly one,
    else null (a finding shared by several scenes, or file-wide)."""
    names = [n for n in scope_names if n in (getattr(r, "scenes", None) or [])]
    if not names and len(scope_names) == 1:
        names = list(scope_names)
    return (names[0] if len(names) == 1 else None), names


_NON_PASS = (Status.FAIL, Status.WARNING, Status.UNKNOWN)


def _by_scene(results):
    """[(scope entry, [non-PASS results attributed to it])] for a multi-scene scan,
    else []."""
    try:
        scope = scan_scope()["scenes"]
    except Exception:
        return []
    if len(scope) <= 1:
        return []
    names = [s["name"] for s in scope]
    out = []
    for s in scope:
        rs = [r for r in results if r.status in _NON_PASS
              and s["name"] in finding_scenes(r, names)[1]]
        out.append((s, rs))
    return out


def build_text_report(results, entries=None):
    lines = []
    lines.append("Failsafe report")
    lines.append("Blender %s" % bpy.app.version_string)
    fp = location.blend_filepath() or "(unsaved file)"
    lines.append("File: %s" % fp)
    scope = scan_scope_line()
    if scope:
        lines.append(scope)
    lines.append("=" * 68)

    counts = summary_counts(results)
    lines.append("Summary: %d Fail  %d Warning  %d Couldn't verify  %d Pass  %d N/A"
                 % (counts[Status.FAIL], counts[Status.WARNING],
                    counts[Status.UNKNOWN], counts[Status.PASS], counts[Status.NA]))
    lines.append('("Couldn\'t verify" = not enough evidence to confirm — NOT a '
                 "confirmed problem. Each one says why and what to do.)")
    lines.append("")
    by_scene = _by_scene(results)
    if by_scene:
        lines.append("Findings by scene")
        lines.append("-" * 17)
        for sc, rs in by_scene:
            n = {st: sum(1 for r in rs if r.status == st) for st in _NON_PASS}
            lines.append("    Scene '%s'%s: %d Fail  %d Warning  %d Couldn't verify"
                         % (sc["name"], " (open)" if sc["open"] else "",
                            n[Status.FAIL], n[Status.WARNING], n[Status.UNKNOWN]))
            for r in rs:
                who = (" (%s)" % r.object_name) if r.object_name else ""
                lines.append("        %s #%d%s: %s" % (_ICON[r.status], r.check_id, who,
                                                      r.message))
        lines.append("")

    for group in GROUPS:
        lines.append(group)
        lines.append("-" * len(group))
        group_checks = [m for m in CHECKS if m.group == group]
        for m in group_checks:
            st = check_status(results, m)
            lines.append("%s %s" % (_ICON[st], display_name(m, st)))
            for r in [r for r in results if r.check_id == m.id]:
                who = (" (%s)" % r.object_name) if r.object_name else ""
                lines.append("        %s%s: %s" % (_ICON[r.status], who, r.message))
                if r.hint:
                    lines.append("               > %s" % r.hint)
        lines.append("")

    # Disk usage (A4) — "see what your sims weigh", like Cache Commander, but
    # read-only and alongside the correctness checks.
    if entries is None:
        entries = _enumerate_caches_safe()
    rows = _cache_size_rows(entries)
    unmeasured = sum(1 for e in (entries or [])
                     if getattr(e, "disk_bytes", None) is None)
    if rows or unmeasured:
        total = sum(b for _, _, b in rows)
        from . import cache_inspect as ci
        _usage_title = "Cache disk usage (logical file size)"
        lines.append(_usage_title)
        lines.append("-" * len(_usage_title))
        for label, human, _ in sorted(rows, key=lambda r: r[2], reverse=True):
            lines.append("        %-40s %s" % (label, human))
        # Honest labelling (R30-1): when some caches couldn't be sized, the sum
        # above is a KNOWN SUBTOTAL, not the whole, and the unmeasured ones are
        # named as unknown — never folded into a confident total of 0.
        total_label = "SUBTOTAL (measured)" if unmeasured else "TOTAL"
        lines.append("        %-40s %s" % (total_label, ci.human_bytes(total)))
        if unmeasured:
            lines.append("        %-40s %s"
                         % ("%d cache(s) of unknown size" % unmeasured,
                            "not included above"))
        # R36-1 note: these are LOGICAL cache-file sizes (st_size), not a promise of
        # physical blocks occupied or freed — a sparse/compressed/shared file can use
        # fewer blocks than its logical length.
        lines.append("        (logical cache-file sizes; actual disk blocks "
                     "occupied or freed may be less)")
        lines.append("")

    lines.append("=" * 68)
    lines.append("Read-only tool. For disk-backed caches we verify the actual "
                 "files frame by frame rather than trusting Blender's 'baked' "
                 "flag. Memory caches, packed Geometry Nodes bakes and unsaved "
                 "files can't be proven from disk and are reported \"Couldn't "
                 "verify\" / N/A, never a false Pass.")
    return "\n".join(lines)


REPORT_SCHEMA = 2


def build_json_report(results, entries=None, cache_ok=None):
    """Machine-readable report (A7). A dict, JSON-serialised. Stable shape:

      {
        "tool": "failsafe", "schema": 2,
        "scan_scope": {"scenes": [{name, open, role, view_layers:[..]}]},  (schema 2)
        "blender": "...", "file": "...",
        "summary": {"FAIL":n,"WARNING":n,"UNKNOWN":n,"PASS":n,"NA":n},
        "overall": "FAIL"|"WARNING"|"UNKNOWN"|"PASS",
        "checks": [ {id,name,group,status,display,
                     findings:[{status,object,message,hint,scene,scenes}]} ],
        "cache_disk_usage": {"enumerated":bool,"total_bytes":n|null,"items":[{object,system,bytes}]}
      }

    Schema 2 (PHYS-04d) adds ``scan_scope`` and, per finding, ``scenes`` (every
    scanned scene the finding was found in, scan order) and ``scene`` (that name
    when exactly one, else null: shared by several scenes or file-wide). Schema 1
    consumers must check ``schema``; everything schema 1 had is unchanged.

    ``cache_ok`` tells the report whether the caller's ``entries`` came from a
    SUCCESSFUL enumeration. When ``entries`` is ``None`` the report enumerates
    itself and tracks success. A failed enumeration is reported as
    ``enumerated: false`` with a null total, never as a verified zero (R29-2).
    """
    counts = summary_counts(results)
    summary = {Status.FAIL: counts[Status.FAIL],
               Status.WARNING: counts[Status.WARNING],
               Status.UNKNOWN: counts[Status.UNKNOWN],
               Status.PASS: counts[Status.PASS],
               Status.NA: counts[Status.NA]}
    # Overall verdict: worst status that actually occurred among real checks.
    if counts[Status.FAIL]:
        overall = Status.FAIL
    elif counts[Status.WARNING]:
        overall = Status.WARNING
    elif counts[Status.UNKNOWN]:
        overall = Status.UNKNOWN
    else:
        overall = Status.PASS

    scope = scan_scope()
    scope_names = [s_["name"] for s_ in scope["scenes"]]
    checks = []
    for m in CHECKS:
        st = check_status(results, m)
        findings = []
        for r in results:
            if r.check_id != m.id:
                continue
            one, many = finding_scenes(r, scope_names)
            findings.append({"status": r.status, "object": r.object_name,
                             "message": r.message, "hint": r.hint,
                             "scene": one, "scenes": many})
        checks.append({"id": m.id, "name": m.name, "group": m.group,
                       "status": st, "display": display_name(m, st),
                       "findings": findings})

    if entries is None:
        entries, ok = _enumerate_caches()
    else:
        ok = True if cache_ok is None else bool(cache_ok)
    data = {
        "tool": "failsafe", "schema": REPORT_SCHEMA,
        "scan_scope": scope,
        "blender": bpy.app.version_string,
        "file": location.blend_filepath() or None,
        "summary": summary,
        "overall": overall,
        "checks": checks,
        "cache_disk_usage": _cache_usage_block(entries, ok),
    }
    return json.dumps(data, indent=2)


def _overall(counts):
    """Worst status that actually occurred among real checks (shared by JSON/HTML)."""
    if counts[Status.FAIL]:
        return Status.FAIL
    if counts[Status.WARNING]:
        return Status.WARNING
    if counts[Status.UNKNOWN]:
        return Status.UNKNOWN
    return Status.PASS


def build_html_report(results, entries=None):
    """Self-contained, offline HTML report (no external CSS/JS/fonts). Verdict-first,
    like Cache Commander's HTML, but read-only and alongside the correctness checks.
    Pure function of ``results`` so it runs identically in the GUI and headless."""
    e = html.escape
    counts = summary_counts(results)
    overall = _overall(counts)
    _, oslug = _HTML_STATUS[overall]
    headline = {Status.FAIL: "Not ready to render",
                Status.WARNING: "Review before rendering",
                Status.UNKNOWN: "Couldn’t fully verify",
                Status.PASS: "All clear"}[overall]

    out = []
    out.append("<!DOCTYPE html>")
    out.append('<html lang="en"><head><meta charset="utf-8">')
    out.append('<meta name="viewport" content="width=device-width, initial-scale=1">')
    out.append("<title>Failsafe report</title>")
    out.append("<style>%s</style>" % _HTML_CSS)
    out.append("</head><body><div class=\"wrap\">")
    out.append('<div class="verdict v-%s">%s</div>' % (oslug, e(headline)))
    out.append('<p class="meta">Blender %s &middot; File: %s</p>'
               % (e(bpy.app.version_string), e(location.blend_filepath() or "(unsaved file)")))
    scope = scan_scope_line()
    if scope:
        out.append('<p class="meta">%s</p>' % e(scope))
    out.append('<p class="summary"><b>%d</b> Fail &middot; <b>%d</b> Warning &middot; '
               '<b>%d</b> Couldn’t verify &middot; <b>%d</b> Pass &middot; '
               '<b>%d</b> N/A</p>'
               % (counts[Status.FAIL], counts[Status.WARNING], counts[Status.UNKNOWN],
                  counts[Status.PASS], counts[Status.NA]))
    out.append('<p class="note">“Couldn’t verify” means there was not enough '
               'evidence to confirm — it is <b>not</b> a confirmed problem. Each one '
               'says why and what to do.</p>')
    by_scene = _by_scene(results)
    if by_scene:
        out.append('<h2>Findings by scene</h2>')
        for sc, rs in by_scene:
            n = {st: sum(1 for r in rs if r.status == st) for st in _NON_PASS}
            out.append('<div class="check"><span class="title">Scene “%s”%s</span> '
                       '&middot; %d Fail &middot; %d Warning &middot; %d Couldn’t verify'
                       % (e(sc["name"]), " (open)" if sc["open"] else "",
                          n[Status.FAIL], n[Status.WARNING], n[Status.UNKNOWN]))
            if rs:
                out.append('<ul class="findings">')
                for r in rs:
                    who = ('<span class="obj">%s</span> ' % e(r.object_name)
                           if r.object_name else "")
                    out.append('<li>#%d %s%s</li>' % (r.check_id, who, e(r.message)))
                out.append('</ul>')
            out.append('</div>')

    for group in GROUPS:
        out.append('<h2>%s</h2>' % e(group))
        for m in [m for m in CHECKS if m.group == group]:
            st = check_status(results, m)
            label, slug = _HTML_STATUS[st]
            out.append('<div class="check c-%s">' % slug)
            out.append('<span class="badge b-%s">%s</span>'
                       '<span class="title">%s</span>'
                       % (slug, e(label), e(display_name(m, st))))
            frs = [r for r in results if r.check_id == m.id]
            if frs:
                out.append('<ul class="findings">')
                for r in frs:
                    who = ('<span class="obj">%s</span> ' % e(r.object_name)
                           if r.object_name else "")
                    out.append('<li>%s%s' % (who, e(r.message)))
                    if r.hint:
                        out.append('<div class="hint">%s</div>' % e(r.hint))
                    out.append('</li>')
                out.append('</ul>')
            out.append('</div>')

    if entries is None:
        entries = _enumerate_caches_safe()
    rows = _cache_size_rows(entries)
    unmeasured = sum(1 for en in (entries or [])
                     if getattr(en, "disk_bytes", None) is None)
    if rows or unmeasured:
        from . import cache_inspect as ci
        total = sum(b for _, _, b in rows)
        out.append('<h2>Cache disk usage (logical file size)</h2>')
        out.append('<table class="usage"><tbody>')
        for label, human, _b in sorted(rows, key=lambda r: r[2], reverse=True):
            out.append('<tr><td>%s</td><td class="num">%s</td></tr>'
                       % (e(label), e(human)))
        # Honest labelling (R30-1): an unmeasured cache is shown as unknown and
        # the sum is a measured subtotal, never a confident whole.
        total_label = "Subtotal (measured)" if unmeasured else "TOTAL"
        out.append('<tr class="total"><td>%s</td><td class="num">%s</td></tr>'
                   % (e(total_label), e(ci.human_bytes(total))))
        if unmeasured:
            out.append('<tr><td>%d cache(s) of unknown size</td>'
                       '<td class="num">not included</td></tr>'
                       % unmeasured)
        out.append('</tbody></table>')
        # R36-1: clarify these are LOGICAL cache-file sizes, not physical blocks.
        out.append('<p class="note">Logical cache-file sizes (st_size); the actual '
                   'disk blocks occupied or freed may be less for sparse, compressed '
                   'or shared files.</p>')

    out.append('<p class="foot">Read-only tool. For disk-backed caches we verify the '
               'actual files frame by frame rather than trusting Blender’s '
               '“baked” flag. Memory caches, packed Geometry Nodes bakes and '
               'unsaved files can’t be proven from disk and are reported '
               '“Couldn’t verify” / N/A, never a false Pass.</p>')
    out.append('</div></body></html>')
    return "\n".join(out)
