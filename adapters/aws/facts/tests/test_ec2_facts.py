"""Tests for the EC2 facts tooling and the committed snapshot (stdlib unittest).

Run from adapters/aws/facts:   python3 -m unittest discover -s tests -v

Three kinds of check:
  1. Parser golden tests on small SYNTHETIC html (same table shapes AWS uses; no AWS content copied).
  2. Snapshot consistency: the committed facts must be exactly what the tool derives from the committed
     per-size CSVs, with the stamps D-FRESHNESS requires.
  3. Cross-check against the draft rules table (zero mismatches) and a D-SWEEP guard (no stored twin lists).
"""
import csv
import json
import re
import sys
import unittest
from pathlib import Path

FACTS = Path(__file__).resolve().parent.parent
RULES = FACTS.parent / 'rules' / 'ec2_equivalence_table.draft.yaml'
sys.path.insert(0, str(FACTS))
import pull_ec2_facts as pf  # noqa: E402


def _rows(path):
    with open(path, newline='') as f:
        return list(csv.DictReader(line for line in f if not line.startswith('#')))


def _split_top(s):
    """Split a YAML-flow body on top-level commas, respecting quotes and brackets."""
    out, depth, instr, cur, i = [], 0, False, [], 0
    while i < len(s):
        c = s[i]
        if instr:
            cur.append(c)
            if c == '\\':
                i += 1
                cur.append(s[i])
            elif c == '"':
                instr = False
        elif c == '"':
            instr = True
            cur.append(c)
        elif c in '[{':
            depth += 1
            cur.append(c)
        elif c in ']}':
            depth -= 1
            cur.append(c)
        elif c == ',' and depth == 0:
            out.append(''.join(cur).strip())
            cur = []
        else:
            cur.append(c)
        i += 1
    if ''.join(cur).strip():
        out.append(''.join(cur).strip())
    return out


def load_family_facts():
    """Parse the generated facts yaml (one flow-map line per family) without a YAML library."""
    fams = {}
    for line in (FACTS / 'ec2_family_facts.draft.yaml').read_text().split('\n'):
        m = re.match(r'^  ([a-z0-9-]+): \{(.*)\}$', line)
        if not m:
            continue
        d = {}
        for part in _split_top(m.group(2)):
            k, _, v = part.partition(': ')
            d[k] = json.loads(v)
        fams[m.group(1)] = d
    return fams


def html_table(h2, header, body):
    cells = lambda r, t: '<tr>' + ''.join(f'<{t}>{c}</{t}>' for c in r) + '</tr>'  # noqa: E731
    return (f'<h2>{h2}</h2><table>{cells(header, "th")}'
            + ''.join(cells(r, 'td') for r in body) + '</table>')


