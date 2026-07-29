"""Tests for gatecount.

The number this tool prints will be quoted in security arguments, so the tests are weighted
toward the count being *arithmetically* right — checked against closed forms and against an
independent brute force — and toward the sampled path never being mistakable for the exact one.
"""
from __future__ import annotations

import itertools
import json
import subprocess
import sys

import pytest

from gatecount import (EXACT, SAMPLED, Domain, GateError, ParseError, count_admitted,
                       clopper_pearson, compare, over_accepting, parse)

PY = sys.executable
D = Domain.from_dict({"x": {"lo": 0, "hi": 255}, "y": {"lo": 0, "hi": 255}})


# ------------------------------------------------------------------ the count is arithmetic

def test_count_matches_a_closed_form():
    """`x < 128 and y < 128` admits exactly 128*128 of 256*256."""
    r = count_admitted(D, "x < 128 and y < 128")
    assert r.exact and r.admitted == 128 * 128
    assert r.domain_size == 256 * 256


def test_removing_a_conjunct_matches_the_closed_form():
    r = over_accepting(D, "x < 128 and y < 128", "x < 128")
    assert r.admitted == 128 * 256 - 128 * 128 == 16384


@pytest.mark.parametrize("policy", [
    "x < 100", "x >= 200", "x == y", "x != y", "x + y < 100", "x * 2 < y",
    "x < 50 or y < 50", "not (x < 128)", "x - y > 10",
])
def test_every_count_agrees_with_independent_brute_force(policy):
    """The oracle: loop it by hand and compare. A counting bug that survives this is one where
    both the tool and the test are wrong in the same way, so the loop is written separately."""
    small = Domain.from_dict({"x": {"lo": 0, "hi": 31}, "y": {"lo": 0, "hi": 31}})
    node = parse(policy)
    from gatecount.expr import eval_exact
    want = sum(1 for a, b in itertools.product(range(32), range(32))
               if eval_exact(node, {"x": float(a), "y": float(b)}) != 0)
    assert count_admitted(small, policy).admitted == want, policy


def test_a_policy_admitting_everything_and_nothing():
    assert count_admitted(D, "x >= 0 and y >= 0").admitted == D.size
    assert count_admitted(D, "x < 0").admitted == 0


def test_witnesses_really_satisfy_the_predicate():
    """A witness that does not satisfy the condition would make every report untrustworthy."""
    from gatecount.expr import eval_exact
    r = over_accepting(D, "x < 128 and y < 128", "x < 128")
    weak, strong = parse("x < 128"), parse("x < 128 and y < 128")
    assert r.witnesses
    for w in r.witnesses:
        assert eval_exact(weak, w) != 0 and eval_exact(strong, w) == 0


# ------------------------------------------------------------------ the redundant-check finding

def test_a_redundant_check_counts_zero_and_says_so():
    """`x < 200` adds nothing on top of `x < 128`. Zero is a FINDING, not a clean bill."""
    r = over_accepting(D, "x < 128 and x < 200", "x < 128")
    assert r.empty and r.exit_code == 0
    assert "REDUNDANT" in r.render()


def test_zero_is_only_claimed_when_the_count_is_exact():
    """`empty` must never be true for a sampled result, however many zeros the sample saw."""
    big = Domain.from_dict({f"v{i}": {"lo": 0, "hi": 99} for i in range(6)})
    r = count_admitted(big, "v0 < 0", sample=500, seed=3)
    assert r.admitted == 0
    assert not r.empty, "a sampled zero is not a proof of emptiness"
    assert r.exit_code == 2


# ------------------------------------------------------------------ exact vs sampled

def test_a_domain_above_the_cap_is_refused_not_silently_sampled():
    big = Domain.from_dict({f"v{i}": {"lo": 0, "hi": 99} for i in range(6)})
    with pytest.raises(GateError, match="enumeration cap"):
        count_admitted(big, "v0 < 50")


def test_a_sampled_result_carries_no_field_that_reads_as_an_exact_count():
    big = Domain.from_dict({f"v{i}": {"lo": 0, "hi": 99} for i in range(6)})
    d = count_admitted(big, "v0 < 50", sample=1000, seed=1).to_dict()
    assert "admitted_states" not in d
    assert "fraction_of_domain" not in d
    assert d["exact"] is False
    assert "APPROXIMATE_admitted_estimate" in d and "WARNING" in d


def test_the_sampled_interval_covers_the_truth():
    """`v0 < 50` over v0 in 0..99 is exactly half the domain."""
    big = Domain.from_dict({f"v{i}": {"lo": 0, "hi": 99} for i in range(6)})
    covered = 0
    for seed in range(20):
        lo, hi = count_admitted(big, "v0 < 50", sample=400, seed=seed).interval
        covered += lo <= 0.5 <= hi
    assert covered >= 18, f"a 95% interval covered the truth only {covered}/20 times"


