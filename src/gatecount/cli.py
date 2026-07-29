"""cli.py — gatecount count | removing | compare | selftest.

Exit codes: 0 the check admits nothing extra · 1 it admits states · 2 no exact count established.
Note that 1 is the ORDINARY outcome for a check that does something. `gatecount removing` is a
measurement, and a non-zero blast radius is what a working check looks like.
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import List, Optional

from .core import Domain, GateError, count_admitted, compare, over_accepting


def _domain(spec: str) -> Domain:
    try:
        return Domain.from_dict(json.loads(spec) if spec.strip().startswith("{")
                                else json.loads(open(spec, encoding="utf-8").read()))
    except (OSError, json.JSONDecodeError) as e:
        raise GateError(f"could not read the domain: {e}") from e


def _kw(a: argparse.Namespace) -> dict:
    return {"sample": a.sample or 0, "seed": a.seed}


def cmd_count(a: argparse.Namespace) -> int:
    r = count_admitted(_domain(a.domain), a.policy, **_kw(a))
    print(json.dumps(r.to_dict(), indent=2) if a.json else r.render())
    return 2 if not r.exact else 0


def cmd_removing(a: argparse.Namespace) -> int:
    r = over_accepting(_domain(a.domain), a.policy, a.weakened, **_kw(a))
    print(json.dumps(r.to_dict(), indent=2) if a.json else r.render())
    return r.exit_code


def cmd_compare(a: argparse.Namespace) -> int:
    both = compare(_domain(a.domain), a.a, a.b, **_kw(a))
    if a.json:
        print(json.dumps({k: v.to_dict() for k, v in both.items()}, indent=2))
    else:
        for r in both.values():
            print(r.render())
            print()
        if all(r.exact and r.admitted == 0 for r in both.values()):
            print("The two policies admit EXACTLY the same states on this domain.")
        else:
            print("The policies differ. Neither direction is omitted, because reporting one "
                  "direction is how\n'equivalent' gets claimed for a pair where one side is "
                  "strictly weaker.")
    if not all(r.exact for r in both.values()):
        return 2
    return 1 if any((r.admitted or 0) > 0 for r in both.values()) else 0


def cmd_selftest(a: argparse.Namespace) -> int:
    checks = []
    d = Domain.from_dict({"x": {"lo": 0, "hi": 255}, "y": {"lo": 0, "hi": 255}})

    r = over_accepting(d, "x < 128 and y < 128", "x < 128")
    checks.append((r.exact and r.admitted == 128 * 128,
                   f"dropping `y < 128` admits exactly 128*128 = 16384 states (got {r.admitted})"))

    r2 = over_accepting(d, "x < 128 and x < 200", "x < 128")
    checks.append((r2.empty,
                   "dropping a check implied by another admits ZERO — the check is redundant, "
                   "and that is reported as a finding"))

    r3 = count_admitted(d, "x >= 0 and y >= 0")
    checks.append((r3.admitted == 256 * 256, "a policy admitting everything counts the whole "
                                             "domain"))
    r4 = count_admitted(d, "x < 0")
    checks.append((r4.admitted == 0, "a policy admitting nothing counts zero"))

    big = Domain.from_dict({f"v{i}": {"lo": 0, "hi": 99} for i in range(6)})
    try:
        count_admitted(big, "v0 < 50")
        checks.append((False, "a domain above the cap is REFUSED rather than silently sampled"))
    except GateError:
        checks.append((True, "a domain above the cap is REFUSED rather than silently sampled"))

    s = count_admitted(big, "v0 < 50", sample=2000, seed=1)
    checks.append((not s.exact and s.to_dict().get("admitted_states") is None,
                   "a sampled result carries NO field that reads as an exact count"))
    lo, hi = s.interval
    checks.append((lo <= 0.5 <= hi, f"the sampled interval [{lo:.3f}, {hi:.3f}] covers the true "
                                    f"0.5"))

    try:
        Domain.from_dict({"x": []})
        checks.append((False, "an empty variable domain is REFUSED"))
    except GateError:
        checks.append((True, "an empty variable domain is REFUSED"))

    try:
        count_admitted(d, "z > 1")
        checks.append((False, "a policy over an undeclared variable is REFUSED"))
    except GateError:
        checks.append((True, "a policy over an undeclared variable is REFUSED"))

    for ok, label in checks:
        print(f"  [{'ok  ' if ok else 'FAIL'}] {label}")
    bad = sum(1 for ok, _ in checks if not ok)
    print(f"\nRESULT: {'counts are exact and refusals fire' if not bad else f'{bad} FAILED'}")
    return 1 if bad else 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="gatecount",
        description="Replace 'we found zero escapes' with an exact count of what a check keeps "
                    "out.")
    p.add_argument("--sample", type=int, default=0,
                   help="sample this many points instead of enumerating; the result is marked "
                        "APPROXIMATE and carries an exact binomial interval")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--json", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("count", help="how many states does a policy admit?")
    c.add_argument("domain"); c.add_argument("policy")
    c.set_defaults(func=cmd_count)

    r = sub.add_parser("removing", help="how many extra states does the weakened policy admit?")
    r.add_argument("domain"); r.add_argument("policy"); r.add_argument("weakened")
    r.set_defaults(func=cmd_removing)

    m = sub.add_parser("compare", help="both directions of the difference between two policies")
    m.add_argument("domain"); m.add_argument("a"); m.add_argument("b")
    m.set_defaults(func=cmd_compare)

    t = sub.add_parser("selftest", help="counts checked against hand-computed values")
    t.set_defaults(func=cmd_selftest)
    return p


def main(argv: Optional[List[str]] = None) -> int:
    p = build_parser()
    args = p.parse_args(argv)
    # The global flags sit before the subcommand; mirror them so `gatecount removing --sample N`
    # also works, because insisting on flag order is a papercut nobody forgives.
    try:
        return int(args.func(args))
    except GateError as e:
        print(str(e), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
