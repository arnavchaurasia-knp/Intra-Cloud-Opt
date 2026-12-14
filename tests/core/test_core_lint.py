"""D-AGNOSTIC lint: core/ must not contain provider vocabulary, values, units, prices or URLs.

Implements lint rules L1-L12 from the design. L9 (numeric literals) and L10 (branching on vocabulary) are AST checks;
the scramble test covers L10 behaviourally as well.
"""
import ast
import re
import unittest
from pathlib import Path

CORE = Path(__file__).resolve().parents[2] / "core"

# Pre-existing violations, tracked here so the lint can be strict for everything new.
KNOWN_VIOLATIONS: dict = {}

RULES = {
    "L1 provider names": r"\b(aws|amazon|ec2|ebs|rds|aurora|elasticache|s3|gcp|google|gce|azure|oci|oracle|graviton|nitro|xen)\b",
    "L2 region codes": r"\b[a-z]{2}-[a-z]+-\d\b|\b[a-z]+-[a-z]+\d\b",
    "L3 instance tokens": r"\b[a-z]\d+[a-z-]*\.(nano|micro|small|medium|\d*x?large|metal)\b|\bdb\.|\bcache\.|\bt\d[ag]?\b",
    "L4 volume names": r"\b(gp2|gp3|io1|io2|st1|sc1|pd-ssd|hyperdisk|standard_ia|glacier)\b",
    "L5 billing tokens": r"BoxUsage|VolumeUsage|CPUCredits|InstanceUsage|ExtendedSupport|IdleAddress|RunInstances|TimedStorage",
    "L6 bill columns": r"line_item_|pricing/|product/|reservation_|savings_plan_|bill_billing_",
    "L7 published units": r"\b(Hrs|GB-Mo|GiBps-mo|IOPS-Mo|vCPU-Hours)\b",
    "L8 currency": r"usd|\"\\$\"|'\\$'",
    "L11 urls": r"https?://",
}
IMPORT_ADAPTER = re.compile(r"^\s*(from|import)\s+adapters\b", re.M)


# L9: a numeric literal other than 0 and 1 in core must be structural (a byte count, a column position, a formatting width),
# never a provider fact (an IOPS figure, a month length, a discount). Each allowance names the file, the values and why.
L9_ALLOWED = {
    "coverage.py": {2},                  # half a cent: the reconciliation tolerance is "to the cent"
    "assertions/store.py": {2},          # JSON indent width
    "assume/parameters.py": {2},         # JSON indent width
    "sweep/sweep.py": {128},             # a memory bound on the gate memo (how many distinct sources are remembered), not a provider fact
    "route/sniff.py": {1024, 64, 6, 3, 4, 2, 8},   # sniff window sizes and header-row positions, all about the FILE, not the provider
}


def core_files():
    return [p for p in CORE.rglob("*.py") if "__pycache__" not in p.parts]


class CoreLint(unittest.TestCase):
    def test_no_provider_vocabulary_in_core(self):
        bad = []
        for p in core_files():
            rel = str(p.relative_to(CORE))
            if rel in KNOWN_VIOLATIONS:
                continue
            text = p.read_text()
            for name, rx in RULES.items():
                flags = 0 if name.startswith("L5") else re.I
                for m in re.finditer(rx, text, flags):
                    bad.append(f"{rel}: {name}: {m.group(0)!r}")
            if IMPORT_ADAPTER.search(text):
                bad.append(f"{rel}: L12 imports from adapters")
        self.assertEqual(bad, [])

    def test_l9_no_numeric_provider_facts_in_core(self):
        bad = []
        for p in core_files():
            rel = p.relative_to(CORE).as_posix()
            for n in ast.walk(ast.parse(p.read_text())):
                if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool) \
                        and n.value not in (0, 1) and n.value not in L9_ALLOWED.get(rel, set()):
                    bad.append(f"{rel}:{n.lineno}: L9 numeric literal {n.value!r}")
        self.assertEqual(bad, [])

    def test_l10_no_branching_on_service_class_or_dimension_ids(self):
        """Comparing a value to a literal service-class id or dimension id would hard-wire a vocabulary into logic; the
        ontology module that DEFINES them is the one place such literals live (as data, not as a comparison)."""
        from core.ontology.v0 import DIMENSIONS
        ids = set(DIMENSIONS) | {"compute.vm", "storage.block"}
        provider = re.compile(RULES["L1 provider names"], re.I)
        bad = []
        for p in core_files():
            for n in ast.walk(ast.parse(p.read_text())):
                if not isinstance(n, ast.Compare):
                    continue
                for c in [n.left, *n.comparators]:
                    vals = [c.value] if isinstance(c, ast.Constant) else [e.value for e in getattr(c, "elts", [])
                                                                          if isinstance(e, ast.Constant)]
                    for v in vals:
                        if isinstance(v, str) and (v in ids or provider.search(v)):
                            bad.append(f"{p.relative_to(CORE).as_posix()}:{n.lineno}: L10 compares against {v!r}")
        self.assertEqual(bad, [])

    def test_known_violations_still_exist(self):
        """A fixed violation must be removed from the list, so the lint tightens over time."""
        for rel in KNOWN_VIOLATIONS:
            self.assertTrue((CORE / rel).exists(), f"{rel} is gone; delete it from KNOWN_VIOLATIONS")

    def test_lint_actually_detects(self):
        self.assertTrue(re.search(RULES["L1 provider names"], "uses EC2 here", re.I))
        self.assertTrue(re.search(RULES["L3 instance tokens"], "m5.xlarge", re.I))
        self.assertTrue(re.search(RULES["L8 currency"], "price_usd", re.I))


if __name__ == "__main__":
    unittest.main()
