"""gatecount — how many states does removing this check admit?

    from gatecount import Domain, over_accepting

    d = Domain.from_dict({"x": {"lo": 0, "hi": 255}, "y": {"lo": 0, "hi": 255}})
    r = over_accepting(d, "x < 128 and y < 128", "x < 128")
    r.admitted        # 16384 -- exact, not sampled
    r.exact           # True
"""
from .core import (EXACT, SAMPLED, CountResult, Domain, GateError, count_admitted, clopper_pearson,
                   compare, over_accepting)
from .expr import ParseError, parse

__version__ = "0.1.0"
__all__ = ["Domain", "CountResult", "GateError", "ParseError", "parse", "count_admitted",
           "over_accepting", "compare", "clopper_pearson", "EXACT", "SAMPLED", "__version__"]
