# Architecture Decision Records (ADR)

This directory contains Architecture Decision Records for FlowRadar.
Each ADR documents a significant architectural decision: the context that drove it,
the options that were considered, and the consequences of the choice made.

## Format

Each ADR follows the [Michael Nygard template](https://cognitect.com/blog/2011/11/15/documenting-architecture-decisions):

- **Status** — `Proposed` | `Accepted` | `Deprecated` | `Superseded by ADR-NNN`
- **Context** — The situation and forces at play
- **Decision** — The change being made
- **Consequences** — What becomes easier, harder, or different
- **Alternatives Considered** — Other options that were evaluated and why they were rejected

## Index

| # | Title | Status | Date |
|---|---|---|---|
| [ADR-001](ADR-001-migrate-to-postgresql.md) | Migrate database from SQLite to PostgreSQL | Accepted | 2026-03-20 |
| [ADR-002](ADR-002-migrate-to-django-drf.md) | Migrate backend from FastAPI to Django + DRF | Accepted | 2026-03-20 |

## When to Write an ADR

Write an ADR when a decision:
- Affects the overall system architecture or core stack
- Is difficult or costly to reverse later
- Involves a meaningful trade-off between competing options
- Would benefit a future team member (or future you) reading it 6 months from now

## Related Documents

- [`docs/migration/django-migration-plan.md`](../migration/django-migration-plan.md) — Detailed execution plan for ADR-002
- [`docs/architecture/system-overview.md`](../architecture/system-overview.md) — Current and target system architecture diagrams
- [`.github/copilot-instructions.md`](../../.github/copilot-instructions.md) — Agent quick-start and project conventions

