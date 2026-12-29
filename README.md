# SeatRush

Sells seats during a short, heavy traffic spike without selling a seat twice or
losing an accepted order. See [`SeatRush PRD.md`](<SeatRush PRD.md>).

## Run it

Needs Docker with Compose. About 1 GB of free memory is enough.

    docker compose up -d --build --wait

| Page | Address |
| --- | --- |
| Seat map | http://localhost:8080 (event 1) |
| Live sales | http://localhost:8080/dashboard/1 |
| RabbitMQ management (localhost only) | http://localhost:15672 |

The first sale opens 30 seconds after the first start. To start another sale,
run the seed script; it prints the new event's ID, for `/events/<id>`:

    docker compose exec order-api python -m seatrush.seed --seats 100 --starts-in 60

`docker compose down` stops everything. Add `-v` to also delete the data.

Passwords default to `seatrush-dev`. Copy `.env.example` to `.env` to change
them **before the first start**; PostgreSQL and RabbitMQ keep the first ones in
their volumes.

## How an order moves

    frontend -> order-api -> PostgreSQL (order + outbox row, one transaction)
             outbox-relay -> Kafka orders.created
                inventory -> confirmed or rejected -> Kafka orders.decided
                          -> RabbitMQ tickets.generate -> ticket-worker -> PDF
    analytics-consumer counts both topics; analytics-api streams the totals.

The six backend deployments share one image (`backend/`), each with its own command.

| Guarantee | Where it comes from |
| --- | --- |
| A seat is sold once | `UPDATE seats ... WHERE order_id IS NULL`, plus a unique index on confirmed orders per seat |
| No accepted order is lost | Outbox; Kafka offsets and RabbitMQ acks only after the work is saved |
| Repeats have no effect | Order status check, one ticket per order, `processed_events` |
| Repeated click, one order | Unique `Idempotency-Key` |

## Tests

    python3 -m venv .venv && . .venv/bin/activate
    pip install -r backend/requirements-dev.txt -r tests/requirements.txt

    (cd backend && pytest)                 # unit
    (cd frontend && npm ci && npm test)    # unit

    docker compose up -d --build --wait
    BROWSER_CHANNEL=chrome pytest tests/e2e -v -s

The end-to-end tests **stop and kill containers**. `BROWSER_CHANNEL=chrome` uses
an installed Chrome; without it, run `playwright install chromium` first.

## Measure throughput

Orders and decisions per second, with the stack running (needs only Python 3.11):

    python3 tests/load/throughput.py --rate 100 --duration 30   # a steady load
    python3 tests/load/throughput.py                            # 3000 orders, as fast as possible
    python3 tests/load/throughput.py --backlog                  # inventory alone, clearing a queue

`--backlog` stops `inventory` while the orders are sent, then starts it again.

## Operating it

- Every backend service has `/healthz`, `/readyz` and `/metrics`: port 8000 for
  the two APIs, 9000 for the workers.
- Logs are JSON with `order_id` and `trace_id`. Set
  `OTEL_EXPORTER_OTLP_ENDPOINT` to export traces.
- Alert rules for Prometheus are in `deploy/alerts.yml`.
- A ticket job is retried 5 times (after 1, 2, 4, 8 and 16 s), then goes to
  `tickets.dead`. Fix the cause, then move the messages back to
  `tickets.generate` in the management page.

## Behaviour to know about

- While RabbitMQ is down, `inventory` waits for it, so later orders stay
  `pending` as well. Nothing is lost; decisions resume when it returns.
- A database outage longer than the retry delays (31 s) sends ticket jobs to
  `tickets.dead`, where they wait for a person.
- If you change `TICKET_RETRY_BASE_SECONDS`, new delay queues are created and
  the old ones stay behind, empty.

## Not here yet

The PRD's later phases (Kubernetes, monitoring, autoscaling, eBPF, GitOps,
failure tests in the cluster) are not part of this code.