class ParserGolden(unittest.TestCase):
    def setUp(self):
        self.html = ''.join([
            html_table('Instance family summary',
                       ['Instance family', 'Hypervisor', 'Processor type (architecture)'],
                       [['M9', 'Nitro v6', 'Intel (x86_64)'], ['I9', 'Xen *', 'Intel (x86_64)'],
                        ['T9', 'Nitro v6', 'AWS Graviton (arm64)']]),
            html_table('Performance specifications',
                       ['Instance type', 'Memory (GiB)', 'Processor', 'vCPUs', 'CPU cores', 'Threads per core'],
                       [['M9'], ['m9.large', '8.00', 'Intel Xeon Test', '2', '1', '2'],
                        ['m9.metal', '768.00', 'Intel Xeon Test', '192', '96', '2'],
                        ['I9'], ['i9.large', '16.00', 'Intel Xeon Test', '2', '1', '2']]),
            html_table('Network specifications',
                       ['Instance type', 'Baseline / Burst bandwidth (Gbps)'],
                       [['m9.large <sup>1</sup> <sup>2</sup>', '0.75 / 10.0'], ['m9.metal', '25.0 / 25.0']]),
            html_table('Amazon EBS specifications',
                       ['Instance type', 'bw', 'tp', 'iops'],
                       [['m9.large 1', '650.00 / 4750.00', '81.25 / 593.75', '3600.00 / 18750.00']]),
            html_table('Instance store specifications',
                       ['Instance type', 'vols', 'type', 'iops'],
                       [['i9.large', '1 x 75 GB', 'NVMe SSD', '30,000 / 15,000']]),
        ])

    def test_family_rows_and_footnotes(self):
        fam, types = pf.parse_category_page(self.html, 'gp')
        self.assertEqual(set(types), {'m9.large', 'm9.metal', 'i9.large'})  # 'M9' family rows are not types
        self.assertEqual(fam['i9']['hypervisor'], 'Xen *')
        m = types['m9.large']
        self.assertEqual((m['vcpus'], m['cores'], m['threads_per_core'], m['memory_gib']), ('2', '1', '2', '8.00'))
        self.assertEqual((m['net_baseline_gbps'], m['net_burst_gbps']), ('0.75', '10.0'))
        self.assertEqual((m['ebs_bw_base_mbps'], m['ebs_iops_max']), ('650.00', '18750.00'))
        self.assertEqual(types['i9.large']['store_volumes'], '1 x 75 GB')

    def test_derive_families(self):
        fam, types = pf.parse_category_page(self.html, 'gp')
        rows = []
        for t in types.values():
            s = fam[t['family']]
            t['hypervisor'], t['processor_type'] = s['hypervisor'], s['processor_type']
            rows.append(t)
        f = pf.derive_families(rows, [], {'m9': {}})
        self.assertEqual(f['m9']['hypervisor'], 'nitro_v6')
        self.assertTrue(f['m9']['has_metal'])
        self.assertEqual(f['m9']['intent'], 'high_frequency')
        self.assertTrue(f['i9']['hypervisor_footnote'])
        self.assertEqual(f['i9']['hypervisor'], 'xen')
        self.assertTrue(f['i9']['local_storage'])
        self.assertEqual(f['i9']['intent'], 'general')  # synthetic page is 'gp': intent follows the AWS category page


