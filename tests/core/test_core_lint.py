"""D-AGNOSTIC lint: core/ must not contain provider vocabulary, values, units, prices or URLs.

Implements lint rules L1-L8, L11, L12 from the design. Not yet implemented: L9 (numeric-literal
allowlist) and L10 (AST check for branching on vocabulary); the scramble test covers L10 behaviourally.
"""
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
