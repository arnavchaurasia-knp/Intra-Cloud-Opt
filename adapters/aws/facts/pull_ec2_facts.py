#!/usr/bin/env python3
"""Pull EC2 instance facts from AWS's official spec pages and derive per-family facts (DRAFT).

Facts only: no twin lists, no recommendations (D-SWEEP, AGENTS.md section 13). Twinning is computed
at run time from the Price List. A new family (m9i, ...) is picked up by re-running this script with
zero edits.

Sources (official AWS pages):
  https://docs.aws.amazon.com/ec2/latest/instancetypes/{gp,co,mo,so,ac,hpc,pg}.html
  https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/burstable-credits-baseline-concepts.html
Each run stamps the pull date, every source URL and the SHA-256 of every page it read, plus a
`spec_table_version` (hash over the page hashes) so a refresh is detectable (D-FRESHNESS). AWS
publishes no version number for these pages, so the content hash is the version.

Usage (stdlib only):
  python3 pull_ec2_facts.py                      # fetch pages into --cache, write outputs next to this file
  python3 pull_ec2_facts.py --offline            # rebuild from the cached HTML only (no network)
  python3 pull_ec2_facts.py --pulled-on 2026-12-09
  python3 pull_ec2_facts.py --check              # re-pull, diff hashes against SOURCES.json, write nothing
"""
from __future__ import annotations

import argparse
import collections
import csv
import datetime
import hashlib
import json
import re
import sys
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))      # this file is also run as a plain script
from core.paths import safe_path                                    # noqa: E402

HERE = Path(__file__).resolve().parent
BASE = 'https://docs.aws.amazon.com/ec2/latest/instancetypes/'
CATEGORY_PAGES = ['gp', 'co', 'mo', 'so', 'ac', 'hpc', 'pg']
BURST_SLUG = 'burstable-credits-baseline-concepts'
BURST_URL = 'https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/' + BURST_SLUG + '.html'
UA = 'Mozilla/5.0 (compatible; intra-cloud-opt-facts/0.1)'

TYPE_RE = re.compile(r'^([a-z][a-z0-9-]*)\.([a-z0-9-]+)\b')
SECTIONS = ('Performance specifications', 'Network specifications',
            'Amazon EBS specifications', 'Instance store specifications')

SPEC_COLS = ['instance_type', 'family', 'size', 'docs_page', 'hypervisor', 'processor_type', 'processor', 'vcpus',
             'cores', 'threads_per_core', 'memory_gib', 'net_baseline_gbps', 'net_burst_gbps', 'ebs_bw_base_mbps',
             'ebs_bw_max_mbps', 'ebs_tp_base_mbs', 'ebs_tp_max_mbs', 'ebs_iops_base', 'ebs_iops_max',
             'store_volumes', 'store_type', 'store_iops']
BURST_COLS = ['instance_type', 'credits_earned_per_hour', 'max_accrued_credits', 'vcpus', 'baseline_util_pct_per_vcpu']


# --------------------------------------------------------------------------------------
# HTML tables
# --------------------------------------------------------------------------------------
class _Tables(HTMLParser):
    """Collect (preceding h2 title, rows) for every table. Rows are lists of cell text."""

    def __init__(self) -> None:
        super().__init__()
        self.tables: list[tuple[str, list[list[str]]]] = []
        self._in_h2 = False
        self._h2 = ''
        self._rows: list[list[str]] | None = None
        self._row: list[str] | None = None
        self._cell: list[str] | None = None
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'):
            self._skip += 1
        elif tag == 'h2':
            self._in_h2, self._h2 = True, ''
        elif tag == 'table':
            self._rows = []
            self.tables.append((self._h2.strip(), self._rows))
        elif tag == 'tr' and self._rows is not None:
            self._row = []
        elif tag in ('td', 'th') and self._row is not None:
            self._cell = []
        elif tag == 'sup' and self._cell is not None:
            self._cell.append(' ')  # keep footnote markers apart from the value

    def handle_endtag(self, tag):
        if tag in ('script', 'style'):
            self._skip -= 1
        elif tag == 'h2':
            self._in_h2 = False
        elif tag in ('td', 'th') and self._cell is not None and self._row is not None:
            self._row.append(re.sub(r'\s+', ' ', ''.join(self._cell)).strip())
            self._cell = None
        elif tag == 'tr' and self._row is not None and self._rows is not None:
            self._rows.append(self._row)
            self._row = None
        elif tag == 'table':
            self._rows = None

    def handle_data(self, data):
        if self._skip:
            return
        if self._in_h2:
            self._h2 += data
        if self._cell is not None:
            self._cell.append(data)


