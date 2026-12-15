"""Certification-gate verdict — shared by the macOS and Windows test gates.

A suite run earns a PASS for one Blender version ONLY if its log proves the
suite ran to completion AND every test passed. The following are each a hard
FAILURE, even when Blender exits with code 0 (it does exactly that on a Python
``SystemError``, which is how a crashed Blender 4.2.9 fluid run used to be read
as a pass):

  * no completion sentinel                   -> the suite aborted/crashed
  * measurement-mode output (R19-1)          -> a non-certifiable run; rejected
  * no expected= inventory declaration (R19-1) -> a run that did not commit to a
                                                fixed test count cannot certify
                                                (this is how measurement mode and
                                                any pre-R19 output are refused)
  * any recorded test FAILURE/ERROR          -> failed != 0
  * inconsistent / short / wrong-count run   -> passed+failed != total, total==0,
                                                total below the floor, or
                                                total/passed != declared expected
  * wrong Blender version for the slot (R18-2) -> sentinel version != --version
  * a Python traceback / ViewLayer SystemError anywhere in the log
  * missing 'N passed, M failed, T total' summary line
  * a nonzero process exit code (when provided)

The whole point is that a green verdict can never rest on the process exit code
alone, and can never rest on a run that declined to declare how many tests it
should contain. ``evaluate_log`` is importable (the in-suite
``gate_selfcheck_tests`` regression calls it on crafted logs); run as a script it
is the CLI the gates invoke. The same function gates the main suite
(SUITE_DONE) and the Windows functional-acceptance run (ACCEPT_DONE) via
``sentinel_keyword`` — so acceptance gets the identical fixed-inventory
protection (R19-2), defeating a 0-passed/0-failed/0-total short run.

``require_marker`` (R18-3) is the sibling verdict for non-suite certification
steps (e.g. the Windows REAL multi-process batch proof) that do not emit a
sentinel but DO print an exact end-of-run success marker. It fails closed the
same way: the required marker must be present, no crash signature or forbidden
marker may appear, and the exit code (when given) must be 0.

Usage:
    python gate_check.py <logfile> [--exit-code N] [--min-total N] [--version LBL]
                         [--sentinel SUITE_DONE|ACCEPT_DONE]
    python gate_check.py <logfile> --marker "EXACT SUCCESS MARKER" \
        [--forbid "FORBIDDEN MARKER" ...] [--exit-code N]
"""
import json
import os
import re
import sys

# Field layout shared by every certification sentinel. ``expected=`` is captured
# optionally so a MISSING declaration can be detected and rejected (R19-1) rather
# than silently tolerated; it is NOT optional for certification.
_SENTINEL_TMPL = (
    r"%s version=(?P<version>\S+) passed=(?P<passed>\d+) "
    r"failed=(?P<failed>\d+) total=(?P<total>\d+)"
    r"(?: expected=(?P<expected>\d+))? "
    r"consistent=(?P<consistent>\w+) ok=(?P<ok>\w+)")

# R46-2: the human-readable "N passed, M failed, T total" summary must be a
# COMPLETE, UNIQUELY-IDENTIFIED line record, not an arbitrary substring. An
# unanchored search let a human-invalid line smuggle a genuine-looking count past
# the cross-check: prefixing the summary with "Expected result: " (a hypothetical,
# not the real result) still matched. The genuine summary is printed at the START
# of its own line in exactly one of two recognized forms — the suite's
# ``Blender <version>  |  N passed, M failed, T total`` or acceptance's
# ``Windows functional acceptance: N passed, M failed, T total`` — and nothing
# follows the count on that line. Anchor to the line start AND end (MULTILINE) and
# require one of those recognized lead-ins, so a leading narration ("Expected
# result: ...") no longer carries a count through and a trailing clause cannot ride
# after "total". A certification gate knowing the exact genuine record is the point.
# NB: the trailing class includes \r so the end-anchor also matches Windows CRLF
# logs (the CI captures stdout as "...total\r\n"); \r is not \n, so a bare ``$``
# would otherwise fail to match before the carriage return.
# R47-2: the suite lead-in CAPTURES the Blender version token (``sv``) printed in
# the summary ("Blender 5.2.3 LTS  | ..." -> sv="5.2.3"), so evaluate_log can
# require it to AGREE with the sentinel's version. A summary beginning
# "Blender 4.2.9 | ..." alongside a 5.2.3 sentinel (counts agreeing) used to
# certify; now the record-type's own version must match. (The acceptance lead-in
# carries no version — only one version runs acceptance — so ``sv`` is None there
# and the cross-check is skipped; the sentinel version is still checked against
# ``expected_version`` independently.)
# R48-1: each lead-in is captured in a named group (``suite`` / ``accept``) so
# evaluate_log can require the summary RECORD TYPE to match the sentinel kind. The
# acceptance lead-in carries no version, so a "Windows functional acceptance: ..."
# summary paired with a SUITE_DONE sentinel used to pass the counts cross-check AND
# skip the R47-2 version agreement entirely (sv is None there) — the summary↔sentinel
# version guard was bypassed by presenting the WRONG summary type. The sentinel now
# dictates which lead-in is acceptable, closing that bypass.
SUMMARY_RE = re.compile(
    r"^(?:(?P<suite>Blender (?P<sv>\S+)[^\n|]*\|[ \t]*)"
    r"|(?P<accept>Windows functional acceptance:[ \t]*))"
    r"(?P<passed>\d+) passed, (?P<failed>\d+) failed, (?P<total>\d+) total[ \t\r]*$",
    re.MULTILINE)

# R48-1: the summary record TYPE each completion sentinel requires. The suite
# (SUITE_DONE) prints the "Blender <version> | ..." summary; the Windows functional
# acceptance (ACCEPT_DONE) prints the "Windows functional acceptance: ..." summary.
# A summary of the other type is a record-type mismatch and is rejected.
_SENTINEL_SUMMARY_KIND = {"SUITE_DONE": "suite", "ACCEPT_DONE": "accept"}


def _no_dupe_pairs(pairs):
    """R45-3: object_pairs_hook that REJECTS a JSON object with a duplicate key.
    Ordinary json.loads silently keeps the last value for a repeated key, so a
    report with ``"schema": false, "schema": 1`` decodes to a clean ``schema==1``
    and the malformed first value vanishes. A certified report/evidence must be
    unambiguous, so a duplicate key anywhere in the object tree is fatal."""
    d = {}
    for k, v in pairs:
        if k in d:
            raise ValueError("duplicate JSON key: %r (ambiguous report/evidence)" % k)
        d[k] = v
    return d


def _reject_nonfinite(tok):
    """R46-3: object_hook for json's nonstandard constants. Standard JSON has no
    NaN / Infinity / -Infinity; Python's json ACCEPTS them by default via
    ``parse_constant``, so a report or evidence blob carrying ``"total_bytes": NaN``
    or ``Infinity`` decoded to a float that is not a real count and could slip a
    byte/count comparison. A certified report/evidence must be standard, finite
    JSON, so any such token is fatal — at every nesting level, since parse_constant
    fires wherever the token appears."""
    raise ValueError("non-finite JSON constant %r is not allowed in a certified "
                     "report/evidence (NaN/Infinity/-Infinity rejected)" % (tok,))


def _finite_float(s):
    """R47-3: parse_float hook that rejects a numeric literal which OVERFLOWS to a
    non-finite float. ``parse_constant`` (R46-3) only fires for the literal tokens
    NaN/Infinity/-Infinity, but a huge exponent like ``1e309`` is ordinary JSON
    number syntax that Python's ``float()`` silently rounds to ``inf`` — so
    ``{"value": 1e309}`` decoded to positive infinity and bypassed the constant
    gate. Every float token is now parsed and checked for finiteness, so an
    overflowing literal anywhere in the report or evidence is fatal. (Integer
    literals do not reach this hook and cannot be infinite — Python ints are exact
    and unbounded — so large integer byte counts are unaffected.)"""
    f = float(s)
    import math
    if not math.isfinite(f):
        raise ValueError("non-finite numeric value from literal %r (overflow to "
                         "inf/nan) is not allowed in a certified report/evidence "
                         "(R47-3)" % (s,))
    return f


def _loads_strict(text):
    """json.loads that rejects, at every nesting level, duplicate keys (R45-3), the
    nonstandard constants NaN / Infinity / -Infinity (R46-3), AND numeric literals
    that overflow to a non-finite float such as 1e309 (R47-3)."""
    return json.loads(text, object_pairs_hook=_no_dupe_pairs,
                      parse_constant=_reject_nonfinite, parse_float=_finite_float)

# Fatal crash signatures. Verified absent from clean passing runs on
# 4.5.9 / 5.0.1 / 5.2.3, so their presence always means a real crash.
CRASH_SIGNATURES = (
    "Traceback (most recent call last)",
    "getDataPointer",
    "ViewLayer.update()> returned a result with an exception",
)

# A run emitted in measurement mode (inventory NOT enforced). Its presence is a
# hard rejection: measurement must stay possible WITHOUT earning certification.
MEASURE_MARKERS = (
    "SUITE_MEASURE_ONLY",
    "ACCEPT_MEASURE_ONLY",
)

# The display token build_json_report emits for a check that produced NO result.
# An all-NA report means engine.run_all returned nothing for every check: the 27
# JSON entries are just the static registry, with zero evidence any check ran
# (R21-2). build_json_report always lists all 27 REGISTERED checks, so "27
# entries" alone never proves 27 checks executed.
_NA_DISPLAY = "NOT APPLICABLE"

# Stable marker a report carries when a registered check RAISED inside
# engine.run_all: that check's one finding has this message (engine
# CHECK_INTERNAL_ERROR_MSG begins with it). It is a REAL execution failure, NOT a
# legitimate "Couldn't verify" UNKNOWN, so a report carrying it is not a
# certifiable scan (R22). Detection anchors on this stable MESSAGE, never on the
# traceback text — engine truncates the traceback to its tail and a long one
# loses its "Traceback (most recent call last)" header, so a traceback-only check
# could miss it; the message is always present whatever the traceback length.
CHECK_INTERNAL_ERROR = "This check could not run (internal error)"

# The number of checks a complete Failsafe report lists: a HAND-DECLARED literal,
# not derived from the product, so a check that silently disappears (or appears)
# fails the gate. 27 through certification (d232345); 32 since the render-readiness
# checks #28-#32 (RPF table stakes); 36 since #33-#36 (RPF basics, RPF-19); 38 since #37-#38 (RPF-09, PHYS-05); 39 since #39 (RPF-07); 40 since #40 (RPF-08); 41 since #41 (RPF-16 memory); 42 since #42 (RPF-18). Every new check must bump this deliberately.
REGISTERED_CHECKS = 42

# Distinguishes "caller passed declared_code=None" from "caller passed nothing".
_UNSET = object()

# R51-1: the CLOSED key sets of the production schemas. A key outside its set is a
# tamper signal and is rejected (never silently ignored).
#   report top level / each check   — failsafe/report.py build_json_report
#   evidence envelope / provenance / per-check meta — the acceptance child's recorder
#   (certification/ci/win_acceptance.py instrumented_expr)
_REPORT_KEYS = frozenset({"tool", "schema", "blender", "file", "summary", "overall",
                          "checks", "cache_disk_usage"})
_CHECK_KEYS = frozenset({"id", "name", "group", "status", "display", "findings"})
# PHYS-04d: report schema 2 = schema 1 + a top-level ``scan_scope`` and per-finding
# ``scene`` / ``scenes``. Each schema has its OWN closed key sets: a v1 report may not
# carry a v2 key and a v2 report must carry every v2 key. Production emits
# REPORT_SCHEMA; the certification run passes ``report_schema=REPORT_SCHEMA`` to
# valid_cli_scan, so a report can't be downgraded to v1 to shed its scene attribution.
REPORT_SCHEMA = 2
_REPORT_KEYS_V2 = _REPORT_KEYS | {"scan_scope"}
_FINDING_KEYS_V1 = frozenset({"status", "object", "message", "hint"})
_FINDING_KEYS_V2 = _FINDING_KEYS_V1 | {"scene", "scenes"}
_SCOPE_KEYS = frozenset({"scenes"})
_SCOPE_SCENE_KEYS = frozenset({"name", "open", "role", "view_layers"})
_SCOPE_ROLES = frozenset({"render", "set", "none"})


def _report_schema(jd):
    """1 or 2 when ``schema`` is that real int (never a bool), else None."""
    v = jd.get("schema") if isinstance(jd, dict) else None
    if isinstance(v, int) and not isinstance(v, bool) and v in (1, 2):
        return v
    return None


def _scene_label(names):
    """Mirror of engine.scene_label (the message prefix of a partial-scope finding)."""
    if len(names) == 1:
        return "Scene '%s': " % names[0]
    return "Scenes %s: " % ", ".join("'%s'" % n for n in names)


def _v2_problems(jd):
    """PHYS-04d: every schema-2 rule beyond the key sets. ``scan_scope`` is a closed
    {scenes:[{name,open,role,view_layers}]} with unique string names, exactly one
    open scene listed first, a known role and string view layers. Each finding's
    ``scenes`` is a non-empty, duplicate-free list of scope names in scan order;
    ``scene`` is that name when there is exactly one, else null; a one-scene scope
    attributes every finding to that scene; and in a multi-scene scope a finding
    from only SOME scenes carries the matching "Scene(s) …: " message prefix."""
    probs = []
    sc = jd.get("scan_scope")
    if not isinstance(sc, dict) or set(sc) != _SCOPE_KEYS:
        return ["scan_scope is not a closed {scenes} object: %r" % (sc,)]
    lst = sc.get("scenes")
    if not isinstance(lst, list) or not lst:
        return ["scan_scope.scenes is not a non-empty list"]
    names = []
    for i, e in enumerate(lst):
        if not isinstance(e, dict) or set(e) != _SCOPE_SCENE_KEYS:
            probs.append("scan_scope scene %d keys %r != %s" % (
                i, sorted(e) if isinstance(e, dict) else e, sorted(_SCOPE_SCENE_KEYS)))
            continue
        if not isinstance(e["name"], str) or not e["name"]:
            probs.append("scan_scope scene %d has a bad name %r" % (i, e["name"]))
        if not isinstance(e["open"], bool):
            probs.append("scan_scope scene %d 'open' is not a bool" % i)
        if e["role"] not in _SCOPE_ROLES:
            probs.append("scan_scope scene %d has an unknown role %r" % (i, e["role"]))
        vls = e["view_layers"]
        if not isinstance(vls, list) or not all(isinstance(v, str) for v in vls):
            probs.append("scan_scope scene %d view_layers is not a list of strings" % i)
        names.append(e["name"])
    if probs:
        return probs
    if len(set(names)) != len(names):
        probs.append("scan_scope has duplicate scene names %r" % names)
    opens = [e["open"] for e in lst]
    if opens.count(True) != 1 or not opens[0]:
        probs.append("scan_scope must list exactly one open scene, first: %r" % opens)
    pos = {n: i for i, n in enumerate(names)}
    for c in (jd.get("checks") or []):
        if not isinstance(c, dict) or not isinstance(c.get("findings"), list):
            continue
        for f in c["findings"]:
            if not isinstance(f, dict) or set(f) != _FINDING_KEYS_V2:
                probs.append("check %r finding keys %s != %s" % (
                    c.get("id"), sorted(f) if isinstance(f, dict) else type(f).__name__,
                    sorted(_FINDING_KEYS_V2)))
                continue
            sn, one = f.get("scenes"), f.get("scene")
            cid = c.get("id")
            if (not isinstance(sn, list) or not sn or not all(isinstance(x, str) for x in sn)
                    or len(set(sn)) != len(sn) or any(x not in pos for x in sn)
                    or [pos[x] for x in sn] != sorted(pos[x] for x in sn)):
                probs.append("check %r finding has bad scenes %r (scope %r)" % (cid, sn, names))
                continue
            want = sn[0] if len(sn) == 1 else None
            if one != want:
                probs.append("check %r finding scene %r disagrees with scenes %r"
                             % (cid, one, sn))
            if len(names) == 1 and sn != names:
                probs.append("check %r finding scenes %r != the one scanned scene"
                             % (cid, sn))
            msg = f.get("message")
            if len(names) > 1 and len(sn) < len(names) and isinstance(msg, str) \
                    and not msg.startswith(_scene_label(sn)):
                probs.append("check %r finding attributed to %r lacks the matching "
                             "scene prefix" % (cid, sn))
    return probs
