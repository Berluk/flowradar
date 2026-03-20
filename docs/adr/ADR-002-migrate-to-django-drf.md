# ADR-002: Migrate Backend from FastAPI to Django + DRF

**Date:** 2026-03-20
**Status:** Accepted

---

## Context

FlowRadar's backend is currently built on FastAPI + SQLAlchemy + SQLite.
The stack was a correct choice at the project's inception — it prioritised
developer velocity, type safety, and native async for SSE streaming.

The following confirmed roadmap items have shifted the calculus:

| Requirement | FastAPI path | Django path |
|---|---|---|
| Stripe subscriptions & plans | Build billing layer from scratch (~4-6 weeks) | `dj-stripe` — battle-tested, auto-syncs Stripe models |
| Social auth (Google, GitHub) + 2FA | Manual `authlib` integration | `django-allauth` — one library, full lifecycle |
| Object-level permissions (per-user data access) | Build from scratch | `django-guardian` — production-ready RBAC |
| Admin panel (manage users, plans, invoices) | `sqladmin` (limited, younger ecosystem) | Django Admin — industry standard, integrates with `dj-stripe` |
| Schema migrations | Hand-rolled `ALTER TABLE` in `init_db()` | `manage.py makemigrations` — versioned, auto-generated, reversible |

The question was whether to add these capabilities to FastAPI via individual
libraries, or migrate to Django which ships them as a unified, proven ecosystem.

The decision point: **now is the right time**. The application is small enough
that migration costs are bounded. Delaying 6-12 months means migrating a
system with active users, production data, and 2× more code.

---

## Decision

Migrate the backend from **FastAPI** to **Django 5.x + Django REST Framework (DRF)**.

FastAPI is removed entirely. All API endpoints are re-implemented as DRF views
or Django async views (for SSE streaming). The frontend (Vue 3) is unchanged —
it communicates via the same `/api/*` URL prefix and receives the same JSON/SSE
event shapes.

The core algorithmic layer (`whale_pool_feed.py`, `oi_swing_scanner.py`,
`oi_confluence_service.py`, Polars lake operations) is **100% untouched** —
it is framework-agnostic Python and has no dependency on FastAPI.

Detailed execution plan: [`docs/migration/django-migration-plan.md`](../migration/django-migration-plan.md)

---

## Consequences

### Positive

- `dj-stripe` — Stripe subscriptions, plans, invoices, webhooks out of the box
- `django-allauth` — Google OAuth, email verification, password reset, 2FA
- `django-guardian` — per-object permissions for future feature gating
- Django Admin — free management interface for users, plans, billing, run history
- `manage.py makemigrations` — proper schema versioning replaces hand-rolled migrations
- Single auth system — one `User` model, one JWT issuer, one permission check path
- Single codebase — one process, one deployment, one `pyproject.toml`

### Negative

- **DRF verbosity** — each endpoint requires a Serializer + View + URL registration
  vs FastAPI's single decorated function. Ongoing developer productivity cost.
- **SSE streaming complexity** — `sse-starlette` `EventSourceResponse` replaced by
  Django `StreamingHttpResponse` with manual header management. One-time rewrite cost
  (estimated 2-3 days), not ongoing.
- **3-5 weeks migration effort** — during which new features are paused.

### Neutral

- Polars / Parquet lake operations are unaffected (framework-agnostic)
- `useSSE.ts` composable in Vue is unaffected (same event format, same URL prefix)
- ASGI server (Uvicorn) stays the same — Django runs on ASGI for async view support

---

## Alternatives Considered

### Stay on FastAPI + add libraries
Rejected for the immediate roadmap. `fastapi-users` covers basic auth but lacks
`allauth`'s social auth depth. There is no FastAPI equivalent of `dj-stripe` —
building Stripe subscription management from scratch is 4-6 weeks of work for
the billing layer alone, with no community maintenance thereafter.
**Revisit if Stripe/social auth is ever descoped from the roadmap.**

### FastAPI + Django side-by-side (dual stack)
Rejected. Two ORMs (SQLAlchemy + Django ORM) targeting the same PostgreSQL database
creates schema drift risk. Two migration systems (`Alembic` + `manage.py`) on one
database is an operational anti-pattern. Auth cannot be unified without bridging
code that must be maintained indefinitely.

### django-ninja (FastAPI-style syntax on Django)
Rejected. GitHub stars: ~9k vs FastAPI's ~80k. Monthly PyPI downloads: ~1.7M vs
FastAPI's ~327M (193× difference). Single-maintainer project with v1.0 released
only in 2024. Insufficient production track record for a system handling real payments.
DRF, despite its verbosity, has decade-scale production proof.

### Full microservices split (FastAPI for streaming, Django for auth/billing)
Rejected at this stage. Introduces distributed system complexity (service discovery,
cross-service auth, two deployments) that is unwarranted for the current scale.
Revisit when the team size or traffic volume makes service isolation necessary.

