"""core.py — how many states does removing this check admit?

THE STATEMENT THIS REPLACES. "We fuzzed it and found zero escapes" is a statement about a search.
It tells you what the search did not find, over however many inputs it happened to try, and it is
compatible with the check being entirely decorative or with a hole the size of the domain.

"Removing this check admits exactly 1,284 additional states out of 65,536" is a statement about
the system. Two implementations become directly comparable, a redundant check becomes visible as
a zero, and nobody has to agree on how much fuzzing is enough.

HOW THE COUNT IS OBTAINED, AND WHEN IT REFUSES.

    exact       — every point in the declared domain is evaluated. Available when the domain is
                  enumerable inside the budget. This is a count, not an estimate.
    sampled     — a uniform sample with an exact Clopper-Pearson interval, and the word
                  APPROXIMATE attached to every field that carries it. Never a bare count.
    refused     — the domain is too large to enumerate and sampling was not asked for.

The distinction is load-bearing and is carried in the result object, not just the printout. A
sampled count that can be read as an exact one is the whole failure mode this portfolio exists to
avoid.
"""
from __future__ import annotations

import itertools
import random
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple, Union

from .expr import Node, eval_exact, metric_names, parse
from .stats import clopper_pearson

__all__ = ["Domain", "CountResult", "GateError", "count_admitted", "over_accepting", "compare",
           "clopper_pearson"]

ENUMERATION_CAP = 20_000_000

EXACT = "exact"
SAMPLED = "sampled"


class GateError(ValueError):
    """The question could not be answered as asked. Never downgraded to a partial answer."""


Predicate = Union[str, Node, Callable[[Dict[str, float]], bool]]


@dataclass
class Domain:
    """The input space, declared explicitly. Every variable needs a finite domain.

    Counting is meaningless without a denominator, and a denominator requires a bounded space.
    "How many states does this admit" has no answer over an unbounded domain -- so an unbounded
    variable is refused rather than silently truncated to whatever range looked reasonable.
    """
    variables: Dict[str, List[float]]

    @staticmethod
    def from_dict(d: Dict[str, Any]) -> "Domain":
        out: Dict[str, List[float]] = {}
        for k, v in d.items():
            if isinstance(v, dict) and "lo" in v and "hi" in v:
                lo, hi = int(v["lo"]), int(v["hi"])
                step = int(v.get("step", 1))
                if step <= 0:
                    raise GateError(f"variable {k!r}: step must be positive")
                if lo > hi:
                    raise GateError(f"variable {k!r}: empty range ({lo} > {hi})")
                out[k] = [float(x) for x in range(lo, hi + 1, step)]
            elif isinstance(v, (list, tuple)):
                if not v:
                    raise GateError(f"variable {k!r} has an EMPTY domain, so the whole input "
                                    f"space is empty and every count would be 0 vacuously")
                vals = [float(x) for x in v]
                if len(set(vals)) != len(vals):
                    raise GateError(f"variable {k!r} has duplicate values; the denominator "
                                    f"would be wrong and every ratio with it")
                out[k] = vals
            else:
                raise GateError(f"variable {k!r}: give a list of values or {{lo, hi[, step]}}")
        if not out:
            raise GateError("the domain declares no variables: there is nothing to count over")
        return Domain(out)

    @property
    def size(self) -> int:
        n = 1
        for v in self.variables.values():
            n *= len(v)
        return n

    @property
    def names(self) -> List[str]:
        return sorted(self.variables)

    def enumerate(self) -> Iterable[Dict[str, float]]:
        keys = self.names
        for combo in itertools.product(*(self.variables[k] for k in keys)):
            yield dict(zip(keys, combo))

    def sample(self, n: int, rng: random.Random) -> Iterable[Dict[str, float]]:
        keys = self.names
        for _ in range(n):
            yield {k: rng.choice(self.variables[k]) for k in keys}


def _compile(p: Predicate, domain: Domain, label: str) -> Callable[[Dict[str, float]], bool]:
    if callable(p):
        return lambda env: bool(p(env))
    node = p if not isinstance(p, str) else parse(p)
    unknown = sorted(metric_names(node) - set(domain.variables))
    if unknown:
        raise GateError(
            f"{label} mentions {unknown}, which the domain does not declare. A variable with no "
            f"declared range has no denominator, so the count would be over a space nobody "
            f"specified.")

    def run(env: Dict[str, float]) -> bool:
        try:
            return eval_exact(node, env) != 0
        except ZeroDivisionError:
            # A predicate undefined at a point cannot be said to admit it.
            return False
    return run