_ENVELOPE_KEYS = frozenset({"invoked", "findings", "meta", "provenance", "cache",
                            "schema"})
_PROVENANCE_KEYS = frozenset({"blender", "file"})
# PHYS-04c: envelope schema 2 adds the scene-aware record ``scenes``:
# [{name, invoked:[ids], findings:{id: rows}}] in scan order — each scene's own check
# invocations and FINAL per-scene results, before any scene prefix.
_ENVELOPE_KEYS_V2 = frozenset({"invoked", "findings", "meta", "provenance", "cache",
                               "schema", "scenes"})
_SCENE_EV_KEYS = frozenset({"name", "invoked", "findings"})
_META_KEYS = frozenset({"display", "name", "group"})

# ===========================================================================
# R49: CONSOLIDATED VALIDATION LAYER
#
# Two families of rules had grown one patch at a time across R17..R48. R49 puts
# each family behind ONE mechanism that every caller goes through:
#
#  (A) OPTIONAL DECLARATIONS (R49-3). Every optional input the gate accepts — a
#      process exit code handed to evaluate_log/require_marker, the child-written
#      declared exit code, and the optional evidence containers of valid_cli_scan
#      (report_meta, provenance, cache_evidence, evidence_schema) — is in exactly
#      one of two states:
#        * ABSENT: the caller did not supply it (the default ``ABSENT`` sentinel).
#          An absent optional declaration is skipped (or, in certification mode,
#          fails closed as missing where the rule requires it).
#        * SUPPLIED: ANY value the caller passed — INCLUDING an explicit ``None``.
#          A supplied declaration must be well-formed; ``None``/null is malformed,
#          never silently read as "absent". Before R49, ``declared_code=None`` (and
#          a garbled exit-code sidecar the parent turned into None) skipped the
#          exit-code agreement check entirely.
#
#  (B) LOG RECORDS (R49-1). Every completion record kind — the SUITE_DONE /
#      ACCEPT_DONE sentinel AND the "N passed, M failed, T total" summary — is
#      classified line by line through ``_classify_records``: a line is a STRICT
#      record, or (if it merely LOOKS like that record — an "opener" pattern) a
#      MALFORMED record, which is fatal; anything else is ignored. R48-2 applied
#      this to the sentinel only, so a contradictory summary line ("... 953 passed,
#      1 failed, 954 total INVALID") beside an honest one stayed invisible.
# ===========================================================================

ABSENT = _UNSET   # public name for "this optional declaration was not supplied"


def _is_int(x):
    """A REAL int — never a bool (bool subclasses int), float, string or None."""
    return isinstance(x, int) and not isinstance(x, bool)


def _exit_decl(name, value, reasons, nonzero_fatal=False):
    """R49-3: validate one OPTIONAL exit-code declaration in place.

    Returns ``ABSENT`` if the caller supplied nothing, the int if it is a well-formed
    exit code, or ``None`` if it was supplied but MALFORMED (a reason is appended).
    An explicit ``None`` is malformed (R49-3), as is any non-int — a bool, a float
    such as 2.9, or a numeric string (R48-4: never coerced with ``int()``). With
    ``nonzero_fatal`` a well-formed but nonzero code is also a reason (the log
    gates' "process exit code != 0")."""
    if value is _UNSET:
        return _UNSET
    if value is None:
        reasons.append("%s was explicitly supplied as null; an optional declaration "
                       "is either OMITTED (absent) or a real int — a supplied null is "
                       "malformed, never read as absent (R49-3)" % name)
        return None
    if not _is_int(value):
        reasons.append("%s %r is not an integer; it must be a real int, never a value "
                       "that merely coerces to one (bool/float/string) (R48-4/R49-3)"
                       % (name, value))
        return None
    if nonzero_fatal and value != 0:
        reasons.append("process exit code %s != 0" % value)
    return value


def _container_decl(name, value, kind, reasons, tag):
    """R49-3: validate one OPTIONAL evidence-container declaration.

    Returns ``(state, value)`` where state is "absent" (not supplied), "ok" (a value
    of the required container ``kind``), or "malformed" (supplied but null or of the
    wrong type — a reason citing ``tag`` is appended, and value is returned as None).
    Callers then apply their own absent-vs-required policy."""
    if value is _UNSET:
        return "absent", None
    if value is None:
        reasons.append("%s was explicitly supplied as null; a supplied evidence "
                       "declaration must be a JSON %s, and a null is malformed — it "
                       "is never treated as merely absent (R49-3/%s)"
                       % (name, kind.__name__ if kind is not dict else "object", tag))
        return "malformed", None
    if not isinstance(value, kind):
        reasons.append("%s is not a JSON %s (got %s); a list or other container "
                       "cannot impersonate it (%s)"
                       % (name, "object" if kind is dict else kind.__name__,
                          type(value).__name__, tag))
        return "malformed", None
    return "ok", value


def _classify_records(text, strict_re, openers):
    """R49-1: the ONE classifier for every completion-record kind.

    Splits ``text`` into lines and returns ``(matches, malformed)``: ``matches`` are
    the regex matches of lines that are COMPLETE, well-formed records under
    ``strict_re`` (matched against the single line); ``malformed`` are the lines
    that are NOT strict records yet match any ``openers`` pattern — they present
    themselves as that record kind, so a malformed or contradictory one is fatal
    rather than invisible. Every other line is ignored.

    A "line" is delimited by EVERY Python line boundary (``str.splitlines``: \\n,
    \\r\\n, a lone \\r, \\v, \\f, \\x1c-\\x1e, \\x85, \\u2028, \\u2029), not just \\n — a
    record placed after a vertical tab or a Unicode line separator, which many viewers
    render as a line of its own, is classified as a line-start record rather than
    hidden mid-line. (CRLF is one boundary, so Windows logs classify as before.)"""
    matches, malformed = [], []
    for line in text.splitlines():
        m = strict_re.match(line)
        if m is not None:
            matches.append(m)
        elif any(o.search(line) for o in openers):
            malformed.append(line.rstrip("\r"))
    return matches, malformed


def _invisible_prefix_class():
    """R51-2: the character class an OPENER skips before deciding a line "opens with"
    a record keyword: every Unicode WHITESPACE character (``str.isspace``: NBSP,
    U+3000 ideographic space, the U+2000.. spaces, ...) and every FORMAT character
    (Unicode category Cf: zero-width space/joiners, U+2060 word joiner, U+FEFF BOM,
    bidi controls, tag characters, ...). A viewer renders all of these as nothing or
    as blank indentation, so a record behind them still READS as opening with the
    keyword. Openers used ``[ \\t]*``, so an NBSP- or ZWSP-indented contradictory
    sentinel was neither a strict record nor an opener and was silently IGNORED —
    a second, contradictory (or duplicate) SUITE_DONE could ride beside a genuine one.
    (The STRICT record patterns keep ``[ \\t]*``: such a line is never a genuine
    record, so it becomes MALFORMED and fatal, never accepted.)"""
    import unicodedata
    chars = [chr(c) for c in range(0x110000)
             if not 0xD800 <= c <= 0xDFFF
             and (chr(c).isspace() or unicodedata.category(chr(c)) == "Cf")]
    return "[" + "".join(re.escape(ch) for ch in chars) + "]*"


# R51-2: ONE prefix class shared by every start-anchored opener (sentinel + summary).
_OPENER_PREFIX = _invisible_prefix_class()


def _sentinel_openers(keyword):
    # R48-2: a line that OPENS with the sentinel keyword as its own token presents
    # itself as a completion record. ("INVALID_SUITE_DONE ..." does not: the
    # "INVALID_" prefix precedes the keyword, so it is ignored per R46-2.)
    # R51-2: "opens with" skips ANY Unicode whitespace or invisible format character
    # (_OPENER_PREFIX), not just space/tab, so an NBSP/ZWSP/BOM/U+3000-indented
    # contradictory or duplicate sentinel is MALFORMED and fatal, never ignored.
    return (re.compile("^" + _OPENER_PREFIX + re.escape(keyword) + r"(?![\w])"),)


# R49-1: a line presents itself as a SUMMARY record if it opens with either
# recognized summary lead-in (the suite's "Blender <ver> ... |" or acceptance's
# "Windows functional acceptance:"), OR carries the "N passed, M failed, T total"
# count shape anywhere (case-insensitive). Any such line that is not a STRICT
# summary record is malformed and fatal — a contradictory summary can no longer
# sit beside an honest one unseen. (Blender's own startup banner "Blender 5.2.3
# LTS (hash ...)" has no "|" and no count shape, so it is not a summary opener;
# acceptance's header "Windows functional acceptance — Blender ..." has no ":".)
# R51-2: the lead-in openers skip the same invisible/Unicode-whitespace prefix as the
# sentinel opener (_OPENER_PREFIX).
_SUMMARY_OPENERS = (
    re.compile("^" + _OPENER_PREFIX + r"Blender[ \t]+\S+[^\n|]*\|"),
    re.compile("^" + _OPENER_PREFIX + r"Windows functional acceptance[ \t]*:"),
    re.compile(r"\d+[ \t]*passed[ \t]*,[ \t]*\d+[ \t]*failed[ \t]*,[ \t]*\d+[ \t]*total",
               re.IGNORECASE),
)


def _nonneg_int(x):
    """True iff ``x`` is a REAL non-negative integer — not a bool, a float, a
    numeric string, or None.

    Byte counts and summary totals are COUNTS: a certified figure must be an
    actual non-negative ``int``, never a value that merely COERCES to one via
    ``int()``. The old ``int(known) != s`` / ``int(tot) != s`` comparisons
    accepted ``0.9`` (→0), ``-0.2`` (→0) and ``"0"`` (→0), so a garbled or
    fabricated subtotal/total that happened to round to the item sum certified
    (R39-1). Callers in certification mode compare against this predicate and
    then test equality WITHOUT coercion. (``bool`` is an ``int`` subclass, so it
    is excluded explicitly.)"""
    return isinstance(x, int) and not isinstance(x, bool) and x >= 0


def _canonical_int_id(k):
    """R42-2: return the integer check id ONLY when ``k`` is a CANONICAL identifier
    — a real int (bool excluded), or the exact canonical decimal string of a
    non-negative int. Returns None for any aliased/coercible form. The earlier
    ``int(k)`` accepted ``"01"``, ``" 1 "``, ``"+1"`` and ``"1_0"`` (all -> 1 / 10)
    and would truncate a float key, so a tampered evidence key could resolve to a
    real id or two distinct keys could collide on one id. A string is canonical
    only when it is pure digits AND equals ``str(int(k))`` (so ``"0"`` is fine but
    ``"01"``/`" 1 "`/`"+1"`/`"1.0"` are rejected); whitespace, signs, underscores
    and fractions never pass."""
    if isinstance(k, bool):
        return None
    if isinstance(k, int):
        return k if k >= 0 else None
    if isinstance(k, str) and k.isdigit() and k == str(int(k)):
        return int(k)
    return None


def _same_file(a, b):
    """True iff paths ``a`` and ``b`` denote the SAME real file — not merely a
    matching basename (R29-1). Identity is by inode (``os.path.samefile``) when
    both exist, which is robust to path-spelling differences (Windows 8.3 short
    names, symlinks, redundant separators); otherwise it falls back to canonical
    real-path equality. Two different files that happen to share a basename
    (``/a/fix.blend`` vs ``/b/fix.blend``) are never treated as the same file."""
    if not a or not b:
        return False
    try:
        if os.path.samefile(a, b):
            return True
    except OSError:
        # One or both do not exist right now — fall back to canonical paths.
        pass
    # Canonical real-path equality, but ONLY when the resolved path actually
    # EXISTS. Two identical *nonexistent* paths resolve to the same string yet
    # prove no real file identity (R30-2): the identity of a missing/deleted file
    # cannot be established, so report False rather than a false match. (Two
    # genuinely different paths already differ here, preserving the R29-1
    # basename-is-not-enough rejection.)
    try:
        ra = os.path.realpath(str(a))
        rb = os.path.realpath(str(b))
        return ra == rb and os.path.exists(ra)
    except OSError:
        return False


def _sentinel_re(keyword):
    # R46-2: anchor the sentinel to the START of a line (MULTILINE). The genuine
    # sentinel is printed at the start of its own line; an unanchored search let a
    # human-invalid line pass by substring — prefixing "INVALID_" onto "SUITE_DONE"
    # ("INVALID_SUITE_DONE version=...") still matched the embedded "SUITE_DONE ..."
    # and certified a log a human would read as explicitly invalid. A leading
    # token such as "INVALID_" means the line no longer STARTS with the keyword, so
    # it is rejected; the genuine line (keyword at column 0, optional indentation)
    # still matches.
    # R47-1: ALSO anchor the END of the line. The sentinel was anchored only at the
    # start, so an otherwise-honest record with trailing junk — "... ok=yes BUT
    # INVALID" — still matched up to ``ok=yes`` and certified. Require the record to
    # be a COMPLETE line: nothing may follow ``ok=<word>`` but optional trailing
    # whitespace / CRLF. ``\w+`` stops at the space before "BUT", so the end-anchor
    # then fails on the trailing text and the record is rejected.
    return re.compile(r"^[ \t]*" + (_SENTINEL_TMPL % re.escape(keyword))
                      + r"[ \t\r]*$", re.MULTILINE)


class Verdict:
    def __init__(self, ok, reasons, info):
        self.ok = ok
        self.reasons = reasons
        self.info = info


