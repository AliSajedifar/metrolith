"""Function matching tests independent of Git, measurements or declaration order."""

from itertools import combinations_with_replacement, permutations

import pytest

from modules.evolution import matching
from modules.evolution.bodies import index_bodies
from modules.evolution.bounds import rise_bound
from modules.evolution.matching import Body, Candidate, Symbol, match
from modules.source_frontend import ParserRegistry


def _candidate(name, body=None, *, path="a.py", sig=None, kind="module_function",
               language="Python", positional=False, shingles=()):
    return Candidate(
        Symbol(path, language, kind, name, sig, positional),
        Body(body, frozenset(shingles)) if body else None,
    )


def _links(left, right, strategy="exact", **renames):
    return match(left, right, renames=renames, strategy=strategy)


def test_symbols_survive_reordering_and_measurement_is_outside_the_matcher():
    a, b = _candidate("a", "foo"), _candidate("b", "bar")
    result = _links([a, b], [_candidate("b", "foo"), _candidate("a", "bar")])
    assert [(p.base, p.head, p.basis) for p in result.links] == [(0, 1, "symbol"), (1, 0, "symbol")]
    assert not result.base_reasons and not result.head_reasons


def test_precedence_and_exact_file_rename():
    a = _candidate("f", "same")
    b = _candidate("f", "same", path="b.py")
    assert not _links([a], [b], "symbol", **{"a.py": "b.py"}).links
    result = _links([a], [b], **{"a.py": "b.py"})
    assert result.links[0].basis == "exact_file_rename"
    assert _links([a], [b]).links[0].basis == "exact_body"
    assert not _links([a], [_candidate("g", "same", kind="class_method")]).links
    assert not _links([a], [_candidate("g", "same", language="Go")]).links


def test_overload_discriminator_and_collisions_are_conservative():
    a, b = _candidate("C.m", "A", sig="(int)"), _candidate("C.m", "B", sig="(String)")
    assert [(p.base, p.head) for p in _links([a, b], [b, a]).links] == [(0, 1), (1, 0)]
    assert _links([a], [_candidate("C.m", "A", sig="(long)")]).links[0].basis == "exact_body"
    result = _links([_candidate("f", "A"), _candidate("f", "B")], [_candidate("f", "A")])
    assert not result.links and result.base_reasons == {0: "duplicate_symbol", 1: "duplicate_symbol"}
    assert result.head_reasons == {0: "duplicate_symbol"}
    result = _links([_candidate("f", "A", positional=True)], [_candidate("g", "A")])
    assert not result.links and result.base_reasons == {0: "duplicate_symbol"}


def test_matched_copy_cannot_manufacture_unique_rename():
    source, sibling, renamed = (_candidate(name, "same") for name in ("source", "sibling", "other"))
    result = _links([source, sibling], [source, renamed], "similar")
    assert [link.basis for link in result.links] == ["symbol"]
    assert result.base_reasons == result.head_reasons == {1: "duplicate_body"}


def test_similarity_is_opt_in_reciprocal_and_never_uses_an_order_tiebreak():
    a = _candidate("old", "A", shingles=range(20))
    best = _candidate("new", "B", shingles=range(2, 22))
    assert not _links([a], [best]).links
    match_one = _links([a], [best], "similar").links[0]
    assert (match_one.basis, match_one.similarity_bps) == ("similar_body", 9000)
    tied = _candidate("other", "C", shingles=range(-2, 18))
    for left, right in (([a], [best, tied]), ([a], [tied, best]), ([best, tied], [a])):
        result = _links(left, right, "similar")
        assert not result.links
        assert set(result.base_reasons.values()) == set(result.head_reasons.values()) == {"competing_bodies"}
    # 75% qualifies in isolation, but 70% is within 10 points of it.
    near, second = _candidate("b", "B", shingles=range(5, 25)), _candidate("c", "C", shingles=range(6, 26))
    assert _links([a], [near], "similar").links[0].similarity_bps == 7500
    assert not _links([a], [near, second], "similar").links
    assert not _links([a], [second], "similar").links
    pair, = _links([a], [best, second], "similar").links
    assert pair.similarity_evidence["base_runner_up_bps"] == 7000
    assert pair.similarity_evidence["head_runner_up_bps"] is None


def test_short_bodies_and_excessive_cartesian_product_abstain(monkeypatch):
    a, b = [_candidate(x, x, shingles=range(7)) for x in ("a", "b")]
    assert not _links([a], [b], "similar").links
    monkeypatch.setattr(matching, "MAX_COMPARISONS", 1)
    a, b, c = [_candidate(x, x, shingles=range(8)) for x in ("a", "b", "c")]
    result = _links([a], [b, c], "similar")
    assert not result.links
    assert result.base_reasons == {0: "similarity_budget_exceeded"}
    assert set(result.head_reasons) == {0, 1}
    with pytest.raises(ValueError):
        _links([], [], "guess")


@pytest.mark.parametrize("language,path,source", [
    ("Python", "test.py", "def BEFORE(x):\n    return x + 1\n"),
    ("Java", "C.java", "class C { int BEFORE(int x) { return x + 1; } }"),
    ("JavaScript", "test.js", "const BEFORE = x => x + 1;"),
    ("TypeScript", "test.ts", "function BEFORE(x: number) { return x + 1; }"),
    ("Go", "test.go", "package p\nfunc BEFORE(x int) int { return x + 1 }\n"),
])
def test_real_body_tokens_ignore_header_rename_and_distinguish_edits(language, path, source):
    parser = ParserRegistry()

    def digest(text):
        bodies = index_bodies(text.encode(), language, path, parser, similar=True)
        assert len(bodies) == 1
        return next(iter(bodies.values())).digest

    assert digest(source) == digest("\n" + source.replace("BEFORE", "AFTER"))
    assert digest(source) != digest(source.replace("+ 1", "+ 2"))


def test_python_fingerprints_handle_non_utf8_comments_docstrings_and_degenerate_bodies():
    parser = ParserRegistry()

    def bodies(data):
        return index_bodies(data, "Python", "x.py", parser, similar=False)

    a = bodies(b"# coding: latin-1\ndef old(x):\n    'caf\xe9'\n    return x+1 # a\n")
    b = bodies(b"def new(x):\n    return x + 1\n")
    assert a["old", None, 3, 4] == b["new", None, 2, 2]
    assert not bodies(b"def old(): pass\n")
    assert not bodies(b"def old(): 'doc'\n")
    assert not bodies(b"def old(:\n")


def test_bound_is_sharp_on_all_4877_small_multiset_pairs():
    count = 0
    for n in range(1, 6):
        samples = list(combinations_with_replacement(range(1, 5), n))
        for a in samples:
            orders = set(permutations(a))
            for b in samples:
                minimum = min(sum(y > x for x, y in zip(order, b, strict=True)) for order in orders)
                result = rise_bound(a, b)
                assert result["minimum_increases"] == minimum
                assert result["minimum_increases_with_one_replacement"] == max(0, minimum - 1)
                witness = result["witness"]
                if minimum:
                    assert witness["head_above"] - witness["base_above"] == minimum
                    assert sum(x > witness["cut"] for x in a) == witness["base_above"]
                    assert sum(y > witness["cut"] for y in b) == witness["head_above"]
                else:
                    assert witness is None
                count += 1
    assert count == 4877


@pytest.mark.parametrize("a,b", [([], []), ([1], [1, 2]), ([0], [1]), ([True], [2]), ([1], [1.0])])
def test_bound_rejects_missing_or_incomparable_populations(a, b):
    with pytest.raises(ValueError):
        rise_bound(a, b)
