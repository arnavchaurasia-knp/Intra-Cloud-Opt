"""Scramble test (name-blindness): renaming every provider token must not change the result.

Rename offer refs, region refs, variant values and categorical capability values with a bijection.
Ranks, statuses and money must be identical modulo the renaming. A difference means core compared
against a provider name somewhere.
"""
import dataclasses
import unittest

from adapters.acme.catalog import build_catalog
from core.ontology.v0 import DIMENSIONS, Kind
from core.sweep.sweep import Availability, sweep
from tests.core.helpers import block_usage, vm_usage


class Scrambler:
    def __init__(self, prefix="zz"):
        self.seen, self.prefix = {}, prefix

    def __call__(self, v):
        return self.seen.setdefault(v, f"{self.prefix}{len(self.seen):03d}_{v[::-1]}")


def scramble_catalog(cat, f):
    def caps(c):
        return {k: (f(v) if DIMENSIONS[k].kind is Kind.CATEGORY else v) for k, v in c.items()}
    offers = tuple(dataclasses.replace(
        o, offer_ref=f(o.offer_ref), region_ref=f(o.region_ref),
        variant={k: f(v) for k, v in o.variant.items()}, caps=caps(o.caps)) for o in cat.offers)
    return dataclasses.replace(cat, offers=offers)


def scramble_usage(u, f):
    return dataclasses.replace(
        u, offer_ref=f(u.offer_ref), region_ref=f(u.region_ref),
        variant={k: f(v) for k, v in u.variant.items()},
        capabilities={k: (f(v) if k in DIMENSIONS and DIMENSIONS[k].kind is Kind.CATEGORY else v)
                      for k, v in u.capabilities.items()})


def summary(res, unmap):
    return (res.status.value, res.current,
            [(unmap(c.offer_ref), c.total, [(a.dim, a.units) for a in c.addbacks]) for c in res.ranked],
            sorted((unmap(r.offer_ref), r.gate, r.kind.value, r.potential, r.potential_saving) for r in res.rejected),
            [(unmap(c.offer_ref), c.effort, c.confidence, c.saving) for c in res.ranked],
            unmap(res.best.offer_ref) if res.best else None)


class Scramble(unittest.TestCase):
    def check(self, usage, **kw):
        cat = build_catalog()
        f = Scrambler()
        s_cat, s_usage = scramble_catalog(cat, f), scramble_usage(usage, f)
        inverse = {v: k for k, v in f.seen.items()}
        av = lambda ref, region: Availability.YES
        plain = summary(sweep(usage, cat, av, **kw), lambda x: x)
        scr = summary(sweep(s_usage, s_cat, av, **kw), lambda x: inverse[x])
        self.assertEqual(plain, scr)

    def test_vm_strict(self):
        self.check(vm_usage())

    def test_vm_fit_with_assertion(self):
        self.check(vm_usage(assertions={"isa_compatible"}), equivalence="fit")

    def test_block_with_addback(self):
        self.check(block_usage())


if __name__ == "__main__":
    unittest.main()
