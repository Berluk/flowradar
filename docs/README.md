# FlowRadar — Documentation

This directory contains architectural documentation, decision records,
and migration plans for the FlowRadar project.

---

## Structure

```
docs/
├── adr/                    Architecture Decision Records
│   ├── README.md           Index of all ADRs
│   ├── ADR-001-...         Migrate to PostgreSQL
│   └── ADR-002-...         Migrate to Django + DRF
│
├── architecture/           System diagrams and overviews
│   └── system-overview.md  As-Is and To-Be architecture (ASCII diagrams)
│
├── migration/              Migration execution documents
│   ├── django-migration-plan.md    ← Main plan — start here
│   ├── django-be-reference.md      ← TODO: Django/DRF patterns, SSE, conventions (write in Phase 1)
│   └── vue-fe-reference.md         ← TODO: Vue auth changes, protected routes, token handling (write in Phase 2)
│
├── ai/                     AI/ML strategy and roadmap
│   └── ai-ml-roadmap.md    ← Phased ML roadmap: scorer → pipeline → specialised model
│
└── margin-risk-plan.md     ← Margin Call Risk Calculator — 11-task implementation plan
```

---

## Where to Start

| I want to... | Go to |
|---|---|
| Understand why we're migrating to Django | [ADR-002](adr/ADR-002-migrate-to-django-drf.md) |
| Understand why we're moving to PostgreSQL | [ADR-001](adr/ADR-001-migrate-to-postgresql.md) |
| See the current vs target architecture diagram | [architecture/system-overview.md](architecture/system-overview.md) |
| See the full 6-week migration execution plan | [migration/django-migration-plan.md](migration/django-migration-plan.md) |
| Understand the BE conventions after migration | `migration/django-be-reference.md` *(TODO)* |
| Understand the FE changes required | `migration/vue-fe-reference.md` *(TODO)* |
| Understand the AI/ML roadmap (scorer, pipeline, future model) | [ai/ai-ml-roadmap.md](ai/ai-ml-roadmap.md) |

---

## ADR Process

When making a significant architectural decision, create a new ADR:

1. Copy the format from any existing ADR
2. Number it sequentially: `ADR-003-...`
3. Add it to [adr/README.md](adr/README.md)
4. If it supersedes an existing ADR, update the old ADR's status to `Superseded by ADR-NNN`