class CommittedSnapshot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.specs = _rows(FACTS / 'ec2_instance_specs.draft.csv')
        cls.burst = _rows(FACTS / 'ec2_burstable_credits.draft.csv')
        cls.facts = load_family_facts()
        cls.hf = json.loads((FACTS / 'ec2_high_frequency.draft.json').read_text())['families']

    def test_facts_equal_derivation_from_committed_csv(self):
        rows = [dict(r) for r in self.specs]
        derived = pf.derive_families(rows, self.burst, self.hf)
        self.assertEqual(set(derived), set(self.facts))
        for fam, d in derived.items():
            self.assertEqual(d, self.facts[fam], fam)

    def test_stamps(self):
        text = (FACTS / 'ec2_family_facts.draft.yaml').read_text()
        self.assertRegex(text, r'pulled_on: "\d{4}-\d{2}-\d{2}"')
        self.assertRegex(text, r'spec_table_version: "[0-9a-f]{16}"')
        shas = re.findall(r'sha256: "([0-9a-f]{64})"', text)
        self.assertEqual(len(shas), len(pf.CATEGORY_PAGES) + 1)  # category pages + burstable page
        for slug in pf.CATEGORY_PAGES:
            self.assertIn(pf.BASE + slug + '.html', text)
        self.assertIn(pf.BURST_URL, text)

    def test_size(self):
        self.assertGreaterEqual(len(self.specs), 1400)
        self.assertGreaterEqual(len(self.facts), 200)
        self.assertEqual(sorted({b['instance_type'].split('.')[0] for b in self.burst}),
                         ['t2', 't3', 't3a', 't4g', 't8i', 't9g'])

    def test_previously_unverified_values_now_filled(self):
        expect = {'m6in': 'nitro_v4', 'm8in': 'nitro_v6', 'm8id': 'nitro_v6', 'm7gd': 'nitro_v4', 'c6in': 'nitro_v4',
                  'c8ine': 'nitro_v6', 'r6in': 'nitro_v4', 'r8in': 'nitro_v6', 'r8id': 'nitro_v6'}
        for fam, hv in expect.items():
            self.assertEqual(self.facts[fam]['hypervisor'], hv, fam)
        self.assertTrue(self.facts['m8id']['local_storage'])
        self.assertTrue(self.facts['i7i']['local_storage'])
        for fam in ('m4', 'c4', 'r4'):                 # SMT was assumed in the draft, now read from AWS
            self.assertEqual(self.facts[fam]['threads_per_core'], '2', fam)

    def test_burstable_credit_defaults_documented(self):
        for fam in ('t2', 't3', 't3a', 't4g', 't8i', 't9g'):
            self.assertTrue(self.facts[fam]['burstable'], fam)

    def test_high_frequency_flag_matches_evidence_file(self):
        flagged = {f for f, d in self.facts.items() if d.get('intent') == 'high_frequency'}
        self.assertEqual(flagged, set(self.hf))
        for fam, ev in self.hf.items():
            self.assertTrue(ev['source_url'].startswith('https://aws.amazon.com/'), fam)

    def test_intent_profile(self):
        allowed = {'general', 'compute', 'memory', 'storage', 'accelerated', 'hpc', 'high_frequency'}
        self.assertEqual({d['intent'] for d in self.facts.values()}, allowed)
        for fam, want in {'m5': 'general', 'c5': 'compute', 'r5': 'memory', 'i3': 'storage',
                          'm5zn': 'high_frequency', 'z1d': 'high_frequency'}.items():
            self.assertEqual(self.facts[fam]['intent'], want, fam)

    def test_sources_manifest_matches_stamps(self):
        man = json.loads((FACTS / 'SOURCES.json').read_text())
        text = (FACTS / 'ec2_family_facts.draft.yaml').read_text()
        self.assertIn(f'spec_table_version: "{man["spec_table_version"]}"', text)
        for e in man['sources']:
            self.assertEqual(set(e), {'slug', 'url', 'retrieved_at', 'sha256', 'bytes'})
            self.assertIn(e['sha256'], text)
        self.assertEqual(man['parser']['script'], 'pull_ec2_facts.py')

    def test_check_drift_detects_changed_page(self):
        import tempfile
        man = FACTS / 'SOURCES.json'
        same = {e['slug']: e['sha256'] for e in json.loads(man.read_text())['sources']}
        self.assertEqual(pf.check_drift({}, same, man), [])
        changed = dict(same, gp='0' * 64)
        self.assertEqual(pf.check_drift({}, changed, man), ['gp'])

    def test_no_decisions_in_facts(self):
        text = (FACTS / 'ec2_family_facts.draft.yaml').read_text()
        for word in ('twins', 'excluded', 'expected', 'recommend'):
            self.assertNotIn(word, text)


def draft_table_families():
    """Per-family facts as written in the draft rules table (regex reader; no YAML library)."""
    lines = RULES.read_text().split('\n')
    fams, cur = {}, None
    for ln in lines:
        m = re.match(r'^  ([a-z0-9-]+):\s*(\{.*)?$', ln)
        if m and not ln.startswith('   '):
            cur = m.group(1)
            fams[cur] = ln if m.group(2) else ''
        elif cur and re.match(r'^    [a-z_]+:', ln):
            fams[cur] += '\n' + ln
        elif cur and ln.startswith('     '):
            fams[cur] += '\n' + ln
        elif ln and not ln.startswith((' ', '#')):
            cur = None
    return fams


def _get(blob, key):
    m = re.search(r'(?:^|[\s{,])' + key + r':\s*("[^"]*"|[^,}\n#]+)', blob)
    return m.group(1).strip().strip('"') if m else None