def evaluate_log(text, exit_code=_UNSET, min_total=1, expected_version=None,
                 sentinel_keyword="SUITE_DONE", require_expected=True):
    """Return a Verdict for one completion log. ``ok`` is True only if the run is
    a genuine, complete, all-passing run that declared and met a fixed test
    inventory. ``exit_code`` is an OPTIONAL declaration (R49-3): omit it when the
    process exit is unknown; a supplied value must be a real int (an explicit
    None is malformed, not absent)."""
    reasons = []
    info = {}
    # R49-3: classify the optional exit-code declaration ONCE, up front.
    _exit_decl("process exit code", exit_code, reasons, nonzero_fatal=True)

    for sig in CRASH_SIGNATURES:
        if sig in text:
            reasons.append("crash signature present: %r" % sig)
    # R19-1: measurement-mode output can never certify, whatever else it says.
    for mk in MEASURE_MARKERS:
        if mk in text:
            reasons.append("measurement-mode marker present (%s): not a "
                           "certifiable run" % mk)

    # R48-2 / R49-1: the sentinel goes through the shared record classifier. A line
    # that OPENS with the sentinel keyword but is NOT a complete, well-formed record
    # is a malformed/contradictory completion record and is fatal — the R47-1
    # end-anchor alone merely stopped such a line from MATCHING, so a contradictory
    # record beside a genuine one used to be invisible.
    matches, malformed = _classify_records(text, _sentinel_re(sentinel_keyword),
                                           _sentinel_openers(sentinel_keyword))
    if malformed:
        reasons.append("malformed or contradictory %s completion record(s): a line "
                       "opens with the sentinel keyword but is not a complete, "
                       "well-formed record — %r (R48-2)"
                       % (sentinel_keyword, malformed[:4]))
    if not matches:
        reasons.append("no %s completion sentinel (suite did not finish or ran "
                       "in a non-certifiable mode)" % sentinel_keyword)
        return Verdict(False, reasons, info)
    if len(matches) > 1:
        reasons.append("multiple %s sentinels (%d)"
                       % (sentinel_keyword, len(matches)))

    m = matches[-1]
    passed = int(m.group("passed"))
    failed = int(m.group("failed"))
    total = int(m.group("total"))
    expected = int(m.group("expected")) if m.group("expected") is not None else None
    consistent = m.group("consistent") == "yes"
    ok_flag = m.group("ok") == "yes"
    version = m.group("version")
    info.update(passed=passed, failed=failed, total=total, version=version,
                expected=expected, consistent=consistent, ok=ok_flag)

    if failed != 0:
        reasons.append("%d test(s) failed" % failed)
    if passed + failed != total:
        reasons.append("count mismatch: passed+failed=%d != total=%d"
                       % (passed + failed, total))
    if not consistent:
        reasons.append("suite reported inconsistent count")
    if not ok_flag:
        reasons.append("suite self-reported ok=no")
    if total < min_total:
        reasons.append("total=%d below expected minimum %d (incomplete suite)"
                       % (total, min_total))
    # R18-1 / R19-1: the run must declare its expected inventory as expected=,
    # and the live count must match it exactly. A missing expected= (measurement
    # mode, or any run that declined to commit to a count) is itself fatal, so a
    # shortened run can no longer ride under the floor by omitting the field.
    if expected is None:
        if require_expected:
            reasons.append("no expected= inventory declaration "
                           "(measurement-mode or pre-R19 output cannot certify)")
    else:
        if total != expected:
            reasons.append("test-inventory mismatch: total=%d != declared expected=%d"
                           % (total, expected))
        if passed != expected:
            reasons.append("test-inventory mismatch: passed=%d != declared expected=%d"
                           % (passed, expected))
    # R18-2: the slot must have run the Blender version it claims to certify.
    if expected_version and version != expected_version:
        reasons.append("version mismatch: log=%s expected=%s"
                       % (version, expected_version))
    # R45-1: the human-readable "N passed, M failed, T total" summary line must
    # exist AND AGREE with the sentinel, and must independently report zero
    # failures. Previously only the sentinel counts were trusted and the summary
    # line was checked for mere PRESENCE, so a log whose summary honestly said
    # "953 passed, 1 failed" while a forged sentinel claimed "passed=954 failed=0"
    # certified. Every summary line is now cross-checked; any disagreement or any
    # recorded failure in the summary is fatal.
    # R49-1: the summary goes through the SAME record classifier as the sentinel. A
    # line that presents itself as a summary (a recognized lead-in, or the count
    # shape anywhere) but is not a complete strict summary record is malformed and
    # FATAL — a contradictory "Blender 5.2.3 LTS | 953 passed, 1 failed, 954 total
    # INVALID" beside the honest summary no longer rides invisibly. The summary must
    # also be UNIQUE, exactly like the sentinel.
    summary_matches, summary_bad = _classify_records(text, SUMMARY_RE,
                                                     _SUMMARY_OPENERS)
    if summary_bad:
        reasons.append("malformed or contradictory summary record(s): a line presents "
                       "itself as an 'N passed, M failed, T total' summary but is not "
                       "a complete, well-formed summary record — %r (R49-1)"
                       % (summary_bad[:4],))
    if len(summary_matches) > 1:
        reasons.append("multiple summary records (%d); the summary must be unique "
                       "(R49-1)" % len(summary_matches))
    # R48-1: the summary record TYPE must match the sentinel kind. An acceptance-form
    # summary ("Windows functional acceptance: ...") standing in for a SUITE_DONE run
    # (or vice versa) used to pass the counts cross-check and, because the acceptance
    # lead-in carries no version, SKIP the R47-2 summary↔sentinel version agreement —
    # so the wrong summary type was a clean bypass of the version guard. Require the
    # summary whose lead-in belongs to this sentinel.
    required_kind = _SENTINEL_SUMMARY_KIND.get(sentinel_keyword)
    if not summary_matches:
        reasons.append("no 'N passed, M failed, T total' summary line")
    else:
        for sm in summary_matches:
            s_kind = "suite" if sm.group("suite") is not None else "accept"
            if required_kind is not None and s_kind != required_kind:
                reasons.append("summary record type %r does not match the %s sentinel "
                               "(expected the %s-form summary line) (R48-1)"
                               % (s_kind, sentinel_keyword, required_kind))
            s_passed = int(sm.group("passed"))
            s_failed = int(sm.group("failed"))
            s_total = int(sm.group("total"))
            if s_failed != 0:
                reasons.append("summary line reports %d failed test(s)" % s_failed)
            if (s_passed, s_failed, s_total) != (passed, failed, total):
                reasons.append(
                    "summary line (%d passed, %d failed, %d total) disagrees with "
                    "%s sentinel (%d passed, %d failed, %d total)"
                    % (s_passed, s_failed, s_total, sentinel_keyword,
                       passed, failed, total))
            # R47-2: when the summary carries a Blender version token (the suite
            # form, "Blender <sv> ... |"), it must AGREE with the sentinel's version.
            # The summary prints the full version_string ("5.2.3 LTS") and ``sv`` is
            # its leading token ("5.2.3"), which equals the sentinel's numeric version
            # ("5.2.3"). A summary "Blender 4.2.9 | ..." alongside a 5.2.3 sentinel is
            # a record-type/version mismatch and is rejected.
            s_ver = sm.group("sv")
            if s_ver is not None and s_ver != version:
                reasons.append(
                    "summary Blender version %r disagrees with the %s sentinel "
                    "version %r (R47-2)" % (s_ver, sentinel_keyword, version))
    return Verdict(len(reasons) == 0, reasons, info)


def require_marker(text, marker, forbidden=(), exit_code=_UNSET, allowed_suffixes=()):
    """R18-3: fail-closed verdict for a certification step that prints an exact
    end-of-run success marker instead of a sentinel (e.g. the Windows REAL batch
    proof). ``ok`` is True only if the required marker is present AND no crash
    signature or forbidden marker appears AND the exit code (if given) is 0. A
    script that crashes before printing its marker while Blender exits 0 is
    therefore rejected, not passed on the exit code.

    R46-1: the marker must be a COMPLETE line record, not merely a line PREFIX. The
    R45-2 line-prefix rule still let a CONTRADICTORY suffix smuggle the marker
    through — a line that READS as a negation but STARTS with the marker, e.g.
    "ALL CHECKS PASSED is FALSE", satisfied ``startswith`` and certified. A matching
    line, after stripping surrounding whitespace, must now EQUAL the marker EXACTLY,
    or equal the marker followed by one of ``allowed_suffixes`` — the explicitly
    permitted genuine suffixes (the real batch proof prints
    "...ALL CHECKS PASSED (real subprocesses)", so the caller permits
    " (real subprocesses)"). Any other trailing text ("... is FALSE") is not an
    allowed suffix, so the line does not match and the marker is treated as absent."""
    reasons = []
    info = {"marker": marker}
    # R49-3: the exit code is an OPTIONAL declaration (absent vs supplied-must-be-int).
    _exit_decl("process exit code", exit_code, reasons, nonzero_fatal=True)
    for sig in CRASH_SIGNATURES:
        if sig in text:
            reasons.append("crash signature present: %r" % sig)
    for bad in forbidden:
        if bad and bad in text:
            reasons.append("forbidden marker present: %r" % bad)
    # R46-1: accept a line iff it is EXACTLY the marker, or the marker plus one
    # explicitly-permitted genuine suffix — never the marker plus arbitrary text.
    # R50-1: the marker goes through the SAME consolidated record classifier as the
    # sentinel and summary (``_classify_records``). R46-1 only asked whether ANY line
    # was an exact marker record, so a contradictory second marker record ("ALL CHECKS
    # PASSED is FALSE") beside a genuine one was ignored and the log certified. Now:
    #   * STRICT record = the whole line (surrounding whitespace aside) is exactly the
    #     marker, or the marker plus one explicitly-permitted suffix;
    #   * OPENER = any line that CONTAINS the marker text — it presents itself as a
    #     marker record; one that is not strict is MALFORMED and fatal;
    #   * the strict record must be UNIQUE.
    # (A negation that does not contain the marker verbatim — "NOT ALL CHECKS PASSED"
    # vs marker "REAL BATCH PROOF: ALL CHECKS PASSED" — is not an opener and leaves the
    # marker absent, as before.)
    if not marker:
        reasons.append("require_marker needs a non-empty marker")
        return Verdict(False, reasons, info)
    _sfx = "|".join(re.escape(x) for x in allowed_suffixes)
    strict = re.compile(r"^\s*" + re.escape(marker)
                        + (r"(?:%s)?" % _sfx if _sfx else "") + r"\s*$")
    opener = re.compile(re.escape(marker))
    m_ok, m_bad = _classify_records(text, strict, (opener,))
    info["marker_records"] = len(m_ok)
    if m_bad:
        reasons.append("malformed or contradictory marker record(s): a line contains "
                       "the marker %r but is not exactly the marker (or the marker plus "
                       "a permitted suffix) — %r (R50-1)" % (marker, m_bad[:4]))
    if not m_ok:
        reasons.append("required completion marker absent as a COMPLETE line "
                       "(exact marker, optionally one permitted suffix %r): %r"
                       % (tuple(allowed_suffixes), marker))
    elif len(m_ok) > 1:
        reasons.append("multiple marker records (%d); the completion marker must be "
                       "unique (R50-1)" % len(m_ok))
    return Verdict(len(reasons) == 0, reasons, info)


