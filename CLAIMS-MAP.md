# CLAIMS-MAP — `gatecount`

**Tag: CLEAN.** This package does not practise any claim in the associated patent family.

## The boundary

The nearest claim family concerns **emitting an over-acceptance count as a required certificate
field, and admitting or refusing work on the basis of it.** The count itself is not the claimed
subject matter; the apparatus that acts on the count is.

| `gatecount` does | `gatecount` does not |
|---|---|
| enumerate a declared finite domain | observe or instrument any running system |
| evaluate two predicates at every point | admit, refuse, provision or actuate anything |
| report the exact size of the difference | emit the count as a required field of a signed certificate |
| refuse when the domain is too large | gate a deploy, a merge, or a release on the result |

Its exit code is advisory and nothing in the package consumes it. A user who wires
`gatecount removing` into a pipeline that blocks a release is performing the actuation step
themselves.

## Provenance and attribution

Two files are **vendored from sibling packages by the same author**, with the provenance stated in
each file's header:

- `expr.py` — from `preregister`, so the two packages install independently;
- `stats.py` — from `abstain-bench`. This one was rewritten from scratch first, and the rewrite
  was wrong: it omitted the symmetry transform in the incomplete-beta continued fraction, so the
  upper bound of a balanced interval came back as 1.000 instead of 0.522. It is vendored rather
  than retyped, and a test pins it against SciPy.

The counting core is **original to this package**: exhaustive enumeration over a declared finite
domain. No external model counter, SAT solver or decision-diagram library is used, imported, or
required.