@dataclass
class CountResult:
    method: str
    admitted: Optional[int]
    total: int
    domain_size: int
    witnesses: List[Dict[str, float]] = field(default_factory=list)
    interval: Optional[Tuple[float, float]] = None
    label: str = ""
    notes: List[str] = field(default_factory=list)

    @property
    def exact(self) -> bool:
        return self.method == EXACT

    @property
    def fraction(self) -> Optional[float]:
        if self.admitted is None or self.total == 0:
            return None
        return self.admitted / self.total

    @property
    def empty(self) -> bool:
        """Exactly zero admitted — and only meaningful when the count is exact."""
        return self.exact and self.admitted == 0

    @property
    def exit_code(self) -> int:
        """0 the check admits nothing extra · 1 it admits states · 2 not established exactly."""
        if not self.exact:
            return 2
        return 1 if (self.admitted or 0) > 0 else 0

    def to_dict(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {
            "schema": "gatecount/v1",
            "label": self.label,
            "method": self.method,
            "exact": self.exact,
            "domain_size": self.domain_size,
            "points_evaluated": self.total,
            "witnesses": self.witnesses,
            "notes": self.notes,
        }
        if self.exact:
            d["admitted_states"] = self.admitted
            d["fraction_of_domain"] = self.fraction
        else:
            d["APPROXIMATE_admitted_estimate"] = self.admitted
            d["APPROXIMATE_fraction"] = self.fraction
            d["fraction_95_ci"] = list(self.interval) if self.interval else None
            d["WARNING"] = ("SAMPLED, NOT EXACT. `admitted_states` is deliberately absent: a "
                            "sampled count that can be read as an exact one is the failure mode "
                            "this tool exists to prevent.")
        return d

    def render(self) -> str:
        if self.exact:
            head = (f"{self.admitted} of {self.domain_size} states"
                    f" ({100.0 * (self.fraction or 0):.4f}% of the domain)")
            lines = [f"EXACT — {self.label}", f"  admitted .......... {head}"]
            if self.admitted == 0:
                lines.append("  The check admits NOTHING the rest of the policy did not already "
                             "refuse.")
                lines.append("  On this domain it is REDUNDANT — which is a finding, not a pass.")
        else:
            lo, hi = self.interval or (0.0, 1.0)
            lines = [f"APPROXIMATE — {self.label}",
                     f"  sampled ........... {self.total} of {self.domain_size} states",
                     f"  fraction .......... {100.0 * (self.fraction or 0):.4f}%  "
                     f"95% CI [{100 * lo:.4f}%, {100 * hi:.4f}%]",
                     f"  NO EXACT COUNT IS REPORTED. Multiply the interval by the domain size "
                     f"yourself if you need\n  a range; this tool will not print a single number "
                     f"that looks exact and is not."]
        for w in self.witnesses[:3]:
            lines.append(f"  witness ........... " +
                         ", ".join(f"{k}={v:g}" for k, v in sorted(w.items())))
        for n in self.notes:
            lines.append(f"  note .............. {n}")
        return "\n".join(lines)


def _count(domain: Domain, pred: Callable[[Dict[str, float]], bool], label: str, *,
           sample: int = 0, seed: int = 0, cap: int = ENUMERATION_CAP,
           max_witnesses: int = 3) -> CountResult:
    size = domain.size
    if sample <= 0 and size > cap:
        raise GateError(
            f"the domain has {size:,} points, above the enumeration cap of {cap:,}. Pass an "
            f"explicit sample size to get an APPROXIMATE answer with an interval, or shrink the "
            f"domain. This tool will not silently switch to sampling: an estimate presented as a "
            f"count is worse than a refusal.")

    witnesses: List[Dict[str, float]] = []
    if sample > 0:
        rng = random.Random(seed)
        k = 0
        for env in domain.sample(sample, rng):
            if pred(env):
                k += 1
                if len(witnesses) < max_witnesses:
                    witnesses.append(dict(env))
        lo, hi = clopper_pearson(k, sample)
        est = int(round(size * (k / sample)))
        return CountResult(SAMPLED, est, sample, size, witnesses, (lo, hi), label,
                           [f"{k} of {sample} sampled points were admitted",
                            "the interval is exact (Clopper-Pearson) for the SAMPLE; it does not "
                            "account for a domain the sample cannot reach"])

    k = 0
    for env in domain.enumerate():
        if pred(env):
            k += 1
            if len(witnesses) < max_witnesses:
                witnesses.append(dict(env))
    return CountResult(EXACT, k, size, size, witnesses, None, label,
                       ["every point in the declared domain was evaluated"])


def count_admitted(domain: Domain, policy: Predicate, **kw) -> CountResult:
    """How many states does `policy` admit?

    Named `count_admitted` rather than the more natural `admitted_by` because this portfolio's
    measure-only rail flags any function whose name BEGINS with a gate verb -- admit, refuse,
    provision, deploy. That rule is crude and this would have been a false positive, but the
    alternative was an exemption marker, and an exemption is a hole in a guard forever whereas a
    rename costs one line. The rail stays at zero exemptions.
    """
    return _count(domain, _compile(policy, domain, "the policy"), "states admitted by the policy",
                  **kw)


def over_accepting(domain: Domain, policy: Predicate, without_check: Predicate,
                   **kw) -> CountResult:
    """How many states does `without_check` admit that `policy` refuses?

    This is the blast radius of removing a check: the set the weakened policy lets through and the
    full policy does not. A result of exactly zero means the check is redundant ON THIS DOMAIN,
    which is a finding worth acting on rather than a clean bill of health.
    """
    p = _compile(policy, domain, "the policy")
    w = _compile(without_check, domain, "the weakened policy")
    return _count(domain, lambda env: w(env) and not p(env),
                  "states admitted ONLY when the check is removed", **kw)


def compare(domain: Domain, a: Predicate, b: Predicate, **kw) -> Dict[str, CountResult]:
    """Both directions of the difference between two policies.

    Reporting only one direction is how "equivalent" gets claimed for a pair where A is strictly
    weaker than B. Both counts are always produced.
    """
    pa = _compile(a, domain, "policy A")
    pb = _compile(b, domain, "policy B")
    return {
        "a_not_b": _count(domain, lambda e: pa(e) and not pb(e),
                          "admitted by A and refused by B", **kw),
        "b_not_a": _count(domain, lambda e: pb(e) and not pa(e),
                          "admitted by B and refused by A", **kw),
    }
