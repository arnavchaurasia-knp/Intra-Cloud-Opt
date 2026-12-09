# synthetic_month fixture

One billing month (2026-11, us-east-1) in two shapes: `fixture_flat.csv` (the 6-column
flat shape, 34 rows) and `fixture_cur2.csv` (CUR 2.0 with resource IDs, 38 rows).
`fixture_expected.csv` holds the expected status, twin, savings and confidence per row.

**Everything is synthetic**: account IDs, resource IDs, the SP ARN and descriptions are
invented. No customer data. Do not replace with real bills.

- Cost basis of both shapes: unblended, as billed. For the flat file this is an
  *assumption*; the real flat export's basis is unknown.
- Rates are marked VERIFIED or ILLUSTRATIVE in `docs/research/Intra-Cloud-Opt-followup-Q1-13.md`
  (section H2). ILLUSTRATIVE rates are not AWS prices.
- Totals: $1,947.06 across 8 coverage buckets in both shapes. Headline OD-basis saving:
  $214.85 (CUR), range $202.97 to $239.97 (flat).
- Design notes: sections H1 (Pipeline 3 by hand), H2 (this fixture) and H3 (coverage
  taxonomy) of the same research doc.