def valid_cli_report(returncode, text, expected_checks=None, min_executed=1,
                     allowed_codes=(0,), child_stderr="", declared_code=_UNSET,
                     required_ids=None):
    """A CLI scan child counts as a genuine, complete scan ONLY if ALL hold:

      * R20-1: it produced a complete, valid Failsafe JSON report (parses, is a
        dict, tool=="failsafe", exactly ``expected_checks`` checks, a non-empty
        summary, no ``error`` key, no "Failsafe internal error"). Verified real
        behaviour: a ``blender -b --python-expr`` child that raises a Python
        error still EXITS 0, so the exit code alone can never prove the scan ran.
      * R21-1: the REAL process exit code (``returncode``) — NOT a child-written
        sidecar — is an accepted verdict (``allowed_codes``), and when a
        ``declared_code`` sidecar is supplied it must AGREE with the real exit. A
        crash can write a sidecar of 0 then exit; a traceback it leaves on stderr
        used to be discarded, so ``child_stderr`` is scanned for crash signatures
        too, not just the report body.
      * R21-2: at least ``min_executed`` checks actually EXECUTED (status other
        than "NOT APPLICABLE"). build_json_report always lists all 27 REGISTERED
        checks, so a zero-result scan (engine.run_all()==[], or a no-op scan of an
        empty scene) still yields 27 entries, an all-N/A summary and exit 0 — and
        would otherwise be accepted. The summary's non-N/A tally must also match
        the checks array, so a forged summary cannot fake execution. Legitimate
        individual N/A results are preserved; only the all-N/A case is rejected.
      * R22-1: when ``required_ids`` is given, EVERY one of those registered check
        ids must have EXECUTED (non-N/A) in this report. ``min_executed`` alone
        only proves *some* check ran, so a partial scan that ran just one of 27
        (e.g. engine.run_all returning a single Result) still passed. A fixture
        the caller controls is known to exercise a specific SET of checks;
        requiring that whole set rejects a scan that ran fewer, because the
        missing checks are still N/A and "27 listed" never proves they ran.
      * R22: a report carrying the per-check internal-error marker
        (``CHECK_INTERNAL_ERROR`` — a registered check RAISED) is rejected. This
        is distinct from a legitimate "Couldn't verify" UNKNOWN, which is
        preserved; only a genuine internal execution failure is rejected, and the
        detection does not depend on the (truncatable) traceback text.

    ``allowed_codes`` defaults to ``(0,)`` (a clean verdict); a real scan of a
    fixture that legitimately WARNs/UNKNOWNs reaches a defined verdict (1/2) and
    callers may widen the set — the exit code is a sanity cross-check, never the
    proof of success."""
    reasons = []
    info = {}
    # R21-1: the real process exit code is authoritative, not a child-written
    # sidecar. Require a defined, accepted verdict and (if a sidecar was written)
    # that it agrees with what the process actually returned.
    # R49-3: the REAL process exit is a required int — compared WITHOUT int()
    # coercion, like every other count/code the gate reads.
    if not _is_int(returncode) or returncode not in allowed_codes:
        reasons.append("exit code %r is not an accepted clean verdict %s"
                       % (returncode, tuple(allowed_codes)))
    # R48-4 / R49-3: the child-written declared code is an OPTIONAL declaration. If
    # the caller OMITS it (ABSENT), there is nothing to cross-check. If it is
    # SUPPLIED — including an explicit null, which earlier code silently read as
    # "absent" and so skipped the agreement check — it must be a real int (never a
    # bool/float/numeric string, never None) AND equal the real process exit exactly.
    _dc = _exit_decl("child-written exit code", declared_code, reasons)
    if _is_int(_dc) and _dc != returncode:
        reasons.append("child-written exit code %s disagrees with the "
                       "real process exit %r (R21-1)" % (_dc, returncode))
    # R21-1: a crash can leave a valid-looking report but a traceback on stderr,
    # which the parent used to throw away. Inspect report body AND child output.
    blob = text + "\n" + (child_stderr or "")
    for sig in CRASH_SIGNATURES:
        if sig in blob:
            reasons.append("crash signature present: %r" % sig)
    if "Failsafe internal error" in blob:
        reasons.append("CLI reported an internal error")
    # R22: a registered check that RAISED is reported as an UNKNOWN finding with
    # this stable message. That is a real execution failure, not a legitimate
    # "Couldn't verify" UNKNOWN, so the scan cannot certify. Anchored on the
    # message (not the traceback, which engine truncates and can lose its header).
    if CHECK_INTERNAL_ERROR in blob:
        reasons.append("a registered check hit an internal error (not a "
                       "legitimate UNKNOWN): %r (R22)" % CHECK_INTERNAL_ERROR)
    if not text.strip():
        reasons.append("empty report (the scan produced no output)")
        return Verdict(False, reasons, info)
    try:
        jd = _loads_strict(text)  # R45-3: reject duplicate keys
    except Exception as e:
        reasons.append("report is not valid JSON: %s" % e)
        return Verdict(False, reasons, info)
    if not isinstance(jd, dict):
        reasons.append("report is not a JSON object")
        return Verdict(False, reasons, info)
    if jd.get("tool") != "failsafe":
        reasons.append("missing failsafe tool marker")
    checks = jd.get("checks")
    n = len(checks) if isinstance(checks, list) else -1
    info["checks"] = n
    if expected_checks is None:
        expected_checks = REGISTERED_CHECKS
    if n != expected_checks:
        reasons.append("report has %s checks, expected %d" % (n, expected_checks))
    summary = jd.get("summary")
    if not isinstance(summary, dict) or not summary:
        reasons.append("report missing summary")
    # R44-3: reject the top-level 'error' KEY's PRESENCE, whatever its value. The
    # earlier ``jd.get("error")`` only rejected a TRUTHY error, so an otherwise
    # honest report with ``error: null`` or ``error: false`` certified. The honest
    # report schema (report.py build_json_report) never emits a top-level 'error'
    # key — the only ``error`` lives inside cache_disk_usage on the enumeration-
    # failure path — so its mere presence at top level is a tamper signal.
    if "error" in jd:
        reasons.append("report carries a top-level 'error' key (error=%r); the honest "
                       "report schema omits it entirely, so its presence is rejected "
                       "(R44-3)" % (jd.get("error"),))
    # R51-1: generalise R44-3 from ONE named key to the whole schema. The report's
    # top-level keys and every check's keys must come from the production schema
    # (report.py build_json_report); ANY other key — "certified": true, "errors": [..],
    # a per-check "error" / "status_override" — is a tamper signal and is rejected,
    # the same discipline the finding key set (R43-1), the summary buckets (R40-1) and
    # the anchored cache block (R36-1/R43-3) already get. (Top-level "error" keeps its
    # R44-3 message above.)
    _ver = _report_schema(jd)
    _keys = _REPORT_KEYS_V2 if _ver == 2 else _REPORT_KEYS
    _top_extra = sorted(k for k in jd if k not in _keys and k != "error")
    if _top_extra:
        reasons.append("report carries top-level key(s) %s outside the production "
                       "schema %s; a schema-foreign key is rejected, never ignored "
                       "(R51-1)" % (_top_extra, sorted(_keys)))
    if _ver == 2:
        if "scan_scope" not in jd:
            reasons.append("schema-2 report lacks scan_scope (PHYS-04d)")
        else:
            _v2p = _v2_problems(jd)
            if _v2p:
                reasons.append("schema-2 scene attribution is invalid: %s (PHYS-04d)"
                               % (_v2p[:6],))
    if isinstance(checks, list):
        _chk_extra = [(c.get("id"), sorted(k for k in c if k not in _CHECK_KEYS))
                      for c in checks if isinstance(c, dict)
                      and any(k not in _CHECK_KEYS for k in c)]
        if _chk_extra:
            reasons.append("report check(s) carry key(s) outside the production check "
                           "schema %s: %s (R51-1)"
                           % (sorted(_CHECK_KEYS), _chk_extra[:6]))
    # R21-2: prove checks actually executed, not merely that 27 registry entries
    # were listed. Count the checks that reached a real verdict (non-N/A); an
    # all-N/A report is exactly what engine.run_all()==[] produces and is no
    # evidence the scan ran.
    if isinstance(checks, list):
        executed = sum(1 for c in checks if isinstance(c, dict)
                       and c.get("status") != _NA_DISPLAY)
        findings = sum(len(c.get("findings") or []) for c in checks
                       if isinstance(c, dict))
        info["executed"] = executed
        info["findings"] = findings
        if executed < min_executed:
            reasons.append("report shows %d executed (non-N/A) checks (< %d): an "
                           "all-N/A report is not evidence the scan ran (R21-2)"
                           % (executed, min_executed))
        # Integrity: a report cannot claim execution in the summary that the
        # checks array denies (or vice versa).
        if isinstance(summary, dict):
            # R40-1: the summary buckets are COUNTS. The earlier ``int(v)`` coerced a
            # bool/float/numeric-string to an integer, so a garbled bucket that
            # happened to sum to the executed count passed this integrity check.
            # Require every bucket value to be a REAL non-negative int (never a bool)
            # and sum WITHOUT coercion. build_json_report always emits integer
            # counts, so this rejects only a malformed summary, never an honest one.
            bad_vals = {k: v for k, v in summary.items() if not _nonneg_int(v)}
            if bad_vals:
                reasons.append("summary bucket(s) are not non-negative integers: "
                               "%r (R40-1)" % (bad_vals,))
            else:
                non_na = sum(v for k, v in summary.items() if k != _NA_DISPLAY)
                if non_na != executed:
                    reasons.append("summary non-N/A total %d disagrees with %d "
                                   "executed checks (R21-2)" % (non_na, executed))
        # R22-1: a count floor (min_executed) only proves SOME check ran, so a
        # 1-of-27 partial scan still passed. The fixture the caller scans is known
        # to exercise a specific SET of checks; require every one of them to have
        # executed (non-N/A), so a scan that ran fewer is rejected — the missing
        # ids are still N/A and "27 listed" never proves they ran.
        if required_ids:
            executed_ids = {c.get("id") for c in checks if isinstance(c, dict)
                            and c.get("status") != _NA_DISPLAY}
            missing = sorted(i for i in required_ids if i not in executed_ids)
            info["required_missing"] = missing
            if missing:
                reasons.append("required checks did not execute (still N/A): %s — "
                               "a 27-entry report does not prove these ran (R22-1)"
                               % missing)
    elif required_ids:
        reasons.append("report has no checks array; required checks %s could not "
                       "be confirmed to execute (R22-1)" % sorted(required_ids))
    return Verdict(len(reasons) == 0, reasons, info)


def valid_invocations(invoked_ids, expected_ids):
    """R23-1: prove the scan INVOKED every registered check function.

    A report's N/A is ambiguous — it means "the check ran and nothing was
    applicable" OR "the check never ran" — so counting non-N/A results, or even
    requiring a fixture's structural subset (``required_ids``), cannot prove the
    whole registry executed. The acceptance independently records each check
    function's actual invocation (wrapping every registered func, so a function
    that legitimately returns N/A / no findings still counts as invoked); this
    verdict then requires EXACTLY the expected ids, once each. A check that was
    skipped (missing id) or called twice (duplicate) is a hard failure. Once every
    function is proven to have run, an N/A in the report is unambiguously "ran and
    nothing applicable", which closes the whole missing-execution class."""
    reasons = []
    # R46-5: validate the RAW invocation container BEFORE any extraction. The
    # child's recorded ``invoked`` must be a JSON ARRAY. Coercing it with ``list(...)``
    # silently turned a tampered dict into its KEYS, a string into its CHARACTERS, and
    # crashed on null — so a malformed invocation container could mask the genuine
    # evidence (or abort the gate) instead of being rejected. A non-list is fatal and
    # treated as empty, so the proof then fails closed on every expected id "never
    # invoked".
    if not isinstance(invoked_ids, list):
        reasons.append("invocation evidence is not a JSON array (got %s); the child's "
                       "recorded invocations must be a list, never a coercible "
                       "object/string/null (R46-5)"
                       % (type(invoked_ids).__name__,))
        invoked = []
    else:
        invoked = list(invoked_ids)
    # R41-1: an invoked id is a check IDENTIFIER and must be a REAL int — never a
    # bool and never a float/string. ``True == 1`` and ``hash(True) == hash(1)``, so
    # a recorded ``true`` would be counted as id 1 below (``counts.get(1)`` finds the
    # value stored under ``True``) and satisfy the invocation proof as if check 1's
    # function had run — exactly the impersonation R40-1 closed for the REPORT's
    # check ids, left open here in the child's INVOCATION evidence. ``1.0`` collides
    # the same way. Reject any non-int (or bool) invoked id outright AND drop it
    # before counting, so a coercible sentinel can neither satisfy the proof nor mask
    # the genuine missing id it displaced (the dropped id then also surfaces as
    # "never invoked"). Verified on real Blender 5.2.3: against a genuine 27-check
    # scan's evidence, replacing invoked id 1 with ``true`` or ``1.0`` certified
    # before this gate and is rejected after.
    bad_types = [i for i in invoked
                 if not (isinstance(i, int) and not isinstance(i, bool))]
    if bad_types:
        reasons.append("invocation evidence lists non-integer check id(s) %r; an "
                       "invoked id must be a real int, never a bool/float/string — a "
                       "coercible value could impersonate a real id (R41-1)"
                       % (bad_types[:8],))
        invoked = [i for i in invoked
                   if isinstance(i, int) and not isinstance(i, bool)]
    expected = sorted(expected_ids)
    counts = {}
    for i in invoked:
        counts[i] = counts.get(i, 0) + 1
    missing = [i for i in expected if counts.get(i, 0) == 0]
    extra = sorted(i for i in counts if i not in set(expected))
    dups = sorted(i for i, n in counts.items() if n > 1)
    info = {"invoked": len(invoked), "unique": len(counts),
            "expected": len(expected)}
    if missing:
        reasons.append("checks never invoked (missing from the scan): %s" % missing)
    if extra:
        reasons.append("unexpected check ids invoked: %s" % extra)
    if dups:
        reasons.append("checks invoked more than once: %s" % dups)
    return Verdict(len(reasons) == 0, reasons, info)


def _finding_cell(x):
    """R42-1: a TYPE- and NULL-preserving canonical token for one finding cell
    ([status, object, message, hint]). The earlier form did ``"" if x is None else
    str(x)``, which (a) collapsed null and the empty string to the same token, so a
    report could swap a genuine null object/hint for "" (or vice versa) and still
    "match" the recorded evidence, and (b) str()-flattened every value, so a numeric
    cell and its string form, or a bool and "True", compared equal. The tag keeps
    null, bool, string, number and anything else DISTINCT, so the findings
    comparison is exact — a type or null substitution no longer passes."""
    if x is None:
        return ("\x00null",)
    if isinstance(x, bool):
        return ("\x00bool", x)
    if isinstance(x, str):
        return ("\x00str", x)
    if isinstance(x, (int, float)):
        return ("\x00num", repr(x))
    return ("\x00other", repr(x))


def _norm_findings(rows):
    """Order-independent, TYPE/NULL-preserving canonical form of a list of
    [status, object, message, hint] rows, for an EXACT comparison of a check's
    recorded findings to the report's (R25-1 / R42-1). A non-list ``rows`` or a
    non-list row is represented as a DISTINCT bad token (never silently coerced to
    an empty list/row), so a report that sends null/garbage where the evidence has
    real rows — or vice versa — can never normalise to a match."""
    if not isinstance(rows, list):
        return [("\x00bad-rows", repr(rows))]
    norm = []
    for row in rows:
        if isinstance(row, list):
            norm.append(tuple(_finding_cell(x) for x in row))
        else:
            norm.append(("\x00bad-row", repr(row)))
    return sorted(norm, key=repr)


def _norm_cache(block):
    """Canonical, comparable form of a ``cache_disk_usage`` block, for anchoring the
    report's inventory to the child's recorded evidence (R36-1). Returns None for a
    non-dict. ``items`` is compared order-independently; the remaining summary fields
    (enumerated, measured, total_bytes, known_subtotal_bytes, unmeasured, error, …)
    are compared exactly via a stable repr. So two inventories match iff they report
    the same caches, the same per-cache byte values (null included), and the same
    honesty summary — a fabricated empty or altered inventory cannot equal the real
    one.

    R37-1: every item is represented in FULL and NONE is discarded. A dict item is
    normalised by its COMPLETE key/value content (order-independent), not just
    object/system/bytes, so an added, dropped or altered field changes the form. A
    NON-dict item (null, a string, any garbage) is preserved as a distinct raw token
    rather than silently skipped — so appending such an item to one inventory makes it
    differ from an evidence block that lacks it, instead of normalising away. The
    earlier form filtered items with ``isinstance(i, dict)``, which let a report append
    a non-dict item after the scan without changing its normalised inventory (the item
    rode into the customer-facing report uncompared). Malformed items are additionally
    rejected outright in certification mode by ``valid_cli_scan`` (R37-1); this
    normaliser's job is only to make sure no item ever vanishes from the comparison."""
    if not isinstance(block, dict):
        return None
    rest = {}
    items_norm = None
    for k, v in block.items():
        if k == "items":
            if isinstance(v, list):
                norm = []
                for i in v:
                    if isinstance(i, dict):
                        # COMPLETE dict content, every key, order-independent.
                        norm.append(("d", tuple(sorted(
                            (str(kk), repr(vv)) for kk, vv in i.items()))))
                    else:
                        # A non-dict item is KEPT, not dropped, so it cannot slip the
                        # comparison; the "x" tag keeps it from colliding with a dict.
                        norm.append(("x", repr(i)))
                items_norm = sorted(norm)
            else:
                items_norm = ("non-list", repr(v))
        else:
            rest[k] = repr(v)
    return (tuple(sorted(rest.items())), tuple(items_norm)
            if isinstance(items_norm, list) else items_norm)


# Severity of a FINDING status, mirroring engine.SEVERITY, for rolling a check's
# findings up to its per-check verdict (worst wins). A check with no findings is
# NOT APPLICABLE. Used to DERIVE the verdicts a truthful report must show from the
# findings the checks actually returned (R26-1).
_FINDING_SEVERITY = {"FAIL": 4, "WARNING": 3, "UNKNOWN": 2, _NA_DISPLAY: 1,
                     "PASS": 0}


