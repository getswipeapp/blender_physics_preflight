"""R49-2: ONE structured mutation-declaration module, shared by BOTH test layers.

A controlled negative test mutates an honest, certifying state and must prove the
mutation is SINGLE-CAUSE: it changed exactly what the test author declared, to
exactly the value the author declared, and nothing else. Before R49 the two layers
(tests/run_tests.py and certification/ci/win_acceptance.py) each carried their own
copy of the diff, and the DECLARATION was a set of dotted/bracket STRINGS that the
structured diff was RENDERED into for comparison (R48-3, with a collision guard). Two
weaknesses remained:

  * the declaration itself was a string — a lossy, re-parsable rendering — so the
    single-cause comparison still went through rendered text;
  * a declaration named only PATHS, never VALUES: for a container ADDITION or
    REPLACEMENT (an appended list element, a new dict key, a subtree swapped for a
    different type) the diff reports the container's own path, and whatever the
    mutation put INSIDE that container was never compared against anything. A
    smuggled extra field inside an added element rode under the declared path.

This module closes both, end-to-end:

  * paths are STRUCTURED TUPLES built only by the constructors below (``P``, ``K``,
    ``I``, ``LEN``); a string, a bare int or a bool segment is REFUSED with a
    TypeError — there is no string parser, so no rendering can ever be compared;
  * a declaration (``Mutation``) maps each structured path to an INDEPENDENTLY
    STATED post-mutation value (``GONE`` for a removal). ``verify`` requires the
    actual type-sensitive diff to EQUAL the declared path set (nonempty) AND the
    value found at every declared path to be TYPE-EXACTLY equal to the declared
    value — so the full content of an added/replaced container is compared;
  * ``render`` exists ONLY to print diagnostics; nothing compares rendered text.

The value is "independent" because the test states it separately from the code
that performs the mutation: a mutation that differs from its declaration anywhere —
an extra leaf, a different value, extra content inside an added container — fails
``verify``.
"""

__all__ = ["GONE", "LEN", "K", "I", "P", "Mutation", "diff_paths", "typed_equal",
           "get_at", "expand", "verify", "render"]


class _Gone(object):
    """The declared value of a path the mutation REMOVES (absent afterwards)."""
    __slots__ = ()

    def __repr__(self):
        return "<GONE>"

    def __reduce__(self):  # deepcopy/pickle keep the singleton
        return "GONE"


GONE = _Gone()

# A list-LENGTH segment. Its declared value is the post-mutation length (an int).
LEN = ("len",)


def K(key):
    """A TYPED dict-key segment: the key's Python type is part of the segment, so an
    int key 1, a bool key True and a str key "1" are three different segments."""
    return ("k", type(key).__name__, key)


def I(n):
    """A list-INDEX segment. ``n`` must be a real int (never a bool)."""
    if not (isinstance(n, int) and not isinstance(n, bool)):
        raise TypeError("I(): a list index must be a real int, got %r" % (n,))
    return ("i", n)


def _valid_seg(seg):
    if not isinstance(seg, tuple) or not seg:
        return False
    if seg == LEN:
        return True
    if seg[0] == "i":
        return (len(seg) == 2 and isinstance(seg[1], int)
                and not isinstance(seg[1], bool))
    if seg[0] == "k":
        return len(seg) == 3 and seg[1] == type(seg[2]).__name__
    return False


def P(*segs):
    """Build a structured path. A ``str`` argument is a str dict key (``K(s)``);
    every other segment must come from ``K``/``I``/``LEN``. A bare int/bool/float is
    REFUSED: it is ambiguous (list index or typed dict key?), and resolving it by
    guesswork is exactly the kind of lossy rendering this module removes."""
    out = []
    for s in segs:
        if isinstance(s, str):
            out.append(K(s))
        elif _valid_seg(s):
            out.append(s)
        else:
            raise TypeError("P(): ambiguous or malformed path segment %r — use I(n) "
                            "for a list index, K(x) for a typed dict key, LEN for a "
                            "length" % (s,))
    return tuple(out)


def _check_path(p):
    if not (isinstance(p, tuple) and all(_valid_seg(s) for s in p)):
        raise TypeError("a mutation declaration path must be a STRUCTURED tuple "
                        "built with P()/K()/I()/LEN — never a rendered string: %r"
                        % (p,))
    return p


def diff_paths(a, b, prefix=()):
    """The set of structured, TYPED path tuples where ``a`` and ``b`` differ
    (R44-2/R47-5/R48-3 semantics, now in ONE place).

    * dict keys are tagged by (type, value), so an int key and its bool twin are
      distinct (R47-5); a key on one side only is its OWN path (added/removed);
    * lists: a length change is ``prefix + (LEN,)`` AND every index present on one
      side only is its own path (R48-3) — an added element is never hidden behind a
      bare length change; common indices recurse;
    * scalars (and mismatched container kinds) differ when TYPE or value differs
      (1 vs True vs 1.0 vs "1"), reported at the enclosing path."""
    out = set()
    if isinstance(a, dict) and isinstance(b, dict):
        ka = {(type(k), k): k for k in a}
        kb = {(type(k), k): k for k in b}
        for tk in set(ka) | set(kb):
            k = ka.get(tk, kb.get(tk))
            p = prefix + (K(k),)
            if tk not in ka or tk not in kb:
                out.add(p)
            else:
                out |= diff_paths(a[ka[tk]], b[kb[tk]], p)
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            out.add(prefix + (LEN,))
        for i in range(max(len(a), len(b))):
            p = prefix + (I(i),)
            if i >= len(a) or i >= len(b):
                out.add(p)
            else:
                out |= diff_paths(a[i], b[i], p)
    else:
        if type(a) is not type(b) or a != b:
            out.add(prefix)
    return out