def read_tables(html: str):
    p = _Tables()
    p.feed(html)
    return p.tables


def _num(s: str) -> str:
    m = re.search(r'-?\d[\d,]*\.?\d*', s or '')
    return m.group(0).replace(',', '') if m else ''


def _pair(s: str) -> tuple[str, str]:
    a, _, b = (s or '').partition('/')
    return _num(a), _num(b)


def parse_category_page(html: str, page: str):
    """Return (family summary dict, instance-type rows dict) for one AWS category page."""
    fam: dict[str, dict] = {}
    types: dict[str, dict] = {}
    for title, rows in read_tables(html):
        if not rows:
            continue
        if title == 'Instance family summary':
            for r in rows[1:]:
                if len(r) >= 3:
                    fam[r[0].lower()] = {'hypervisor': r[1], 'processor_type': r[2]}
            continue
        if title not in SECTIONS:
            continue
        for r in rows[1:]:
            m = TYPE_RE.match(r[0]) if len(r) >= 2 else None
            if not m:
                continue
            d = types.setdefault(m.group(0), {'instance_type': m.group(0), 'family': m.group(1),
                                              'size': m.group(2), 'docs_page': page})
            if title == SECTIONS[0]:
                d.update(memory_gib=_num(r[1]), processor=r[2], vcpus=_num(r[3]), cores=_num(r[4]),
                         threads_per_core=_num(r[5]))
            elif title == SECTIONS[1]:
                base, burst = _pair(r[1])
                d.update(net_baseline_gbps=base, net_burst_gbps=burst)
            elif title == SECTIONS[2]:
                (b0, b1), (t0, t1), (i0, i1) = _pair(r[1]), _pair(r[2]), _pair(r[3])
                d.update(ebs_bw_base_mbps=b0, ebs_bw_max_mbps=b1, ebs_tp_base_mbs=t0, ebs_tp_max_mbs=t1,
                         ebs_iops_base=i0, ebs_iops_max=i1)
            else:
                d.update(store_volumes=r[1], store_type=r[2], store_iops=r[3])
    return fam, types


def parse_burstable(html: str):
    out = []
    for _title, rows in read_tables(html):
        if rows and any('baseline' in h.lower() for h in rows[0]):
            for r in rows[1:]:
                if len(r) >= 5 and re.match(r'^t\d', r[0]):
                    out.append({'instance_type': r[0], 'credits_earned_per_hour': r[1].replace(',', ''),
                                'max_accrued_credits': r[2].replace(',', ''), 'vcpus': r[3],
                                'baseline_util_pct_per_vcpu': re.sub(r'[^0-9.]', '', r[4])})
    return out


# --------------------------------------------------------------------------------------
# Derive per-family facts
# --------------------------------------------------------------------------------------
def _vendor(processor_type: str) -> str:
    p = processor_type.lower()
    if 'graviton' in p:
        return 'aws_graviton'
    for key in ('intel', 'amd', 'apple', 'nvidia'):
        if p.startswith(key):
            return key
    return p.split(' ')[0]


def _hypervisor(raw: str):
    star = '*' in raw
    return raw.replace('*', '').strip().lower().replace(' ', '_'), star


# AWS category page -> intent profile. 'pg' (previous generation) has no intent of its own: families keep
# the profile of their class letter, so it is resolved from the class letter below.
INTENT_BY_PAGE = {'gp': 'general', 'co': 'compute', 'mo': 'memory', 'so': 'storage', 'ac': 'accelerated', 'hpc': 'hpc'}
PARSER_VERSION = '0.2'
PG_INTENT_BY_CLASS = {'m': 'general', 't': 'general', 'a': 'general', 'c': 'compute', 'r': 'memory', 'x': 'memory', 'z': 'memory', 'u': 'memory', 'i': 'storage', 'd': 'storage', 'h': 'storage', 'g': 'accelerated', 'p': 'accelerated', 'f': 'accelerated'}