def _typed_equal(a, b):
    """R52-1: deep, TYPE-EXACT equality for evidence values: ``1``/``True``/``1.0``/
    ``"1"`` all differ, dict keys are matched by (type, value) so an int key never
    aliases its string or bool twin, float signs are compared (``0.0`` vs ``-0.0``),
    and the ABSENT sentinel equals only itself."""
    if a is _UNSET or b is _UNSET:
        return a is b
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        ka = {(type(k), k): k for k in a}
        kb = {(type(k), k): k for k in b}
        return (set(ka) == set(kb)
                and all(_typed_equal(a[ka[t]], b[kb[t]]) for t in ka))
    if isinstance(a, list):
        return len(a) == len(b) and all(_typed_equal(x, y) for x, y in zip(a, b))
    if isinstance(a, float):
        return repr(a) == repr(b)
    return a == b


def _scene_evidence(env, expected_ids):
    """PHYS-04c: validate the scene-aware record of an envelope-schema-2 child.
    Returns ``(per_scene, reasons)`` with ``per_scene`` = [(name, {id: rows})] in
    scan order. Every scene must have invoked EVERY registered check exactly once
    (the same rule as a one-scene scan, applied per scene) and recorded a findings
    list for every registered id; ids are canonical; rows are [status, object,
    message, hint]."""
    reasons, per = [], []
    lst = env.get("scenes") if isinstance(env, dict) else None
    if not isinstance(lst, list) or not lst:
        return [], ["scene-aware evidence 'scenes' is not a non-empty list (PHYS-04c)"]
    seen = set()
    for i, e in enumerate(lst):
        if not isinstance(e, dict) or set(e) != _SCENE_EV_KEYS:
            reasons.append("scene evidence %d is not a closed {name, invoked, findings} "
                           "object (PHYS-04c)" % i)
            continue
        nm = e["name"]
        if not isinstance(nm, str) or not nm or nm in seen:
            reasons.append("scene evidence %d has a missing/duplicate name %r (PHYS-04c)"
                           % (i, nm))
            continue
        seen.add(nm)
        vi = valid_invocations(e["invoked"], expected_ids)
        reasons.extend("scene %r: %s" % (nm, r) for r in vi.reasons)
        f = e["findings"]
        if not isinstance(f, dict):
            reasons.append("scene %r findings evidence is not an object (PHYS-04c)" % nm)
            continue
        rows = {}
        for k, v in f.items():
            cid = _canonical_int_id(k)
            if cid is None or cid in rows:
                reasons.append("scene %r findings has a non-canonical/duplicate id key "
                               "%r (PHYS-04c)" % (nm, k))
                continue
            if not isinstance(v, list) or not all(isinstance(r, list) and len(r) == 4
                                                  for r in v):
                reasons.append("scene %r findings for id %r are not [status, object, "
                               "message, hint] rows (PHYS-04c)" % (nm, k))
                continue
            rows[cid] = v
        if set(rows) != set(expected_ids):
            reasons.append("scene %r findings evidence ids %s != registry (PHYS-04c)"
                           % (nm, sorted(set(rows) ^ set(expected_ids))[:8]))
        per.append((nm, rows))
    return per, reasons


def _merge_scene_rows(per_scene):
    """The engine's merge_scene_results over recorded per-scene rows: ``{id: [(status,
    object, message, hint, (scenes...))]}``. One scene passes through unchanged; with
    several, identical findings are reported once with every scene they came from,
    and a finding from only SOME scenes gets the "Scene(s) ...: " message prefix."""
    n = len(per_scene)
    out = {}
    if n == 1:
        nm, rows = per_scene[0]
        for cid, rs in rows.items():
            out[cid] = [(r[0], r[1], r[2], r[3], (nm,)) for r in rs]
        return out
    where, order = {}, []
    for nm, rows in per_scene:
        for cid, rs in rows.items():
            out.setdefault(cid, [])
            for r in rs:
                k = (cid, _finding_cell(r[0]), _finding_cell(r[1]), _finding_cell(r[2]),
                     _finding_cell(r[3]))
                if k not in where:
                    where[k] = ([], r)
                    order.append(k)
                if nm not in where[k][0]:
                    where[k][0].append(nm)
    for k in order:
        names, r = where[k]
        msg = r[2]
        if len(names) < n and isinstance(msg, str):
            msg = _scene_label(names) + msg
        out[k[0]].append((r[0], r[1], msg, r[3], tuple(names)))
    return out


def valid_cli_scan_envelope(returncode, text, envelope, expected_ids, **kw):
    """R52-1: certify a CLI scan from ONE authoritative evidence source — the RAW
    envelope the child wrote ({invoked, findings, meta, provenance, cache, schema}).
    Every evidence argument of ``valid_cli_scan`` is taken from that single envelope
    (an absent field reaches the gate as ABSENT, a non-object envelope yields no
    fields) and the envelope itself is supplied, so completeness and consistency are
    enforced by the same gate. The evidence arguments may NOT also be passed here."""
    clash = sorted(set(kw) & {"invoked_ids", "returned_findings", "report_meta",
                              "provenance", "cache_evidence", "evidence_schema",
                              "evidence_envelope"})
    if clash:
        raise TypeError("valid_cli_scan_envelope takes its evidence ONLY from the "
                        "envelope; do not also pass %s (R52-1)" % clash)
    env = envelope if isinstance(envelope, dict) else {}
    return valid_cli_scan(returncode, text, env.get("invoked", _UNSET),
                          env.get("findings", _UNSET), expected_ids,
                          report_meta=env.get("meta", _UNSET),
                          provenance=env.get("provenance", _UNSET),
                          cache_evidence=env.get("cache", _UNSET),
                          evidence_schema=env.get("schema", _UNSET),
                          evidence_envelope=envelope, **kw)


def _derived_status(rows):
    """The per-check status the engine assigns from a check's findings: the worst
    finding status by severity, or NOT APPLICABLE when it returned none (mirrors
    engine.check_status)."""
    if not rows:
        return _NA_DISPLAY
    return max((("" if r[0] is None else str(r[0])) for r in rows if r),
               key=lambda s: _FINDING_SEVERITY.get(s, -1))


def _derived_overall(statuses):
    """The engine's overall verdict: the worst that actually occurred among the
    checks (NOT APPLICABLE / PASS -> PASS), mirroring build_json_report."""
    if "FAIL" in statuses:
        return "FAIL"
    if "WARNING" in statuses:
        return "WARNING"
    if "UNKNOWN" in statuses:
        return "UNKNOWN"
    return "PASS"