def typed_equal(a, b):
    """Deep, TYPE-exact equality (no 1==True==1.0 collapse, no key aliasing)."""
    return not diff_paths(a, b)


def get_at(root, path):
    """The value at structured ``path`` in ``root``; ``GONE`` if it does not exist.
    A ``LEN`` segment yields the list's length. Dict keys are matched by exact
    (type, value) — never by Python's 1==True hashing."""
    cur = root
    for seg in path:
        if seg == LEN:
            if not isinstance(cur, list):
                return GONE
            cur = len(cur)
        elif seg[0] == "i":
            if not isinstance(cur, list) or not (0 <= seg[1] < len(cur)):
                return GONE
            cur = cur[seg[1]]
        else:
            if not isinstance(cur, dict):
                return GONE
            hit = [k for k in cur if type(k).__name__ == seg[1] and k == seg[2]]
            if not hit:
                return GONE
            cur = cur[hit[0]]
    return cur


def render(path):
    """DIAGNOSTICS ONLY: a human-readable form of a structured path. Never compared:
    distinct paths may render alike (e.g. a list's LEN vs a literal key "x[len]")."""
    s = ""
    for seg in path:
        if seg == LEN:
            s += "[len]"
        elif seg[0] == "i":
            s += "[%d]" % seg[1]
        else:
            tag = "" if seg[1] == "str" else "<%s>" % seg[1]
            s = ("%s.%s%s" % (s, seg[2], tag)) if s else "%s%s" % (seg[2], tag)
    return s or "<root>"


class Mutation(object):
    """A structured mutation DECLARATION: {structured path -> declared value}.

    Build it from a dict or an iterable of (path, value) pairs, and/or by ``|``-ing
    Mutations together. Every path must be a structured tuple (strings refused). A
    path may be declared only once; a conflicting re-declaration raises."""

    def __init__(self, changes=()):
        self.changes = {}
        items = changes.items() if isinstance(changes, dict) else changes
        for p, v in items:
            self._add(p, v)

    def _add(self, p, v):
        _check_path(p)
        if p in self.changes and not typed_equal(self.changes[p], v):
            raise ValueError("path %s declared twice with different values"
                             % render(p))
        self.changes[p] = v

    def __or__(self, other):
        if not isinstance(other, Mutation):
            raise TypeError("can only combine a Mutation with a Mutation")
        m = Mutation(self.changes)
        for p, v in other.changes.items():
            m._add(p, v)
        return m

    def paths(self):
        return set(self.changes)

    def __repr__(self):
        return "Mutation(%s)" % ", ".join(
            "%s=%r" % (render(p), v) for p, v in sorted(
                self.changes.items(), key=lambda kv: repr(kv[0])))


def expand(base, honest, new):
    """Declare that the subtree at structured ``base`` goes from ``honest`` to the
    INDEPENDENTLY-STATED ``new``: one declared path per structural difference
    between them, each carrying the value ``new`` holds there (``GONE`` if absent).
    The caller writes ``new`` as its own literal, separate from the code that
    performs the mutation, so any divergence between the two is caught by
    ``verify``. (Equal subtrees declare nothing.)"""
    _check_path(base)
    return Mutation({base + sub: get_at(new, sub) for sub in diff_paths(honest, new)})


def verify(before, after, decl):
    """Single-cause check of one controlled mutation against its declaration.

    Returns ``(ok, diag)``. ``ok`` is True iff:
      (1) the actual type-sensitive diff ``before -> after`` is NONEMPTY;
      (2) it EQUALS the declared path set exactly (structured tuples, no rendering);
      (3) at every declared path, the value actually present in ``after`` is
          TYPE-EXACTLY equal to the declared value (``GONE`` = absent) — so the full
          content of an added or replaced container is compared, not just its path.
    ``diag`` lists (rendered, for humans) undeclared changes, declared-but-unchanged
    paths and value mismatches."""
    if not isinstance(decl, Mutation):
        raise TypeError("verify() needs a structured Mutation declaration, got %r — "
                        "string path sets are no longer accepted (R49-2)" % (decl,))
    changed = diff_paths(before, after)
    declared = decl.paths()
    undeclared = changed - declared
    unchanged = declared - changed
    bad_vals = []
    for p in declared & changed:
        got = get_at(after, p)
        if not typed_equal(got, decl.changes[p]):
            bad_vals.append((render(p), got, decl.changes[p]))
    ok = bool(changed) and not undeclared and not unchanged and not bad_vals
    diag = {
        "changed": sorted(render(p) for p in changed),
        "undeclared": sorted(render(p) for p in undeclared),
        "declared_unchanged": sorted(render(p) for p in unchanged),
        "value_mismatch": bad_vals[:6],
    }
    return ok, diag