def derive_families(rows: list[dict], burst: list[dict], high_freq: dict) -> dict:
    by: dict[str, list[dict]] = collections.defaultdict(list)
    for r in rows:
        by[r['family']].append(r)
    burst_fams = {b['instance_type'].split('.')[0] for b in burst}
    facts = {}
    for fam, rs in sorted(by.items()):
        hv, star = _hypervisor(rs[0]['hypervisor'])
        tpc = sorted({r.get('threads_per_core', '') for r in rs})
        stores = sorted({r.get('store_type', '') for r in rs if r.get('store_volumes')})
        gen = re.match(r'^[a-z]+(\d+)', fam)
        arch = re.search(r'\(([^)]+)\)', rs[0]['processor_type'])
        d = dict(
            vendor=_vendor(rs[0]['processor_type']), arch=arch.group(1) if arch else '',
            hypervisor=hv, hypervisor_footnote=star,
            threads_per_core=tpc[0] if len(tpc) == 1 else 'mixed:' + '/'.join(tpc),
            local_storage=bool(stores), local_storage_types=stores,
            burstable=fam in burst_fams, previous_generation=(rs[0]['docs_page'] == 'pg'),
            generation=int(gen.group(1)) if gen else None,
            processors=sorted({r.get('processor', '') for r in rs}), sizes=len(rs),
            has_metal=any(r['size'].startswith('metal') for r in rs), docs_page=rs[0]['docs_page'])
        # intent profile (design review): general / compute / memory / storage / accelerated / hpc come from the
        # AWS category page; high_frequency overrides it for families AWS markets on a much higher sustained clock.
        d['intent'] = 'high_frequency' if fam in high_freq else INTENT_BY_PAGE.get(rs[0]['docs_page']) or PG_INTENT_BY_CLASS.get(re.match(r'^[a-z]+', fam).group(0), 'general')
        facts[fam] = d
    return facts


# --------------------------------------------------------------------------------------
# I/O
# --------------------------------------------------------------------------------------
def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310 (fixed https URLs above)
        return r.read()


def load_pages(cache: Path, offline: bool):
    """Return {slug: (url, bytes)}; fetch into the cache unless offline."""
    cache.mkdir(parents=True, exist_ok=True)
    wanted = {p: BASE + p + '.html' for p in CATEGORY_PAGES}
    wanted[BURST_SLUG] = BURST_URL
    pages = {}
    for slug, url in wanted.items():
        f = cache / (slug + '.html')
        if not offline:
            f.write_bytes(fetch(url))
        if not f.exists():
            sys.exit(f'missing cached page {f} (run without --offline first)')
        pages[slug] = (url, f.read_bytes())
    return pages


def j(v) -> str:
    return json.dumps(v, ensure_ascii=False)


def build(pages: dict, pulled_on: str, high_freq: dict):
    rows_by_type: dict[str, dict] = {}
    fam_summary: dict[str, dict] = {}
    for slug in CATEGORY_PAGES:
        fs, ts = parse_category_page(pages[slug][1].decode('utf8'), slug)
        for k, v in fs.items():
            fam_summary.setdefault(k, v)
        for k, v in ts.items():
            rows_by_type.setdefault(k, {}).update(v)
    rows = []
    for t in sorted(rows_by_type.values(), key=lambda x: (x['family'], x['instance_type'])):
        s = fam_summary.get(t['family'], {})
        t['hypervisor'], t['processor_type'] = s.get('hypervisor', ''), s.get('processor_type', '')
        rows.append(t)
    burst = parse_burstable(pages[BURST_SLUG][1].decode('utf8'))
    facts = derive_families(rows, burst, high_freq)
    hashes = {slug: hashlib.sha256(b).hexdigest() for slug, (_u, b) in pages.items()}
    version = hashlib.sha256(''.join(hashes[k] for k in sorted(hashes)).encode()).hexdigest()[:16]
    return rows, burst, facts, hashes, version