def valid_cli_scan(returncode, text, invoked_ids, returned_findings, expected_ids,
                   allowed_codes=(0,), child_stderr="", declared_code=_UNSET,
                   required_ids=None, report_meta=_UNSET, require_meta=False,
                   provenance=_UNSET, expected_blender=None, expected_file=None,
                   require_provenance=False, require_cache_verified=False,
                   cache_evidence=_UNSET, evidence_schema=_UNSET,
                   require_evidence_schema=False, evidence_envelope=_UNSET,
                   report_schema=_UNSET, scene_evidence=False):
    """R24-1 / R25-1: certify a CLI scan from the SAME child's report AND that
    child's OWN recorded execution evidence — never from a second, independent
    scan.

    Combines, about the one child being certified:
      * ``valid_cli_report`` — the report is a complete, valid, EXECUTED, crash-free
        Failsafe report and the real exit code is an accepted verdict (R20/R21/R22).
      * ``valid_invocations`` — THAT child invoked every registered check function
        exactly once (``invoked_ids`` are the ids the child recorded as it ran), so
        a scan that skipped checks is rejected even though the report still lists
        all 27 registry entries (R24-1).
      * result-faithfulness (R25-1) — ``returned_findings`` maps EVERY expected
        check id to the exact findings that check RETURNED inside the child, each a
        ``[status, object, message, hint]`` row. The report is only certified if
        (a) there is a recorded entry for every expected id — missing evidence is a
        hard failure, not silently skipped — AND (b) for every id the report's
        findings match those recorded rows EXACTLY (status + content, order-
        independent). So a report that dropped findings, or swapped a genuine
        UNKNOWN/FAIL for a PASS while keeping the count, is rejected — counts alone
        never proved the report tells the truth about the findings.
      * verdict-consistency (R26-1) — the report's own verdicts must agree with
        those findings: each check's top-level ``status`` must equal the worst
        finding it returned (NOT APPLICABLE when none), the ``summary`` must hold
        the exact per-status distribution, and ``overall`` must be the worst
        verdict that occurred. All are derived from the recorded findings with the
        engine's severity rules, so a report that keeps real UNKNOWN/WARNING/FAIL
        findings yet declares a rosier status, summary or overall is rejected.
      * report integrity (R27-1) — when ``report_meta`` (the registry's canonical
        {id: {display, name, group}}, recorded by the child) is given, each
        check's customer-facing ``display`` must match ``display_name(meta,
        status)`` and its name/group must match the registry, so an UNKNOWN check
        cannot show reassuring PASS-style wording and no check can be relabelled.
        Also: check ids are unique and exactly the registry set, ``schema`` is the
        known value, and ``summary`` carries no unexpected buckets.
      * metadata completeness (R28-1) — with ``require_meta`` (certification mode)
        the canonical metadata must be COMPLETE: a recorded {display,name,group}
        for every registered id and those fields present on every report check,
        so the display check can never fail open when the evidence omits metadata.
      * provenance (R28-2 / R29-1) — when ``provenance`` (the child's actual
        {blender, file}) and/or ``expected_blender`` / ``expected_file`` are
        given, the report's ``blender`` and ``file`` must match what the child
        really ran and the intended fixture, so a report cannot claim it scanned
        a different version or .blend. With ``require_provenance`` (certification
        mode) the child's provenance must be PRESENT and COMPLETE — absent
        provenance is a hard failure, never a skipped check — and the scanned
        file is matched to the intended fixture by FILE IDENTITY (same inode /
        canonical path), not by basename, so a different file that merely shares
        the fixture's name (``/evil/win fixture.blend`` vs the real
        ``/good/win fixture.blend``) is rejected.
      * cache anchoring (R36-1) — with ``require_cache_verified`` the report's
        ``cache_disk_usage`` must EQUAL ``cache_evidence``, the inventory the child
        recorded independently inside the same scan (``report.cache_usage_evidence()``,
        captured before serialization). The internal-consistency checks below prove
        the block is self-consistent but not that it reflects the caches actually
        enumerated; the anchor closes that gap, so a report whose inventory was swapped
        for an internally-consistent but fabricated one (e.g. an empty ``items: []``
        with ``total_bytes: 0``) after the scan is rejected, while a legitimate zero/
        unknown/partial inventory matches its evidence and certifies. Absent cache
        evidence in certification mode is a hard failure, never a skipped check.
      * cache item validity (R37-1) — with ``require_cache_verified`` EVERY enumerated
        item must be a well-formed dict (string ``object``, string ``system``, and a
        ``bytes`` that is an integer or null). A non-dict item, or a dict with a
        missing/wrong-typed field, is rejected outright rather than silently skipped —
        earlier code filtered items with ``isinstance(i, dict)`` in both the anchor
        normaliser and the consistency sums, so a report could append a null/string/
        garbage item after the scan without changing its totals, null count or
        normalised inventory, carrying a malformed entry into the customer-facing
        report uncompared. The anchor now keeps every item (``_norm_cache`` represents
        non-dict entries as distinct tokens and dict entries by complete content), and
        this explicit per-item validity gate fails any malformed entry even when the
        evidence happens to carry the same one.
      * cache inventory shape (R38-1) — with ``require_cache_verified`` a certified,
        successfully-enumerated inventory must present ``items`` as an EXPLICIT list
        ([] for a genuinely cache-free scene) and state a boolean ``measured`` and a
        non-negative integer ``unmeasured``. The earlier ``cdu.get("items") or []``
        coerced a missing/null/{}/"" items field to an empty list, so the per-item
        validity gate ran zero times and (because ``_norm_cache`` normalises a
        non-list items identically in report and evidence) a report+evidence pair
        both carrying the same malformed items also passed the anchor — on a
        cache-free/fully-measured scene that certified a malformed inventory with no
        objection. The shape is now validated independently of the anchor, so a
        non-list items, a null/garbled summary field, or a NEGATIVE per-item byte
        count fails certification even when report and evidence match.
      * cache honesty (R28-2 / R29-2 / R30-1) — ``cache_disk_usage`` totals must add
        up, AND with ``require_cache_verified`` (certification mode) the cache
        INVENTORY enumeration must have succeeded (``enumerated`` True — a failure
        reports ``enumerated: false`` with a null total, never a fabricated ``0``,
        R29-2). Size honesty is enforced on the TOTAL: a NON-NULL ``total_bytes``
        claims a verified complete figure, so it must equal the sum of the item
        byte counts, carry a ``measured: True`` attestation, and have NO unmeasured
        caches behind it — a populated cache whose size could not be read can never
        launder its unknown size into a confident number or a verified ``0``
        (R30-1). A NULL ``total_bytes`` paired with ``measured: False`` is an honest
        "some cache sizes could not be read" and is accepted (the informational
        cache size need not be knowable for the correctness scan to certify); only a
        null total dishonestly paired with ``measured: True`` is rejected. The
        ``measured``/``unmeasured`` summary fields must also AGREE with the actual
        items: ``measured: True`` with any null-byte item, or an ``unmeasured``
        count that disagrees with the number of null-byte items, is a contradictory
        report and is rejected (R31-2) — the companion at the gate to the
        cache_inspect fix that stops a partial size measurement from surfacing as a
        numeric item in the first place (R31-1).

    The invocation ids and returned findings MUST come from inside the same child
    process that wrote ``text`` (a recorder wrapped around each registered check
    function before the child ran the CLI), so this proves what happened in the
    certified scan, not a parallel one."""
    # R52-1: the evidence arguments EXACTLY as the caller supplied them (before any
    # container classification rebinds them), for the envelope consistency check.
    _supplied = {"invoked": invoked_ids, "findings": returned_findings,
                 "meta": report_meta, "provenance": provenance,
                 "cache": cache_evidence, "schema": evidence_schema}
    v = valid_cli_report(returncode, text, allowed_codes=allowed_codes,
                         child_stderr=child_stderr, declared_code=declared_code,
                         required_ids=required_ids)
    reasons = list(v.reasons)
    info = dict(v.info)
    # R47-6: validate the evidence ENVELOPE's own schema declaration. The child writes
    # its recorded evidence as a sidecar envelope {invoked, findings, meta, provenance,
    # cache, schema}; nothing previously checked the envelope ``schema`` field, so
    # changing it from 1 to false — or deleting it — left the extracted certification
    # evidence unchanged and still certified. In certification mode the envelope must
    # declare the KNOWN version as the integer 1 (bool/float/string/missing rejected),
    # the same discipline the report's own ``schema`` gets. R49-3: a SUPPLIED schema is
    # validated even outside certification mode (absent and malformed are distinct).
    if require_evidence_schema or evidence_schema is not _UNSET:
        if not (_is_int(evidence_schema) and evidence_schema in (1, 2)):
            reasons.append("evidence envelope schema is not the integer 1 or 2 "
                           "(schema=%s); the recorded-evidence envelope must declare a "
                           "known version, so a tampered/absent schema cannot certify "
                           "(R47-6%s)"
                           % ("ABSENT" if evidence_schema is _UNSET
                              else repr(evidence_schema),
                              "/R49-3" if evidence_schema is None else ""))
    _v2ev = _is_int(evidence_schema) and evidence_schema == 2
    if scene_evidence and not _v2ev:
        reasons.append("certification requires scene-aware evidence (envelope schema "
                       "2); got schema %r (PHYS-04c)"
                       % (None if evidence_schema is _UNSET else evidence_schema,))
    _per_scene = None
    if _v2ev:
        # PHYS-04c: invocations are proven PER SCENE (every check exactly once in
        # each scanned scene), and the flat ``invoked`` record must be exactly those
        # per-scene lists concatenated in scan order.
        _per_scene, _sr = _scene_evidence(evidence_envelope, expected_ids)
        reasons.extend(_sr)
        _cat = []
        for _e in (evidence_envelope.get("scenes") if isinstance(evidence_envelope, dict)
                   and isinstance(evidence_envelope.get("scenes"), list) else []):
            if isinstance(_e, dict) and isinstance(_e.get("invoked"), list):
                _cat.extend(_e["invoked"])
        if not (isinstance(invoked_ids, list) and _typed_equal(invoked_ids, _cat)):
            reasons.append("flat invocation evidence is not the per-scene invocations "
                           "in scan order (PHYS-04c)")
        info["invoked"] = len(_cat)
        info["invoked_unique"] = len(set(x for x in _cat if _is_int(x)))
    if not _v2ev or len(_per_scene or []) <= 1:
        # One scene (or schema-1 evidence): the flat record itself must prove every
        # check ran exactly once — the original R23/R41/R46 rules, unchanged.
        vinv = valid_invocations(invoked_ids, expected_ids)
        info["invoked"] = vinv.info.get("invoked")
        info["invoked_unique"] = vinv.info.get("unique")
        reasons.extend(vinv.reasons)
    expected = sorted(expected_ids)
    # R44-4 / R49-3: every evidence container goes through the ONE optional-declaration
    # classifier. returned_findings is REQUIRED (positional): absent or null is missing
    # evidence, never a skipped check. report_meta / provenance / cache_evidence are
    # OPTIONAL: ABSENT means "not supplied"; a SUPPLIED value — an explicit null
    # included — must be a JSON object. A JSON ARRAY OF [key, value] PAIRS would pass
    # through ``dict(...)`` and impersonate an evidence map, so the RAW container type
    # is validated before any iteration; a malformed container is treated as empty,
    # which then fails closed on missing evidence.
    _rf_state, returned_findings = _container_decl(
        "returned-findings evidence", returned_findings, dict, reasons, "R44-4")
    if _rf_state == "absent":
        reasons.append("returned-findings evidence was not supplied; the per-check "
                       "findings evidence is required (R25-1/R49-3)")
    returned_findings = returned_findings or {}
    _rm_state, report_meta = _container_decl(
        "report_meta evidence", report_meta, dict, reasons, "R44-4")
    if _rm_state == "malformed":
        report_meta = {}
    _pv_state, provenance = _container_decl(
        "child provenance evidence", provenance, dict, reasons, "R29-1")
    _ce_state, cache_evidence = _container_decl(
        "child cache-inventory evidence", cache_evidence, dict, reasons, "R36-1")
    # R51-1: closed key sets on the EVIDENCE side too. The raw evidence ENVELOPE (when
    # the caller supplies it — the acceptance always does) may carry only the recorder's
    # six fields, and a supplied provenance only {blender, file}: an extra key such as
    # "tampered": true or "blender_hash": null is a schema-foreign field and is rejected,
    # never ignored. (Per-check meta entries are checked where meta is read, below.)
    _env_state, _env = _container_decl(
        "evidence envelope", evidence_envelope, dict, reasons, "R51-1")
    if _env_state == "ok":
        _ekeys = _ENVELOPE_KEYS_V2 if _v2ev else _ENVELOPE_KEYS
        _env_extra = sorted(map(str, (k for k in _env if k not in _ekeys)))
        if _env_extra:
            reasons.append("evidence envelope carries key(s) %s outside the recorder "
                           "schema %s (R51-1)" % (_env_extra, sorted(_ekeys)))
        # R52-1: a SUPPLIED envelope is the ONE authoritative evidence record, so it
        # must be COMPLETE (all six recorder fields) and every evidence argument the
        # caller passed separately must be TYPE-EXACTLY the envelope's own field — an
        # omitted argument beside a present field, or a differing value (e.g. envelope
        # schema false while evidence_schema=1), is an inconsistent evidence record.
        # R51-1 checked only for EXTRA keys, so an envelope of {} or one whose fields
        # disagreed with the arguments actually used was accepted.
        _env_missing = sorted(k for k in _ekeys if k not in _env)
        if _env_missing:
            reasons.append("evidence envelope is INCOMPLETE: missing recorder field(s) "
                           "%s; a supplied envelope must carry all of %s (R52-1)"
                           % (_env_missing, sorted(_ekeys)))
        _env_disagree = sorted(
            k for k in _ENVELOPE_KEYS
            if k in _env and not _typed_equal(_env[k], _supplied[k]))
        if _env_disagree:
            reasons.append("evidence envelope field(s) %s disagree with the evidence "
                           "arguments the gate was given (omitted or a different, "
                           "type-exact value); the envelope is the one authoritative "
                           "evidence record (R52-1)" % (_env_disagree,))
    if _pv_state == "ok":
        _pv_extra = sorted(map(str, (k for k in provenance
                                     if k not in _PROVENANCE_KEYS)))
        if _pv_extra:
            reasons.append("child provenance evidence carries key(s) %s outside "
                           "%s (R51-1)" % (_pv_extra, sorted(_PROVENANCE_KEYS)))
    # R42-2: normalise the recorded findings evidence with CANONICAL id keys only.
    # The earlier ``int(k)`` accepted aliases ("01", " 1 ", "+1") that resolved to a
    # real id and let two distinct keys collide on one id (the second silently
    # overwriting the first). Require a canonical id and reject aliases AND
    # collisions outright.
    ev = {}
    _ev_seen = {}
    for k, rows in (returned_findings or {}).items():
        cid = _canonical_int_id(k)
        if cid is None:
            reasons.append("returned-findings evidence has a non-canonical check id "
                           "key %r; an id key must be a real int or its exact "
                           "canonical decimal string — never an alias such as "
                           "'01'/' 1 '/'+1', a float or a bool (R42-2)" % (k,))
            continue
        if cid in _ev_seen:
            reasons.append("returned-findings evidence has colliding check id keys "
                           "%r and %r both resolving to id %d (R42-2)"
                           % (_ev_seen[cid], k, cid))
            continue
        _ev_seen[cid] = k
        ev[cid] = rows
    try:
        jd = _loads_strict(text)  # R45-3: reject duplicate keys
        checks = jd.get("checks") if isinstance(jd, dict) else None
    except Exception:
        checks = None
    # R43-2: the returned-findings evidence key set must be EXACTLY the registry —
    # an EXTRA canonical key (e.g. "28" alongside 1..27) is no longer silently
    # ignored by the ``for cid in expected`` matching loop. (Missing ids are caught
    # as ``missing_ev`` below.)
    _extra_ev = sorted(set(ev) - set(expected))
    if _extra_ev:
        reasons.append("returned-findings evidence has unexpected check id(s) %s not "
                       "in the registry; the evidence key set must be EXACTLY the "
                       "registry, no extras (R43-2)" % _extra_ev)
    if isinstance(checks, list):
        # R43-1: validate the report's finding SHAPE and TYPES independently of the
        # evidence match. The earlier extraction with ``f.get(...)`` returned None
        # whether a field was null OR absent, so deleting a finding's "hint" (whose
        # recorded value was null) still matched; and a RAW ARRAY
        # ["WARNING",null,"x",null] carried through ``rep_find`` unchanged and
        # impersonated a proper finding dict. The production schema (report.py
        # build_json_report) emits every finding as a dict with EXACTLY
        # {status, object, message, hint}: status a known string, object/hint a
        # string or null, message a string. Require that outright — a non-list
        # findings field, a non-dict finding, a wrong key set, or a wrong-typed field
        # is REJECTED, so a malformed finding cannot certify even when the (equally
        # malformed) evidence happens to match it.
        _bad_shape = []
        for c in checks:
            if not isinstance(c, dict):
                continue
            _cid = c.get("id")
            _rf = c.get("findings")
            if not isinstance(_rf, list):
                _bad_shape.append((_cid, "findings is not a list: %r" % (_rf,)))
                continue
            for _f in _rf:
                if not isinstance(_f, dict):
                    _bad_shape.append((_cid, "finding is not an object: %r" % (_f,)))
                    continue
                _fk = _FINDING_KEYS_V2 if _report_schema(jd) == 2 else _FINDING_KEYS_V1
                if set(_f) != _fk:
                    _bad_shape.append((_cid, "finding keys %s != %s"
                                       % (sorted(_f), sorted(_fk))))
                    continue
                if not (isinstance(_f.get("status"), str)
                        and _f.get("status") in _FINDING_SEVERITY):
                    _bad_shape.append((_cid, "bad status %r" % (_f.get("status"),)))
                if not (_f.get("object") is None or isinstance(_f.get("object"), str)):
                    _bad_shape.append((_cid, "bad object %r" % (_f.get("object"),)))
                if not isinstance(_f.get("message"), str):
                    _bad_shape.append((_cid, "bad message %r" % (_f.get("message"),)))
                if not (_f.get("hint") is None or isinstance(_f.get("hint"), str)):
                    _bad_shape.append((_cid, "bad hint %r" % (_f.get("hint"),)))
        if _bad_shape:
            reasons.append("report finding(s) have an invalid shape/type, independent "
                           "of evidence matching: %s (R43-1)" % (_bad_shape[:6],))
        # R42-1: preserve the report's RAW findings per id — do NOT coerce a
        # null/missing findings field to []. A dict finding becomes a
        # [status, object, message, hint] row; anything else (a non-list findings
        # field, or a non-dict finding) is kept raw so _norm_findings flags it as a
        # distinct bad token rather than normalising it to an empty list that could
        # match honest-empty evidence.
        rep_find = {}
        for c in checks:
            if isinstance(c, dict):
                rf = c.get("findings")
                if isinstance(rf, list):
                    rep_find[c.get("id")] = [
                        [f.get("status"), f.get("object"), f.get("message"),
                         f.get("hint")] if isinstance(f, dict) else f
                        for f in rf]
                else:
                    rep_find[c.get("id")] = rf  # non-list -> _norm_findings flags it
        # R25-1 (A): complete per-id evidence — a recorded return for EVERY check.
        missing_ev = [i for i in expected if i not in ev]
        info["evidence_missing"] = missing_ev
        if missing_ev:
            reasons.append("incomplete result evidence: no recorded findings for "
                           "checks %s, so the report cannot be proven to reflect "
                           "them (R25-1)" % missing_ev)
        # R25-1 (B): exact findings match (status + content), not merely counts.
        mismatched = []
        for cid in expected:
            if cid in ev and _norm_findings(ev[cid]) != _norm_findings(rep_find.get(cid, [])):
                mismatched.append(cid)
        info["findings_mismatch"] = mismatched
        if mismatched:
            reasons.append("report findings disagree with what the checks returned "
                           "inside the scan for %s (results altered or suppressed) "
                           "(R25-1)" % mismatched)
        # PHYS-04c: bind scene attribution to the scene-aware evidence. The flat
        # findings evidence must be exactly the engine merge of the per-scene record;
        # the report's scan_scope must name exactly the recorded scenes, in order; and
        # every report finding's (status, object, message, hint, scenes) must match
        # that merge — so a dropped scene, a finding moved between scenes, or a
        # stripped/forged prefix cannot certify.
        if _per_scene:
            _mg = _merge_scene_rows(_per_scene)
            _flat_bad = [cid for cid in expected
                         if _norm_findings([list(r[:4]) for r in _mg.get(cid, [])])
                         != _norm_findings(ev.get(cid, []))]
            if _flat_bad:
                reasons.append("flat findings evidence is not the engine merge of the "
                               "per-scene record for %s (PHYS-04c)" % _flat_bad[:8])
            _ev_names = [n for n, _r in _per_scene]
            _scope = jd.get("scan_scope") if isinstance(jd, dict) else None
            _rep_names = ([e.get("name") for e in _scope.get("scenes", [])
                           if isinstance(e, dict)]
                          if isinstance(_scope, dict)
                          and isinstance(_scope.get("scenes"), list) else None)
            if _report_schema(jd) == 2:
                if _rep_names != _ev_names:
                    reasons.append("report scan_scope scenes %r != the scenes the "
                                   "checks actually ran in %r (PHYS-04c)"
                                   % (_rep_names, _ev_names))
                _scene_bad = []
                for c in checks:
                    if not isinstance(c, dict) or not isinstance(c.get("findings"), list):
                        continue
                    cid = c.get("id")
                    got = sorted((repr(tuple(_finding_cell(f.get(k)) for k in
                                             ("status", "object", "message", "hint")))
                                  + repr(tuple(f.get("scenes") or ())))
                                 for f in c["findings"] if isinstance(f, dict))
                    want = sorted(repr(tuple(_finding_cell(x) for x in r[:4]))
                                  + repr(tuple(r[4])) for r in _mg.get(cid, []))
                    if got != want:
                        _scene_bad.append(cid)
                info["scene_mismatch"] = _scene_bad
                if _scene_bad:
                    reasons.append("report scene attribution disagrees with the "
                                   "scene-aware evidence for %s (PHYS-04c)"
                                   % _scene_bad[:8])
        # R26-1: the report's own VERDICTS must agree with its findings. Derive
        # each check's status, the summary distribution and the overall verdict
        # from the child's recorded findings (ground truth) using the engine's
        # severity rules, and require the report to match — so a report that keeps
        # real UNKNOWN/WARNING/FAIL findings but declares a rosier per-check
        # status, summary count or overall verdict is rejected. Only meaningful
        # with complete evidence (otherwise already rejected above).
        if not missing_ev:
            derived = {cid: _derived_status(ev.get(cid) or []) for cid in expected}
            rep_status = {c.get("id"): c.get("status") for c in checks
                          if isinstance(c, dict)}
            st_bad = [(cid, rep_status.get(cid), derived[cid]) for cid in expected
                      if rep_status.get(cid) != derived[cid]]
            info["status_mismatch"] = [b[0] for b in st_bad]
            if st_bad:
                reasons.append("report per-check status disagrees with the findings "
                               "(id,reported,derived)=%s (R26-1)" % st_bad[:8])
            exp_summary = {"FAIL": 0, "WARNING": 0, "UNKNOWN": 0, "PASS": 0,
                           _NA_DISPLAY: 0}
            for cid in expected:
                exp_summary[derived[cid]] = exp_summary.get(derived[cid], 0) + 1
            rep_summary = jd.get("summary") if isinstance(jd.get("summary"), dict) else {}
            # R40-1: the summary's five buckets are COUNTS. The earlier
            # ``int(rep_summary.get(k, 0))`` coerced a bool/float/string to a matching
            # integer AND defaulted a MISSING bucket to 0, so a garbled or absent
            # bucket that happened to equal the derived count certified. Require
            # EXACTLY the five expected buckets, each a real non-negative int (never a
            # bool/float/string), compared to the findings-derived counts WITHOUT
            # coercion. build_json_report always emits all five as ints, so this
            # rejects only a malformed summary, never an honest one.
            if set(rep_summary) != set(exp_summary):
                reasons.append("report summary buckets %s are not EXACTLY the five "
                               "required %s (R40-1)"
                               % (sorted(map(str, rep_summary)),
                                  sorted(map(str, exp_summary))))
            summ_bad = {}
            for k, want in exp_summary.items():
                got = rep_summary.get(k, _UNSET)
                if not _nonneg_int(got):
                    summ_bad[k] = ("missing" if got is _UNSET else got, want)
                elif got != want:
                    summ_bad[k] = (got, want)
            if summ_bad:
                reasons.append("report summary distribution is malformed or disagrees "
                               "with the findings (bucket: reported,derived)=%s "
                               "(R26-1/R40-1)" % summ_bad)
            exp_overall = _derived_overall([derived[cid] for cid in expected])
            info["overall_expected"] = exp_overall
            if jd.get("overall") != exp_overall:
                reasons.append("report overall=%r disagrees with the findings-"
                               "derived verdict %r (R26-1)"
                               % (jd.get("overall"), exp_overall))
            # R27-1: the customer-facing display and per-check metadata must match
            # the registry, and the report's shape must be well-formed. So a check
            # with a real UNKNOWN/FAIL cannot show reassuring PASS-style wording,
            # no check can be relabelled, and no duplicate/extra id or summary key
            # can smuggle a different story past the machine-verdict checks.
            ids_seen = [c.get("id") for c in checks if isinstance(c, dict)]
            # R40-1: every check id must be a REAL int — not a bool, float or string.
            # ``True == 1`` and ``hash(True) == hash(1)``, so a check carrying
            # ``"id": true`` satisfied BOTH the set-equality below AND the per-id dict
            # lookups (status/findings) as if it were integer id 1; a float/string id
            # could likewise slip the set comparison. Reject any non-int (or bool) id
            # outright, so JSON ``true`` can never impersonate id 1.
            bad_id_types = [c.get("id") for c in checks if isinstance(c, dict)
                            and not (isinstance(c.get("id"), int)
                                     and not isinstance(c.get("id"), bool))]
            if bad_id_types:
                reasons.append("report has non-integer check id(s) %r; an id must be "
                               "a real int, never a bool/float/string (R40-1)"
                               % (bad_id_types[:8],))
            dups = sorted((i for i in set(ids_seen) if ids_seen.count(i) > 1),
                          key=repr)
            if dups:
                reasons.append("report has duplicate check ids %s (R27-1)" % dups)
            if set(ids_seen) != set(expected):
                reasons.append("report check ids %s != registry %s (R27-1)"
                               % (sorted(set(ids_seen), key=repr), expected))
            # R40-1: schema must be the ACTUAL integer 1 — not True (``True == 1``, so
            # the old ``schema != 1`` accepted JSON ``true``), and not "1" or 1.0.
            _schema = jd.get("schema")
            if not (isinstance(_schema, int) and not isinstance(_schema, bool)
                    and _schema in (1, 2)):
                reasons.append("report schema=%r is not the integer 1 or 2 "
                               "(R27-1/R40-1/PHYS-04d)" % (_schema,))
            elif report_schema is not _UNSET and _schema != report_schema:
                reasons.append("report schema=%r but the certification run requires "
                               "schema %r; a downgraded report would shed its scene "
                               "attribution (PHYS-04d)" % (_schema, report_schema))
            # R28-1: in certification mode (``require_meta``) the canonical
            # metadata must be COMPLETE — a recorded {display,name,group} for every
            # registered id AND those fields present on every report check — so the
            # display check can never silently switch off when the evidence omits
            # metadata. Outside certification mode the check only runs on the ids
            # that WERE recorded.
            if require_meta or report_meta:
                # R42-2: canonical id keys only, no aliases or collisions (same rule
                # as the findings evidence). The earlier ``int(k)`` let "01"/" 1 "
                # alias to id 1 and let a colliding key overwrite another's meta.
                rm = {}
                _rm_seen = {}
                for k, val in (report_meta or {}).items():
                    cid = _canonical_int_id(k)
                    if cid is None:
                        if require_meta:
                            reasons.append("report_meta has a non-canonical check id "
                                           "key %r; an id key must be a real int or "
                                           "its exact canonical decimal string (R42-2)"
                                           % (k,))
                        continue
                    if cid in _rm_seen:
                        if require_meta:
                            reasons.append("report_meta has colliding check id keys "
                                           "%r and %r both resolving to id %d (R42-2)"
                                           % (_rm_seen[cid], k, cid))
                        continue
                    _rm_seen[cid] = k
                    rm[cid] = val
                # R43-2: in certification mode the report_meta key set must be
                # EXACTLY the registry — an extra canonical key (e.g. "28") is
                # rejected, not ignored.
                if require_meta:
                    _extra_rm = sorted(set(rm) - set(expected))
                    if _extra_rm:
                        reasons.append("report_meta has unexpected check id(s) %s not "
                                       "in the registry; the metadata key set must be "
                                       "EXACTLY the registry (R43-2)" % _extra_rm)
                rep_by_id = {c.get("id"): c for c in checks if isinstance(c, dict)}
                meta_bad = []
                for cid in expected:
                    want = rm.get(cid)
                    c = rep_by_id.get(cid, {})
                    if not isinstance(want, dict):
                        if require_meta:
                            meta_bad.append((cid, "no canonical meta"))
                        continue
                    # R51-1: a recorded meta entry may carry only display/name/group.
                    _me_extra = sorted(map(str, (k for k in want
                                                 if k not in _META_KEYS)))
                    if _me_extra:
                        meta_bad.append((cid, "schema-foreign meta key(s) %s (R51-1)"
                                         % (_me_extra,)))
                    if require_meta and any(want.get(f) is None
                                            for f in ("display", "name", "group")):
                        meta_bad.append((cid, "incomplete canonical meta"))
                    # R44-5: display/name/group are TEXT — require STRING values
                    # independently, on both the recorded meta AND the report, so a
                    # NUMERIC value matching in both (e.g. display=123 == 123) cannot
                    # certify. The registry (engine) only ever emits strings here.
                    if require_meta:
                        for _mf in ("display", "name", "group"):
                            if not isinstance(want.get(_mf), str):
                                meta_bad.append((cid, "non-string canonical %s %r"
                                                 % (_mf, want.get(_mf))))
                            if not isinstance(c.get(_mf), str):
                                meta_bad.append((cid, "non-string report %s %r"
                                                 % (_mf, c.get(_mf))))
                    if c.get("display") != want.get("display"):
                        meta_bad.append((cid, "display"))
                    if (require_meta or "name" in c) and c.get("name") != want.get("name"):
                        meta_bad.append((cid, "name"))
                    if (require_meta or "group" in c) and c.get("group") != want.get("group"):
                        meta_bad.append((cid, "group"))
                info["meta_mismatch"] = meta_bad[:12]
                if meta_bad:
                    _nonstr = any("non-string" in b[1] for b in meta_bad)
                    reasons.append("report display/name/group is missing, non-string "
                                   "or disagrees with the registry %s (R27-1/R28-1%s)"
                                   % (meta_bad[:8], "/R44-5" if _nonstr else ""))
        # R28-2 / R29-1: report provenance — the report must not claim a different
        # Blender version or .blend file than the child actually ran. ``provenance``
        # is the child's OWN recorded {blender, file}; ``expected_*`` are what the
        # acceptance intended to scan. In certification mode (``require_provenance``)
        # provenance must be present and complete, and the scanned file is matched
        # to the fixture by FILE IDENTITY, not basename.
        rep_bl = jd.get("blender")
        rep_file = jd.get("file")
        prov = provenance or {}
        pv_bl = prov.get("blender")
        pv_file = prov.get("file")
        if require_provenance:
            if provenance is None or not pv_bl or not pv_file:
                reasons.append("child provenance absent or incomplete; cannot "
                               "certify which Blender/file actually ran (R29-1)")
            if expected_blender is None or expected_file is None:
                reasons.append("certification requires an expected blender and "
                               "fixture to anchor provenance against (R29-1)")
        if (provenance is not None or expected_blender is not None
                or expected_file is not None or require_provenance):
            if pv_bl is not None and rep_bl != pv_bl:
                reasons.append("report blender=%r != the child's actual %r (R28-2)"
                               % (rep_bl, pv_bl))
            if expected_blender is not None and rep_bl != expected_blender:
                reasons.append("report blender=%r != expected %r (R28-2)"
                               % (rep_bl, expected_blender))
            if provenance is not None and rep_file != pv_file:
                reasons.append("report file=%r != the child's actual %r (R28-2)"
                               % (rep_file, pv_file))
            if expected_file is not None:
                # Identity, not basename (R29-1): the file the child really opened
                # must be the SAME file as the intended fixture. A different file
                # that merely shares the basename is rejected.
                actual = pv_file if pv_file is not None else rep_file
                if not actual:
                    reasons.append("no scanned-file path to verify against the "
                                   "intended fixture %r (R29-1)" % expected_file)
                elif not _same_file(actual, expected_file):
                    reasons.append("child scanned %r, not the intended fixture %r "
                                   "(a matching basename is not enough) (R29-1)"
                                   % (actual, expected_file))
        # Cache honesty (R28-2 / R29-2): totals must add up, and a certified report
        # must prove the figure was actually measured (``enumerated`` True). A
        # could-not-enumerate reports ``enumerated: false`` with a null total; it is
        # never certified as a verified zero.
        cdu = jd.get("cache_disk_usage")
        # R36-1: ANCHOR the inventory to evidence recorded INSIDE the child scan. The
        # internal-consistency checks below prove cache_disk_usage is self-consistent,
        # but NOT that it reflects the caches actually enumerated — a report could swap
        # its real inventory for an internally-consistent but fabricated one (e.g.
        # enumerated/measured true, total 0, items []) after the scan and pass. Unlike
        # findings/metadata/provenance, the cache inventory had no recorded evidence to
        # match. In certification mode the report's cache_disk_usage must now EQUAL the
        # inventory the child recorded independently (report.cache_usage_evidence(),
        # same enumeration the report used, captured before serialization), so a
        # post-scan swap of only cache_disk_usage is caught. Legitimate zero/unknown/
        # partial inventories match their evidence and still certify.
        if require_cache_verified:
            if cache_evidence is None:
                reasons.append("no child-recorded cache inventory to anchor "
                               "cache_disk_usage against; a certified report's cache "
                               "figures must be proven against evidence captured "
                               "inside the scan, not merely internally consistent "
                               "(R36-1)")
            else:
                anchored = (_norm_cache(cdu) == _norm_cache(cache_evidence))
                info["cache_anchored"] = anchored
                if not anchored:
                    reasons.append("report cache_disk_usage disagrees with the cache "
                                   "inventory recorded inside the child scan — the "
                                   "enumeration or sizes were altered or fabricated "
                                   "after the scan (R36-1)")
        if isinstance(cdu, dict):
            enumerated = cdu.get("enumerated")
            measured = cdu.get("measured")
            if require_cache_verified and enumerated is not True:
                reasons.append("cache_disk_usage not verified (enumerated=%r); a "
                               "failed/absent enumeration cannot certify as a zero "
                               "(R29-2)" % (enumerated,))
            # R42-3 / R43-3: a SUCCESSFUL enumeration (enumerated=True) must not carry
            # an ``error`` field AT ALL — the production success schema omits it
            # entirely (report.py sets ``error`` only on the enumerated=false failure
            # path). The earlier ``cdu.get("error")`` only rejected a TRUTHY error, so
            # a falsy one (null, false, 0, "", []) slipped through, even matched in the
            # evidence. Reject the KEY's PRESENCE, whatever its value — independent of
            # the anchor.
            if require_cache_verified and enumerated is True and "error" in cdu:
                reasons.append("cache_disk_usage claims a successful enumeration "
                               "(enumerated=True) yet carries an 'error' key "
                               "(error=%r); the production success schema omits it "
                               "entirely, so its mere presence is rejected (R42-3/R43-3)"
                               % (cdu.get("error"),))
            if enumerated is not False:
                # R38-1: ``items`` MUST be an EXPLICIT list. The earlier
                # ``cdu.get("items") or []`` coerced a missing, null, {} or ""
                # items field to an empty list, so the per-item validity loop
                # (R37-1) ran zero times and the measured/null sums read as a
                # clean zero. Worse, _norm_cache normalises a non-list items the
                # SAME way in the report and in the evidence, so a report+evidence
                # pair both carrying the same malformed items also passed the
                # R36-1 anchor — the schema hole and the anchor cancelled out, and
                # on a cache-free/fully-measured scene (unmeasured 0) the malformed
                # inventory certified with ZERO cache objections. Validate the
                # SHAPE here, INDEPENDENTLY of the anchor: a certified inventory
                # lists its items as an array — [] for a genuinely cache-free
                # scene — never null, missing, an object or a string. (Non-cert
                # callers keep the defensive [] so the sums below cannot crash.)
                items_raw = cdu.get("items", _UNSET)
                if isinstance(items_raw, list):
                    items = items_raw
                else:
                    items = []
                    if require_cache_verified:
                        reasons.append(
                            "cache_disk_usage.items is not an explicit list "
                            "(items=%r); a certified inventory must present its "
                            "items as an array ([] for a genuinely cache-free "
                            "scene), never null, missing, an object or a string "
                            "(R38-1)"
                            % (None if items_raw is _UNSET else items_raw,))
                # R38-1: on a certified, successfully-enumerated inventory the
                # measured/unmeasured SUMMARY must be stated outright and correctly
                # typed — ``measured`` a real bool, ``unmeasured`` a non-negative
                # int — so a report cannot leave them null/garbled and still
                # certify. An honest empty/unknown/partial inventory always states
                # both (measured True + unmeasured 0 for a cache-free scene;
                # measured False + unmeasured N for an unknown/partial one), so
                # this rejects only malformed summaries, never an honest one. (The
                # R31-2/R32-2 checks below additionally enforce that these values
                # AGREE with the items; this check guarantees they EXIST and are
                # the right type, closing the case where garbling them to null
                # silently disables the agreement checks.)
                if require_cache_verified:
                    _measured_f = cdu.get("measured")
                    if not isinstance(_measured_f, bool):
                        reasons.append(
                            "cache_disk_usage omits a boolean measured flag "
                            "(measured=%r); a certified inventory must state "
                            "whether every enumerated cache was measured (R38-1)"
                            % (_measured_f,))
                    _unmeas_f = cdu.get("unmeasured", _UNSET)
                    if (_unmeas_f is _UNSET
                            or isinstance(_unmeas_f, bool)
                            or not isinstance(_unmeas_f, int)
                            or _unmeas_f < 0):
                        reasons.append(
                            "cache_disk_usage omits a non-negative integer "
                            "unmeasured count (unmeasured=%r) on a certified, "
                            "enumerated inventory (R38-1)"
                            % (None if _unmeas_f is _UNSET else _unmeas_f,))
                # R37-1: in certification mode EVERY enumerated cache must be a
                # well-formed item — a dict carrying a string ``object``, a string
                # ``system`` and a ``bytes`` that is an integer or null. A non-dict
                # entry (null, a string, any garbage) or a dict with a missing/
                # wrong-typed field is REJECTED outright, never silently skipped. The
                # sum/null-count below (and the _norm_cache anchor) once filtered items
                # with ``isinstance(i, dict)``, so a report could append a non-dict
                # item after the scan without changing its totals, null count or
                # normalised inventory — the malformed entry rode into the customer-
                # facing report uncompared. This loop closes that at the gate: every
                # item is validated in full, so an appended or coerced entry fails
                # certification instead of passing. (Non-cert callers keep the
                # defensive isinstance guards below so a malformed item cannot crash
                # the sum.)
                if require_cache_verified:
                    for i in items:
                        if not isinstance(i, dict):
                            reasons.append("cache_disk_usage lists a non-dict item "
                                           "(%r); every enumerated cache must be an "
                                           "object with object/system/bytes fields — "
                                           "malformed entries are rejected, not skipped "
                                           "(R37-1)" % (i,))
                            continue
                        if not isinstance(i.get("object"), str) \
                                or not isinstance(i.get("system"), str):
                            reasons.append("cache_disk_usage item has a non-string "
                                           "object/system field (%r); certification "
                                           "requires valid object and system names "
                                           "(R37-1)" % (i,))
                        b = i.get("bytes", _UNSET)
                        # R38-1: a byte size is a COUNT — never negative. bytes is
                        # a non-negative integer (a measured size, 0 included) or
                        # null (genuinely unread); anything else — missing, a
                        # bool, a float, a string, or a negative int — is rejected.
                        if b is _UNSET or not (b is None
                                               or (isinstance(b, int)
                                                   and not isinstance(b, bool)
                                                   and b >= 0)):
                            reasons.append("cache_disk_usage item has a missing, "
                                           "negative or non-integer bytes field "
                                           "(%r); bytes must be a non-negative "
                                           "integer or null, nothing else "
                                           "(R37-1/R38-1)" % (i,))
                try:
                    # ``bytes`` is null for a cache whose size couldn't be read; it
                    # contributes to the KNOWN subtotal as unknown, not as 0.
                    s = sum(int(i["bytes"]) for i in items
                            if isinstance(i, dict) and i.get("bytes") is not None)
                    # The number of enumerated caches whose size is genuinely
                    # unknown, read straight from the items — the ground truth the
                    # summary fields must agree with (R31-2).
                    null_count = sum(1 for i in items
                                     if isinstance(i, dict) and i.get("bytes") is None)
                    unmeasured = cdu.get("unmeasured")
                    # R32-2: in certification mode the unmeasured count must be an
                    # explicit integer. The R31-2 agreement check below only fires
                    # when ``unmeasured`` is an int, so a tampered/garbled report
                    # could dodge it by dropping the field to null or a string while
                    # still carrying null-byte items — close that by requiring the
                    # summary to be stated outright whenever any items were enumerated.
                    if (require_cache_verified and items
                            and not isinstance(unmeasured, int)):
                        reasons.append("cache_disk_usage omits an integer unmeasured "
                                       "count (unmeasured=%r) while reporting %d "
                                       "item(s); certification requires an explicit "
                                       "measured/unmeasured summary (R32-2)"
                                       % (unmeasured, len(items)))
                    # R31-2: the measured/unmeasured SUMMARY fields must match the
                    # actual items. A report cannot claim measured=True while an
                    # item's byte size is null, nor state an unmeasured count that
                    # disagrees with the null-byte items. Contradictory fields are a
                    # tamper/bug signal and must never certify — this closes the
                    # cache_inspect partial-stat leak at the gate as well as at the
                    # source: were a present-but-unmeasured frame ever to surface as
                    # a numeric item, measured=True over it would be rejected here.
                    if isinstance(unmeasured, int) and unmeasured != null_count:
                        reasons.append("cache_disk_usage unmeasured=%r disagrees with "
                                       "the %d item(s) carrying a null (unread) byte "
                                       "size (R31-2)" % (unmeasured, null_count))
                    if measured is True and null_count:
                        reasons.append("cache_disk_usage claims measured=True while %d "
                                       "item(s) have an unread (null) byte size "
                                       "(R31-2)" % (null_count,))
                    # R42-3: measured=False asserts at least one enumerated cache
                    # size could not be read. That requires a GENUINE unmeasured
                    # cache — an item with a null byte size (null_count > 0) or a
                    # positive unmeasured count. With NEITHER (every item measured,
                    # OR no items at all, and unmeasured 0), a fully-enumerated scan
                    # has every size known and is measured=True; measured=False is
                    # then a contradiction. The earlier check required a NONEMPTY
                    # items list, so {enumerated:true, measured:false, items:[],
                    # unmeasured:0, total:null} slipped through as an "honest unknown"
                    # about nothing. _um reads the unmeasured count as 0 unless it is
                    # a real positive int (bool/None excluded).
                    _um = (unmeasured if isinstance(unmeasured, int)
                           and not isinstance(unmeasured, bool) and unmeasured > 0
                           else 0)
                    if measured is False and null_count == 0 and _um == 0:
                        reasons.append("cache_disk_usage claims measured=False yet "
                                       "NOTHING is unmeasured (no null-byte item and "
                                       "unmeasured=0, over %d item(s)); a fully-"
                                       "enumerated scan with every size known is "
                                       "measured=True (R31-2/R42-3)" % (len(items),))
                    # R39-1: ``known_subtotal_bytes`` and ``total_bytes`` are byte
                    # COUNTS. The earlier ``int(known) != s`` / ``int(tot) != s``
                    # coerced a float (0.9 → 0), a numeric string ("0" → 0) or a
                    # negative (-0.2 → 0) into a value that could match the item sum,
                    # so a garbled/fabricated subtotal or total certified (and a
                    # MISSING known_subtotal_bytes skipped its comparison entirely).
                    # In certification mode require the EXACT type — a real
                    # non-negative int — and compare WITHOUT coercion; a non-cert
                    # caller keeps the lenient (outer try/except-guarded) comparison.
                    known = cdu.get("known_subtotal_bytes", _UNSET)
                    if require_cache_verified:
                        # The production report always emits the measured subtotal as
                        # an integer (0 for a cache-free scene — see report.py
                        # _cache_usage_block), so this rejects only a malformed/absent
                        # subtotal, never an honest one.
                        if not _nonneg_int(known):
                            reasons.append("cache_disk_usage known_subtotal_bytes is "
                                           "not a non-negative integer "
                                           "(known_subtotal_bytes=%r); a certified "
                                           "inventory states the measured subtotal as "
                                           "an integer (0 for a cache-free scene), "
                                           "never null, missing, a float, a string, a "
                                           "bool or a negative (R39-1)"
                                           % (None if known is _UNSET else known,))
                        elif known != s:
                            reasons.append("cache_disk_usage known_subtotal_bytes=%r "
                                           "!= sum of measured items %d (R30-1)"
                                           % (known, s))
                    else:
                        _k = None if known is _UNSET else known
                        if _k is not None and int(_k) != s:
                            reasons.append("cache_disk_usage known_subtotal_bytes=%r "
                                           "!= sum of measured items %d (R30-1)"
                                           % (_k, s))
                    tot = cdu.get("total_bytes", _UNSET)
                    # R39-1: in certification mode total_bytes is EITHER a real
                    # non-negative int (a VERIFIED COMPLETE figure) OR null (an honest
                    # unknown) — never a float, numeric string, bool, negative or
                    # missing value that coerces to the item sum.
                    if require_cache_verified and not (tot is None or _nonneg_int(tot)):
                        reasons.append("cache_disk_usage total_bytes is neither a "
                                       "non-negative integer nor null (total_bytes=%r); "
                                       "a certified total is a measured integer (0 for "
                                       "a cache-free scene) or null for a genuinely "
                                       "unknown size, never a float, string, bool, "
                                       "negative or missing value (R39-1)"
                                       % (None if tot is _UNSET else tot,))
                    elif tot is not _UNSET and tot is not None:
                        # A NON-NULL total_bytes claims a VERIFIED COMPLETE figure.
                        # It must add up (compared without coercion in cert mode,
                        # where the type is already validated), nothing may have gone
                        # unmeasured behind it, and (in certification mode) it must
                        # carry the measured=True attestation — so a populated-but-
                        # unmeasured scan can never launder an unknown size into a
                        # confident number or a verified ZERO (R30-1 / R28-2).
                        _tot_sum_bad = (tot != s) if require_cache_verified \
                            else (int(tot) != s)
                        if _tot_sum_bad:
                            reasons.append("cache_disk_usage total_bytes=%r != sum of "
                                           "items %d (R28-2)" % (tot, s))
                        if unmeasured:
                            reasons.append("cache_disk_usage declares a verified "
                                           "total_bytes=%r while %r cache(s) went "
                                           "unmeasured (R30-1)" % (tot, unmeasured))
                        if require_cache_verified and measured is not True:
                            reasons.append("cache_disk_usage states a total_bytes=%r "
                                           "without a measured=True attestation "
                                           "(measured=%r) — an unverified figure "
                                           "cannot certify (R30-1)" % (tot, measured))
                    elif require_cache_verified and measured is True:
                        # Null (or absent) total WITH a measured=True claim is self-
                        # contradictory: a fully-measured cache set has a real total
                        # (0 for a genuinely cache-free scene), not a null. (A missing
                        # total_bytes is already rejected by the R39-1 type gate above;
                        # this keeps the explicit-null message for measured=True.)
                        reasons.append("cache_disk_usage claims measured=True yet "
                                       "reports total_bytes=null (R30-1)")
                    # A null total with measured not True is an HONEST unknown ("some
                    # cache sizes could not be read") — it is truthfully labelled, not
                    # a false zero, so it is accepted. The correctness certification
                    # does not depend on an informational cache size being knowable.
                except (TypeError, ValueError):
                    reasons.append("cache_disk_usage has non-integer byte counts "
                                   "(R28-2)")
        elif require_cache_verified:
            reasons.append("cache_disk_usage missing; a certified report must state "
                           "a verified cache figure (R29-2)")
    elif returned_findings:
        reasons.append("report has no checks array to cross-check returned findings "
                       "(R25-1)")
    return Verdict(len(reasons) == 0, reasons, info)