class CrossCheckAgainstDraftRules(unittest.TestCase):
    """The draft rules table's own family facts must agree with AWS's pages (zero mismatches)."""

    def test_zero_mismatches(self):
        facts = load_family_facts()
        compared, bad = 0, []
        for fam, blob in draft_table_families().items():
            if fam not in facts:
                continue
            compared += 1
            f = facts[fam]
            for key, got in (('vendor', f['vendor']), ('arch', f['arch']), ('hypervisor', f['hypervisor'])):
                v = _get(blob, key)
                if v and v != 'UNVERIFIED' and v != got:
                    bad.append((fam, key, v, got))
            ls = _get(blob, 'local_storage')
            if ls in ('true', 'false') and (ls == 'true') != f['local_storage']:
                bad.append((fam, 'local_storage', ls, f['local_storage']))
            bu = _get(blob, 'burstable')
            if bu in ('true', 'false') and (bu == 'true') != f['burstable']:
                bad.append((fam, 'burstable', bu, f['burstable']))
            smt = _get(blob, 'smt')
            if smt in ('vcpu_is_thread', 'vcpu_is_core'):
                want = '2' if smt == 'vcpu_is_thread' else '1'
                if f['threads_per_core'] != want:
                    bad.append((fam, 'smt', smt, f['threads_per_core']))
        self.assertGreaterEqual(compared, 75)
        self.assertEqual(bad, [])


class SweepGuard(unittest.TestCase):
    """D-SWEEP (AGENTS.md section 13): the rules table must not store twin lists."""

    def test_no_stored_twin_lists(self):
        text = RULES.read_text()
        families = text[text.index('\nfamilies:\n'):]
        for key in ('twins', 'excluded', 'expected'):
            self.assertNotRegex(families, r'(?m)(^ +|[ ,{])%s:' % key, key)

    def test_policy_changes_present(self):
        text = RULES.read_text()
        self.assertRegex(text, r'cross_vendor_x86:\n(?:.*\n){0,4}?\s+confidence: safe')
        self.assertIn('target.cpu_sustained', text)
        self.assertNotIn('target.burstable, op: eq', text)
        self.assertIn('applies_when: same_lineage', text)
        self.assertIn('target.intent, op: eq', text)


if __name__ == '__main__':
    unittest.main()


class EraAndFrequencyFacts(unittest.TestCase):
    """Research note L1: the cross-lineage floor reads two adapter facts; these pin their values for the families the note names."""
    def test_freq_class_comes_from_the_naming_rule_z(self):
        from adapters.aws.facts import provider
        for fam in ("m5zn", "z1d", "x2iezn", "m8azn", "x8aedz"):
            self.assertEqual(provider.freq_class(fam), "high", fam)
        for fam in ("m5", "m6a", "m7i-flex", "c5a", "t3a", "m8g", "u-12tb1"):
            self.assertEqual(provider.freq_class(fam), "standard", fam)

    def test_era_rank_defaults_to_the_digit_with_the_cited_overrides(self):
        from decimal import Decimal as D
        from adapters.aws.facts import provider
        era = lambda t: provider.vm_caps(t)["era.rank"]
        self.assertEqual((era("m5.xlarge"), era("m6i.xlarge"), era("m7a.xlarge"), era("m8i.xlarge")), (D(5), D(6), D(7), D(8)))
        for t in ("m5a.xlarge", "r5a.xlarge", "c5a.xlarge", "m5ad.xlarge", "t3a.medium"):
            self.assertEqual(era(t), D("4.5"), t)
        self.assertEqual((era("t3.medium"), era("t4g.medium")), (D(5), D(6)))       # T digits are not processor eras

    def test_a_high_frequency_family_is_its_own_intent_and_lineage(self):
        from adapters.aws.facts import provider
        c = provider.vm_caps("m5zn.xlarge")
        self.assertEqual((c["class.intent"], c["cpu.freq_class"]), ("high_frequency", "high"))
        self.assertTrue(c["lineage.id"].endswith("/high_frequency"))
        self.assertEqual(provider.vm_caps("m8azn.xlarge")["class.intent"], "high_frequency")

    def test_every_override_names_its_reason_and_whether_it_is_verified(self):
        from adapters.aws.facts import provider
        for fam, row in provider._era_overrides().items():
            self.assertIn("reason", row, fam)
            self.assertIn("verified", row, fam)
