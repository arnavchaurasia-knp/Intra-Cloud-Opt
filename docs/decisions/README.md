# Decisions index

The locked decisions live in the table in [`../../AGENTS.md`](../../AGENTS.md) §6. This
folder holds the ones that need more than a table row.

| File | Covers |
|------|--------|
| `canonical-resource-usage.md` | D-IR / OPEN-IR — the ingest→generator contract (draft; finalize after CUR schema study) |

## Decision IDs (quick reference — full text in AGENTS.md §6)

- **D-ENGINE** — one cloud-agnostic core + per-cloud adapters
- **D-IR** — canonical `ResourceUsage` contract
- **D-GATE** — twin validity is a gate, not a score (arch-first)
- **D-BUNDLE** — whole-bundle equivalence; re-add dropped capabilities
- **D-PRICING** — apples-to-apples; OD vs OD, discounted vs discounted; never crossed
- **D-EFFORT** — migration effort `none/low/medium/high`
- **D-CONFIDENCE** — `automatic/safe/needs-review`
- **D-PROVENANCE** — provenance attached at decision time
- **D-ANCHORS** — per-dimension compute + display anchors (admin registry)
- **D-COVERAGE** — report reconciles to 100% of spend
- **D-IDEMPOTENT** — "already optimal" is a real output state
- **D-FRESHNESS** — priced-as-of stamp; AWS Price List API
- **D-NOISE** — minimum-savings threshold
- **D-PRICING-TRUTH** — verify against official AWS pricing; pin URL

Open questions are in AGENTS.md §11 (OPEN-*).