def read_log_strict(path):
    """R53-1: read a certification log as STRICT UTF-8, independent of the machine
    locale. Returns ``(text, None)`` or ``(None, reason)``.

    The CLI used ``open(path, "r", errors="replace")``: the LOCALE encoding (cp1252 /
    ISO-8859-1 on many machines, including the Windows CI gate's Python) with
    undecodable bytes silently replaced. Under such a locale the UTF-8 bytes of U+2028,
    NBSP and ZWSP decode to mojibake ("â€¨", "Â\xa0", "â€‹"), so the R49-1 line-boundary
    rule and the R51-2 opener prefix never saw them and a hidden contradictory record
    certified. The log is now read as BYTES and decoded as UTF-8 with
    ``errors="strict"``: invalid UTF-8 is REJECTED (never replaced or dropped), and no
    newline translation happens here (``_classify_records`` splits on every Python line
    boundary itself, CRLF included). A leading UTF-8 BOM is not stripped: it is a
    format character, which the openers already skip."""
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError as e:
        return None, "cannot read log %r: %s (R53-1)" % (path, e)
    try:
        return data.decode("utf-8", errors="strict"), None
    except UnicodeDecodeError as e:
        return None, ("log is not valid UTF-8 (byte %d: %r); a certification log must "
                      "be strict UTF-8 — invalid bytes are rejected, never replaced or "
                      "discarded (R53-1)" % (e.start, data[e.start:e.start + 4]))


