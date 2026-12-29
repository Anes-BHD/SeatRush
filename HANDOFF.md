# SeatRush handoff (2026-12-30)

## Where things stand

The application from [`SeatRush PRD.md`](<SeatRush PRD.md>) is built: all four
build steps, seven deployments and three pages, on Docker Compose. None of the
six later phases (Kubernetes onwards) has been started.

The stack is currently stopped (no containers). The folder is **not a Git
repository**.

Run, pages, tests and operations are in [`README.md`](README.md). This file
covers only what the README does not.

## Code map

| Path | Contents |
| --- | --- |
| `backend/seatrush/` | One package, one image; each backend deployment runs one module |
| `backend/seatrush/schema.sql` | All tables; applied by `init.py` |
| `frontend/src/` | React pages, components, `styles.css`; Nginx config is `frontend/nginx.conf.template` |
| `tests/e2e/` | Acceptance checklist, including stopping and killing containers |
| `tests/load/throughput.py` | Orders and decisions per second |
| `deploy/alerts.yml` | Prometheus rules for the monitoring phase |
| `.github/workflows/ci.yml` | Unit and end-to-end jobs |

`.github/modernize/` was not created during this work. Check whether you want it
before the first commit.

## Verification

| Check | Last result |
| --- | --- |
| Backend unit tests | 14 passed |
| Frontend unit tests | 5 passed |
| End-to-end, from empty volumes | 12 passed |
| Start from a clean copy | Passed, with images partly cached |
| GitHub Actions workflow | **Never run** |
| `deploy/alerts.yml` | **Never loaded into Prometheus** |
| Trace export (OTLP) | **Never tried**; only trace IDs in logs were checked |

After the last full run, the only test change was the wording of the latency
print in `tests/e2e/test_rush.py` (syntax-checked, not rerun).

## Performance (single runs, load generator on the same machine)

| Run | Orders/s | Decisions/s | `POST /api/orders` p95 |
| --- | --- | --- | --- |
| Steady 100/s for 15 s | 100 | 100 | 8 ms |
| 3000 orders, 50 connections | 313 | 311 | 200 ms |
| Backlog, `inventory` alone | n/a | 292 | n/a |
| 500 simultaneous | about 470 | not measured | about 1 s |

- The 300 ms target is **missed only in the 500-at-once burst**.
- The roughly 7 s printed by `test_rush.py` is mostly its own `httpx` client. Do
  not quote it as the API's latency.

## Choices worth knowing before changing things

- `inventory` blocks while RabbitMQ is down, so later orders stay `pending` too.
  This keeps offset commits simple.
- Kafka messages carry a `message_id` fixed in the outbox row, so a resend is
  recognised by `analytics-consumer`.
- Ticket retries use one queue per delay (`tickets.retry.1s` to `16s`), which
  avoids short delays waiting behind long ones.
- A unique index on `orders(seat_id)` backs up the conditional seat update.
- The frontend does not use `crypto.randomUUID`: it is unavailable over plain
  HTTP, which is how a phone on the local network connects.
- Dashboard charts show a rolling 60 seconds, so bars move left by design.

## Gotchas

- There is a local `.env`. PostgreSQL and RabbitMQ keep the passwords from their
  first start, so after changing them run `docker compose down -v` (deletes data).
- After `docker compose unpause`, wait for the health check before starting
  dependants (`unpause()` in `tests/e2e/conftest.py` does this).
- The end-to-end tests and `throughput.py --backlog` stop or kill containers.
- The machine has about 7 GB of RAM and was already swapping with the desktop
  apps open. Close the browser before load tests.

## Open items

1. `git init`, review what gets committed (`.env` is ignored), push, and confirm
   the CI workflow passes. This closes the last acceptance item.
2. Optional, offered but not decided: make the dashboard charts cover the whole
   sale instead of the last 60 seconds.
3. Then PRD phase 1: k3s, Helm and the Kafka, RabbitMQ and PostgreSQL operators.
   Done when an order reaches `ticket_ready` in the cluster. Do not run Compose
   and k3s at the same time.

## Starting points for Kubernetes

- Probes: port 8000 for `order-api` and `analytics-api`, 9000 for the four workers.
- Run `python -m seatrush.init` as a Job before the services. It creates tables,
  the first event, topics and queues (operators may own the last two instead).
- Settings are environment variables: see `backend/seatrush/config.py`, plus
  `ORDER_API_URL` and `ANALYTICS_API_URL` for the frontend (use full service
  names, since Nginx resolves them itself).
- Images run as non-root: backend UID 10001, frontend `nginx-unprivileged` on 8080.
- Put the database and RabbitMQ passwords in Secrets.
- A scale-to-zero `ticket-worker` reports no queue metric while it has no pods,
  so take the KEDA trigger and dead-letter alert from RabbitMQ itself.
