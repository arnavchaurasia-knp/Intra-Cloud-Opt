# Intra-Cloud-Opt

> **Same-cloud cost optimization — start with AWS→AWS.**
> *"What would my AWS bill cost if each resource moved to the cheapest AWS option that
> performs the same?"*

Sibling to the cross-cloud projector (`cur-web`, AWS→GCP). This repo reuses that
engine and generalizes it: instead of finding the cheapest **GCP** equivalent, it finds
the cheapest **AWS** twin — `gp2→gp3`, `m5→m7i`, `m6i→m7g` (Graviton), older→newer RDS —
while never compromising performance.

**👉 Read [`AGENTS.md`](./AGENTS.md) first, then [`MASTER_PLAN.md`](./MASTER_PLAN.md)** (the single document: plan, research, open questions). It is the full design blueprint:
architecture, the three-pipeline model, locked decisions, edge cases, the reuse map
from `cur-web`, and the open questions for the team.

---

## Status

Blueprint + scaffold. No engine code ported yet. `AGENTS.md` names exactly which files
in `cur-web` to port and how to change them.

## The idea in one diagram

```
CUR / bills ─▶ INGEST ─▶ canonical ResourceUsage ─▶ CANDIDATE GENERATOR (AWS twins)
                                                            │ valid twins only, arch-gated
                                                            ▼
                                                     PRICING (shared)
                                                            │
                        ┌───────────────────────────────────┼──────────────────────────┐
                        ▼                                    ▼                          ▼
              1. cheapest-optimal              2. availability-aware        3. discounted basis
                                                                            (apples-to-apples)
                                                            │
                                                            ▼
                                   REPORT — current→twin, $ saved, perf proof,
                                   effort + confidence, 100%-of-spend reconciliation
```

## Layout

```
core/        cloud-agnostic engine (ingest, pricing, resolution, report, schema)
adapters/    per-cloud adapters — aws/ (candidate generator, availability, rules), gcp/ (later)
config/      feature anchors (admin-panel registry: per-dimension compute + display toggles)
docs/        decisions/ (the plan and research are in MASTER_PLAN.md)
tests/       corpus + golden
```

## The one new component

A **candidate generator** that emits AWS twins, each with a performance-equivalence
proof. Validity is a **gate, not a score** — architecture compatibility checked first;
invalid twins are dropped before ranking, so "cheapest" never means "cheapest but wrong".
Everything downstream (pricing, availability fallback, validation gates, OD-vs-OD
basis) is reused from `cur-web`.

## Principles (see `AGENTS.md` for the full set)

- **Apples-to-apples pricing** — OD vs OD, discounted vs discounted; never crossed.
- **Gate, not score** — arch-first; drop invalid twins before ranking.
- **Bundle-equivalence** — re-add any dropped capability (local NVMe, IOPS) to the
  twin's price before comparing.
- **Provenance travels** with every recommendation; **feature anchors** gate every
  dimension; the report **reconciles to 100% of spend**.
- **Pricing truth** — verify against the official AWS pricing page; pin with a URL.
