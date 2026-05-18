# FlowRadar — Documentation

This directory contains architectural documentation, decision records,
and migration plans for the FlowRadar project.

---

## Structure

```
docs/
├── product/                Product Requirements Document
│   └── prd.md              ← Target users, feature inventory, subscription tiers (free/pro/analyst)
│
├── api/                    API reference
│   └── api-reference.md    ← All endpoints, auth, tier gating, SSE events
│
├── adr/                    Architecture Decision Records
│   ├── README.md           Index of all ADRs
│   ├── ADR-001-...         Migrate to PostgreSQL
│   └── ADR-002-...         Migrate to Django + DRF
│
├── architecture/           System diagrams and overviews
│   └── system-overview.md  Current architecture (Django 5 + DRF, all apps, data flows)
│
├── migration/              Migration execution documents
│   ├── django-migration-plan.md    ← Full 6-phase plan (Phases 0–3 complete, Phase 4 next)
│   ├── django-be-reference.md      ← Django/DRF patterns, SSE conventions
│   └── vue-fe-reference.md         ← Vue auth changes, protected routes, token handling
│
├── ai/                     AI/ML strategy and roadmap
│   └── ai-ml-roadmap.md    ← Phased ML roadmap: scorer → pipeline → specialised model
│
└── improvement/            Per-feature implementation plans
    └── *.md                ← audit, chat panel, crypto, earnings, margin, portfolio, etc.
```

---

## Where to Start

| I want to... | Go to |
|---|---|
| Understand what FlowRadar is and who it's for | [product/prd.md](product/prd.md) |
| See subscription tiers (free/pro/analyst) | [product/prd.md §5](product/prd.md#5-subscription-tiers) |
| Browse all API endpoints | [api/api-reference.md](api/api-reference.md) |
| See the current architecture diagram | [architecture/system-overview.md](architecture/system-overview.md) |
| Understand why we're on Django + DRF | [ADR-002](adr/ADR-002-migrate-to-django-drf.md) |
| Understand why we're on PostgreSQL | [ADR-001](adr/ADR-001-migrate-to-postgresql.md) |
| See the full 6-phase migration plan | [migration/django-migration-plan.md](migration/django-migration-plan.md) |
| Understand the AI/ML roadmap | [ai/ai-ml-roadmap.md](ai/ai-ml-roadmap.md) |

---

## ADR Process

When making a significant architectural decision, create a new ADR:

1. Copy the format from any existing ADR
2. Number it sequentially: `ADR-003-...`
3. Add it to [adr/README.md](adr/README.md)
4. If it supersedes an existing ADR, update the old ADR's status to `Superseded by ADR-NNN`