def write_outputs(out: Path, pages, rows, burst, facts, hashes, version, pulled_on, high_freq):
    stamp = [f'# Source pages, pulled {pulled_on}; spec_table_version {version} (hash over the page hashes below).']
    for slug, (url, _b) in sorted(pages.items()):
        stamp.append(f'#   {url}  sha256={hashes[slug]}')
    with open(out / 'ec2_instance_specs.draft.csv', 'w', newline='') as f:
        f.write('\n'.join(stamp) + '\n# Blank cell = AWS publishes no value for it.\n')
        w = csv.DictWriter(f, SPEC_COLS, extrasaction='ignore')
        w.writeheader()
        w.writerows(rows)
    with open(out / 'ec2_burstable_credits.draft.csv', 'w', newline='') as f:
        f.write(f'# Source: {BURST_URL}  sha256={hashes[BURST_SLUG]}, pulled {pulled_on}\n')
        w = csv.DictWriter(f, BURST_COLS)
        w.writeheader()
        w.writerows(burst)
    with open(out / 'ec2_family_facts.draft.yaml', 'w') as f:
        f.write('# EC2 per-family FACTS (DRAFT). Facts only: no twin lists, no decisions (D-SWEEP, AGENTS.md section 13).\n')
        f.write('# Generated by pull_ec2_facts.py. Do not hand-edit; re-run it. Per-size numbers: ec2_instance_specs.draft.csv.\n')
        f.write('# Not published by AWS as a number, so NOT here: per-core speed or clock. high_frequency is a flag taken from\n')
        f.write('# ec2_high_frequency.draft.json (families AWS states a much higher sustained clock for); absence = not flagged.\n')
        f.write('# Twinning is computed at run time from the Price List.\n')
        f.write('schema_version: "0.1-draft"\n')
        f.write(f'pulled_on: {j(pulled_on)}\n')
        f.write(f'spec_table_version: {j(version)}\n')
        f.write('sources:\n')
        for slug, (url, _b) in sorted(pages.items()):
            f.write(f'  - {{url: {j(url)}, sha256: {j(hashes[slug])}}}\n')
        f.write(f'parser_version: {j(PARSER_VERSION)}\n')
        f.write(f'high_frequency_source: {j(high_freq.get("_source", "ec2_high_frequency.draft.json"))}\n')
        f.write('families:\n')
        for fam, d in facts.items():
            f.write(f'  {fam}: {{' + ', '.join(f'{k}: {j(v)}' for k, v in d.items()) + '}\n')


def manifest(pages, hashes, version, pulled_on) -> dict:
    """SOURCES.json content: one entry per source page (D-FRESHNESS, design review)."""
    return {
        'spec_table_version': version,
        'parser': {'script': 'pull_ec2_facts.py', 'version': PARSER_VERSION,
                   'sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()},
        'sources': [{'slug': slug, 'url': url, 'retrieved_at': pulled_on, 'sha256': hashes[slug], 'bytes': len(b)}
                    for slug, (url, b) in sorted(pages.items())],
    }


def check_drift(pages, hashes, committed: Path) -> list[str]:
    """Compare freshly fetched page hashes with the committed SOURCES.json; return the changed slugs."""
    old = {e['slug']: e['sha256'] for e in json.loads(committed.read_text())['sources']}
    return sorted(s for s in set(old) | set(hashes) if old.get(s) != hashes.get(s))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--cache', type=Path, default=HERE / '.cache', help='where fetched HTML is kept (git-ignored)')
    ap.add_argument('--out', type=Path, default=HERE)
    ap.add_argument('--offline', action='store_true', help='use the cached HTML only')
    ap.add_argument('--check', action='store_true',
                    help='re-fetch every page, diff against SOURCES.json, write nothing; exit 1 if any page changed')
    ap.add_argument('--pulled-on', default=datetime.date.today().isoformat())
    a = ap.parse_args(argv)
    a.cache, a.out = safe_path(a.cache), safe_path(a.out)
    hf = json.loads((HERE / 'ec2_high_frequency.draft.json').read_text())
    high_freq = dict(hf['families'])
    high_freq['_source'] = 'ec2_high_frequency.draft.json'
    pages = load_pages(a.cache, a.offline)
    rows, burst, facts, hashes, version = build(pages, a.pulled_on, high_freq)
    if a.check:
        changed = check_drift(pages, hashes, a.out / 'SOURCES.json')
        if changed:
            print('AWS spec pages changed since the committed snapshot: ' + ', '.join(changed))
            print('Re-run without --check, review the diff of the generated files, then commit.')
            return 1
        print('no drift: all source page hashes match SOURCES.json')
        return 0
    write_outputs(a.out, pages, rows, burst, facts, hashes, version, a.pulled_on, high_freq)
    (a.out / 'SOURCES.json').write_text(json.dumps(manifest(pages, hashes, version, a.pulled_on), indent=2) + '\n')
    print(f'{len(rows)} instance types, {len(facts)} families, {len(burst)} burstable sizes; '
          f'spec_table_version {version}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
