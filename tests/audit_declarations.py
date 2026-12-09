"""R50: static CALL-SITE COVERAGE audit for structured mutation declarations.

Parses both test layers (tests/run_tests.py, certification/ci/win_acceptance.py) and
inspects EVERY call to a controlled-negative helper, classifying the declaration
argument. A declaration is STRUCTURED when it is a ``Mutation(...)``, a value-carrying
cache helper (``_cl``/``_clr``/``_cle``/``_rcl``/``_ccl``), ``md.expand(...)``, a ``|``
union of those, or a plain name (a wrapper's own ``decl`` parameter, or a variable
bound to one of the above — the runtime ``verify`` refuses anything else with a
TypeError). Anything else (e.g. a string path set) is reported. The only permitted
non-structured sites are the deliberate R49-2 refusal tests, whose string set is
expected to raise. Plain Python, no Blender needed:

LIMITATION (stated per R50 review): this is a SYNTACTIC coverage check. A plain-name
argument is accepted WITHOUT resolving what the name is bound to, and no declaration's
CONTENT is checked here. It establishes that every helper call site was migrated to the
structured form — not that any declaration is correct. The stronger guarantee is the
RUNTIME one: every helper calls ``mutation_decl.verify``, which refuses any non-Mutation
with a TypeError and checks every declared path and value against the actual mutation.

    python3 tests/audit_declarations.py
"""
import ast
import collections
import os
import sys

HELPERS = {"_ctl": 2, "_ctl_cache": 1, "_ctl_report": 3, "_ctl_report_outcome": 2,
           "_ctl_diff_outcome": 2, "_report_cache_or_find_tamper": 3,
           "_report_cache_block_tamper": 2, "_cache_contra_tamper": 2, "_ctl_core": 2,
           "_ctl_env": 2}
STRUCTURED_CALLS = {"Mutation", "_cl", "_clr", "_cle", "_rcl", "_ccl", "expand"}
# The deliberate R49-2 refusal tests pass this exact string set and expect TypeError.
REFUSAL_PROBE = "{'report.overall'}"

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LAYERS = (os.path.join(_ROOT, "tests", "run_tests.py"),
          os.path.join(_ROOT, "certification", "ci", "win_acceptance.py"))


def _kind(e):
    if isinstance(e, ast.Call):
        f = e.func.attr if isinstance(e.func, ast.Attribute) else getattr(e.func, "id", "?")
        return f if f in STRUCTURED_CALLS else None
    if isinstance(e, ast.BinOp) and isinstance(e.op, ast.BitOr):
        return "union" if (_kind(e.left) and _kind(e.right)) else None
    if isinstance(e, ast.Name):
        return "name"
    return None


def audit(paths=LAYERS):
    """Return {path: (n_calls, Counter(kind), [(line, helper, expr) non-structured],
    n_refusal_probes)}."""
    out = {}
    for path in paths:
        with open(path, encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        kinds, bad, probes, n = collections.Counter(), [], 0, 0
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id in HELPERS):
                continue
            n += 1
            i = HELPERS[node.func.id]
            if len(node.args) <= i:
                bad.append((node.lineno, node.func.id, "<missing declaration>"))
                continue
            k = _kind(node.args[i])
            expr = ast.unparse(node.args[i])
            if k is not None:
                kinds[k] += 1
            elif expr == REFUSAL_PROBE:
                probes += 1
            else:
                bad.append((node.lineno, node.func.id, expr[:80]))
        out[path] = (n, kinds, bad, probes)
    return out


if __name__ == "__main__":
    res = audit()
    fail = False
    for p, (n, kinds, bad, probes) in res.items():
        print("%s: %d controlled-helper calls %s; refusal probes=%d; NON-STRUCTURED=%r"
              % (os.path.relpath(p, _ROOT), n, dict(kinds), probes, bad))
        fail = fail or bool(bad)
    sys.exit(1 if fail else 0)