def utf8_stdio():
    """R53-2: make THIS process's stdout/stderr explicit UTF-8, independent of the OS
    locale. Every certification-log PRODUCER (the suite, the acceptance, the real-batch
    proof, the acceptance's CLI children) and the gate CLI itself call it first, so a
    log is UTF-8 by construction and the gate's own verdict (which quotes non-ASCII
    record text) can never crash on a narrow locale codec. ``backslashreplace`` keeps
    output valid UTF-8 even for an unencodable lone surrogate."""
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="backslashreplace")


def _main(argv):
    import argparse
    utf8_stdio()   # R53-2
    ap = argparse.ArgumentParser(description="Certification gate verdict.")
    ap.add_argument("logfile")
    ap.add_argument("--exit-code", type=int, default=None)
    ap.add_argument("--min-total", type=int, default=1)
    ap.add_argument("--version", default=None)
    ap.add_argument("--sentinel", default="SUITE_DONE",
                    help="completion-sentinel keyword (SUITE_DONE for the suite, "
                         "ACCEPT_DONE for Windows functional acceptance)")
    ap.add_argument("--marker", default=None,
                    help="exact success marker for a non-suite proof step "
                         "(switches to require_marker mode)")
    ap.add_argument("--forbid", action="append", default=[],
                    help="a marker whose presence is a failure (repeatable); "
                         "marker mode only")
    ap.add_argument("--allow-suffix", action="append", default=[],
                    dest="allow_suffix",
                    help="an explicitly-permitted genuine suffix after the marker on "
                         "its line (repeatable); marker mode only (R46-1)")
    a = ap.parse_args(argv)
    # R53-1: strict UTF-8, locale-independent (see read_log_strict). An unreadable or
    # non-UTF-8 log fails closed in BOTH modes, before any record is classified.
    text, why = read_log_strict(a.logfile)
    if text is None:
        print("GATE FAIL%s: %s" % (" (marker)" if a.marker is not None else "", why))
        return 1

    if a.marker is not None:
        v = require_marker(text, a.marker, forbidden=a.forbid,
                           exit_code=a.exit_code,
                           allowed_suffixes=a.allow_suffix)
        if v.ok:
            print("GATE PASS (marker): %r present, no crash/forbidden markers"
                  % a.marker)
            return 0
        print("GATE FAIL (marker): " + "; ".join(v.reasons))
        return 1

    v = evaluate_log(text, exit_code=a.exit_code, min_total=a.min_total,
                     expected_version=a.version, sentinel_keyword=a.sentinel)
    if v.ok:
        print("GATE PASS: %s version=%s passed=%s total=%s expected=%s"
              % (a.sentinel, v.info.get("version"), v.info.get("passed"),
                 v.info.get("total"), v.info.get("expected")))
        return 0
    print("GATE FAIL: " + "; ".join(v.reasons))
    return 1


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