def test_the_interval_matches_scipy_when_scipy_is_present():
    scipy_stats = pytest.importorskip("scipy.stats")
    for k, n in [(0, 24), (1, 30), (12, 40), (1000, 2000), (39, 40)]:
        lo, hi = clopper_pearson(k, n)
        want_lo = 0.0 if k == 0 else scipy_stats.beta.ppf(0.025, k, n - k + 1)
        want_hi = 1.0 if k == n else scipy_stats.beta.ppf(0.975, k + 1, n - k)
        assert abs(lo - want_lo) < 1e-6 and abs(hi - want_hi) < 1e-6, (k, n)


def test_the_upper_bound_is_not_stuck_at_one():
    """The bug the vendoring note records: a rewritten betainc omitted the symmetry transform and
    returned 1.000 for the upper bound of a balanced interval."""
    lo, hi = clopper_pearson(1000, 2000)
    assert 0.47 < lo < 0.49 and 0.51 < hi < 0.53


# ------------------------------------------------------------------ comparison

def test_compare_reports_both_directions():
    """Reporting one direction is how 'equivalent' gets claimed for a strictly weaker policy."""
    both = compare(D, "x < 128", "x < 200")
    assert both["a_not_b"].admitted == 0
    assert both["b_not_a"].admitted == (200 - 128) * 256
    assert both["b_not_a"].admitted > 0


def test_identical_policies_compare_equal_in_both_directions():
    both = compare(D, "x < 128 and y > 3", "y > 3 and x < 128")
    assert both["a_not_b"].admitted == both["b_not_a"].admitted == 0


# ------------------------------------------------------------------ refusals

def test_an_empty_variable_domain_is_refused():
    with pytest.raises(GateError, match="EMPTY domain"):
        Domain.from_dict({"x": []})


def test_a_duplicated_domain_value_is_refused():
    with pytest.raises(GateError, match="duplicate"):
        Domain.from_dict({"x": [1, 1, 2]})


def test_an_empty_domain_object_is_refused():
    with pytest.raises(GateError, match="no variables"):
        Domain.from_dict({})


def test_an_inverted_range_is_refused():
    with pytest.raises(GateError, match="empty range"):
        Domain.from_dict({"x": {"lo": 10, "hi": 0}})


def test_a_policy_over_an_undeclared_variable_is_refused():
    """Without a declared range there is no denominator, so the count would be over a space
    nobody specified."""
    with pytest.raises(GateError, match="does not declare"):
        count_admitted(D, "z > 1")


def test_a_malformed_policy_raises():
    with pytest.raises(ParseError):
        count_admitted(D, "x > > 1")


def test_a_predicate_undefined_at_a_point_does_not_admit_it():
    small = Domain.from_dict({"x": {"lo": 0, "hi": 3}, "y": {"lo": 0, "hi": 3}})
    r = count_admitted(small, "x / y > 0")
    assert r.admitted == sum(1 for a in range(4) for b in range(4) if b != 0 and a / b > 0)


def test_callables_work_as_predicates():
    r = over_accepting(D, lambda e: e["x"] < 128 and e["y"] < 128, lambda e: e["x"] < 128)
    assert r.admitted == 16384


# ------------------------------------------------------------------ CLI

def _cli(*args):
    return subprocess.run([PY, "-m", "gatecount.cli", *args], capture_output=True, text=True)


def test_cli_selftest_passes():
    r = _cli("selftest")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "counts are exact" in r.stdout


def test_cli_exit_codes(tmp_path):
    d = tmp_path / "d.json"
    d.write_text(json.dumps({"x": {"lo": 0, "hi": 255}, "y": {"lo": 0, "hi": 255}}))
    assert _cli("removing", str(d), "x < 128 and y < 128", "x < 128").returncode == 1
    assert _cli("removing", str(d), "x < 128 and x < 200", "x < 128").returncode == 0
    assert _cli("count", str(d), "nope > 1").returncode == 2


def test_cli_json_is_valid(tmp_path):
    d = tmp_path / "d.json"
    d.write_text(json.dumps({"x": {"lo": 0, "hi": 255}, "y": {"lo": 0, "hi": 255}}))
    out = _cli("--json", "removing", str(d), "x < 128 and y < 128", "x < 128")
    assert json.loads(out.stdout)["admitted_states"] == 16384


def test_the_shipped_example_reproduces_the_readme_number():
    """32768 domain points; the guarded policy admits 16*63*2 = 2016 and the weakened one
    16*16*63*2 = 32256, so the blast radius is exactly 30240."""
    import os
    ex = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "examples", "admission_policy.json")
    r = _cli("removing", ex, "tenant_id == entry_owner and token_count > 0", "token_count > 0")
    assert r.returncode == 1
    assert "30240 of 32768" in r.stdout, r.stdout
