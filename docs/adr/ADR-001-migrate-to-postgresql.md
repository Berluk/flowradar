# ADR-001: Migrate Database from SQLite to PostgreSQL

**Date:** 2026-03-20
**Status:** Accepted

---

## Context

FlowRadar currently uses SQLite (`whale_history.db`) for operational metadata storage
(analysis run history, future user accounts, subscription plans).
The database is managed via a hand-rolled `init_db()` function with raw
`ALTER TABLE` statements for schema migrations (see `backend/db/database.py`).

The following business requirements make this untenable long-term:

- **Multi-user access** — SQLite has no concurrent write support; a single write lock
  blocks all readers. Unacceptable once multiple users are triggering analysis runs.
- **User authentication & subscriptions** — Upcoming auth (login, roles) and billing
  (plans, invoices, payments) will dramatically increase write frequency and schema complexity.
- **Frequent production releases** — Schema changes managed via raw `ALTER TABLE` strings
  embedded in application startup code are fragile and non-reversible.
- **Django migration** (ADR-002) — Django's ORM and `django-allauth`, `dj-stripe` ecosystem
  require a production-grade relational database. SQLite is explicitly unsupported
  by `dj-stripe` in production.

---

## Decision

Migrate the operational database from **SQLite** to **PostgreSQL 16+**.

Schema migrations will be managed via **Django's built-in migration system**
(`manage.py makemigrations` / `manage.py migrate`), replacing the current
hand-rolled `init_db()` approach.

The existing `whale_history.db` data (analysis run history) will be migrated
to PostgreSQL as part of Phase 1 of the Django migration plan
(`docs/migration/django-migration-plan.md`).

---

## Consequences

### Positive

- Concurrent reads and writes — supports multiple users without locking
- Django migrations — versioned, reversible, auto-generated schema diffs
- `dj-stripe` compatibility — billing integration requires PostgreSQL
- Production-grade reliability — WAL, MVCC, connection pooling (PgBouncer)
- Connection pooling via `pgbouncer` or Django's `CONN_MAX_AGE` for high-frequency SSE workloads
- Full-text search, JSON columns (`jsonb`) for `summary_json` / `ai_interpretation` fields

### Negative

- Requires a running PostgreSQL instance (local dev: Docker or Homebrew)
- Slightly more complex local setup than zero-config SQLite
- Existing `whale_history.db` requires a one-time data migration script

### Neutral

- Parquet lakes (`whale_pool_lake.parquet`, `*_legacy`, `*_beta`) are unaffected —
  they are not stored in any SQL database and remain managed by Polars directly
- `DB_URL` environment variable already abstracts the connection string —
  switching from `sqlite:///./whale_history.db` to `postgresql://...` requires
  no application code changes beyond dependency updates

---

## Alternatives Considered

### Stay on SQLite
Rejected. SQLite cannot handle concurrent writes required by multi-user auth and
billing webhooks. `dj-stripe` does not support SQLite in production.

### MySQL / MariaDB
Rejected. PostgreSQL is the default and best-supported database for Django's
ecosystem (`django-allauth`, `dj-stripe`, `django-guardian` are all tested primarily
against PostgreSQL). JSON field support (`jsonb`) is superior in PostgreSQL.

### MongoDB / NoSQL
Rejected. The data model is relational (Users → SubscriptionPlans → AnalysisRuns).
Django ORM is SQL-native. NoSQL would require abandoning Django ORM entirely.

