# SeatRush PRD

## Overview

SeatRush sells seats for an event during a short, heavy traffic spike, without selling a seat twice or losing an accepted order. It is also the workload for a Kubernetes project covering autoscaling, monitoring, GitOps and eBPF.

### Goals

- Sell each seat at most once, even when many buyers choose it together.
- Keep every accepted order when a broker or a pod fails.
- Show buyers their order status within seconds.
- Show live sales on a dashboard.
- Give the HPA and KEDA real load to react to.

### Not in this version

- Payments and refunds
- User accounts and login
- Email delivery of tickets
- Creating events through an admin page: events and seats come from a seed script

## Users and main flows

There are two users: a **buyer** who wants a seat, and an **operator** who watches the sale.

### Buying a ticket

1. The buyer opens the event page and sees the seat map and a countdown.
2. When the sale opens, the buyer picks a seat, enters a name and clicks Buy.
3. The app answers at once with an order in `pending` and opens the order page.
4. The order becomes `confirmed`, or `rejected` if someone else got the seat.
5. A confirmed order becomes `ticket_ready`, and the buyer downloads the PDF.

### Watching the sale

The operator opens the dashboard and sees orders per second, seats left, and confirmed versus rejected orders. The numbers update every second without a page refresh.

## Services and architecture

Six services run as seven deployments, because `analytics` is split in two. Kafka carries events that several services read; RabbitMQ carries jobs that one worker handles once it is free.

![Diagram: An order moves through both brokers before the ticket is ready (Application architecture · 7 deployments, 3 systems)](images/chart-7cbe0524954d37cb.png)

+ frontend · Three pages for users (Code we write)
+ order-api · Accepts orders (Code we write)
+ PostgreSQL · Orders, seats and outbox (Systems we install)
+ analytics-consumer · Saves sales counts (Code we write)
+ Kafka · Order events (Systems we install)
+ outbox-relay · Publishes saved events (Code we write)
+ analytics-api · Streams totals with SSE (Code we write)
+ inventory · Confirms or rejects (Code we write)
+ RabbitMQ · Ticket jobs (Systems we install)
+ ticket-worker · Creates the PDF (Code we write)
+ frontend → order-api
+ order-api → PostgreSQL
+ PostgreSQL → outbox-relay
+ outbox-relay → Kafka
+ Kafka → analytics-consumer
+ Kafka → inventory
+ inventory → RabbitMQ
+ RabbitMQ → ticket-worker
+ analytics-consumer → analytics-api
+ analytics-api → frontend

The drawing shows the main path only. `inventory`, `ticket-worker` and both `analytics` deployments also use PostgreSQL directly.

| Deployment | Built with | Responsibility |
| --- | --- | --- |
| `frontend` | React, Nginx | Event page, order page and dashboard |
| `order-api` | Python, FastAPI | Seats, orders, order status and PDF download |
| `outbox-relay` | Python | Publishes events from the outbox table to Kafka |
| `inventory` | Python | Assigns seats and queues ticket jobs |
| `ticket-worker` | Python | Creates and stores PDF tickets |
| `analytics-consumer` | Python | Turns events into sales counts |
| `analytics-api` | Python, FastAPI | Streams totals to the dashboard |

## Functional requirements

### frontend

- Show the seat map with each seat as available or sold.
- Disable Buy until the countdown ends.
- Poll the order status every 1 to 2 seconds, and stop at `rejected` or `ticket_ready`.
- Reconnect the dashboard on its own after a dropped connection.

### order-api

- Refuse orders before the sale opens and for seats that do not exist.
- Save the order and its outbox event in one transaction, then return `pending`.
- Accept an `Idempotency-Key` header, so a repeated click returns the same order.

### outbox-relay

- Publish unsent events to Kafka in batches, and mark them sent only after Kafka acknowledges them.
- Keep retrying while Kafka is down.

### inventory

- Assign a seat only if it is still free, then set the order to `confirmed` or `rejected`.
- Save the decision and its outbox event in one transaction.
- Queue a ticket job for each confirmed order, and commit the Kafka offset only after RabbitMQ accepts the job.
- Queue the job again if a repeated event arrives for a confirmed order without a ticket.

### ticket-worker

- Create one PDF per order, store it, and set the order to `ticket_ready`.
- Retry a failed job up to 5 times with increasing delays, then move it to the dead-letter queue.

### analytics

- `analytics-consumer` counts each event once, even if Kafka delivers it twice.
- `analytics-api` reads the totals every second and sends them to all connected dashboards.

## Data, API and messages

### Tables

| Table | Main columns | Rule |
| --- | --- | --- |
| `events` | id, name, sale\_starts\_at | Loaded by the seed script |
| `seats` | id, event\_id, label, order\_id | An empty order\_id means the seat is free |
| `orders` | id, seat\_id, buyer\_name, status, idempotency\_key | idempotency\_key is unique; id is a random UUID |
| `outbox` | id, topic, key, payload, sent\_at | An empty sent\_at means not yet published |
| `tickets` | order\_id, pdf, created\_at | One ticket per order |
| `sales_stats` | event\_id, second, orders, confirmed, rejected | One row per event per second |
| `processed_events` | event\_id | Stops analytics counting twice |

In `processed_events`, `event_id` is the ID of the Kafka message. Elsewhere it is the ticketed event.

### API

| Request | Service | Result |
| --- | --- | --- |
| `GET /api/events/{id}` | `order-api` | Event details and sale start |
| `GET /api/events/{id}/seats` | `order-api` | Seat list with availability |
| `POST /api/orders` | `order-api` | `202` with the order ID |
| `GET /api/orders/{id}` | `order-api` | Current status |
| `GET /api/orders/{id}/ticket` | `order-api` | PDF, or `404` until it is ready |
| `GET /api/stats/{event_id}/stream` | `analytics-api` | SSE stream of totals |

Every backend deployment also exposes `/healthz`, `/readyz` and `/metrics`.

### Messages

| Channel | Type | Sent by | Read by |
| --- | --- | --- | --- |
| `orders.created` | Kafka topic, 6 partitions | `order-api` through the outbox | `inventory`, `analytics-consumer` |
| `orders.decided` | Kafka topic, 6 partitions | `inventory` through the outbox | `analytics-consumer` |
| `tickets.generate` | RabbitMQ queue | `inventory` | `ticket-worker` |
| `tickets.dead` | RabbitMQ queue | RabbitMQ, after the last retry | A person, by hand |

Kafka messages use the seat ID as their key, so all orders for one seat go to the same partition.

## Non-functional requirements

### Reliability

- Messages can arrive twice, so every consumer handles a repeat without a second effect.
- On shutdown, each service stops taking work, finishes what it has, and closes its connections.
- If Kafka is down, `order-api` still accepts orders, and they stay `pending` until it returns.
- If RabbitMQ is down, confirmed orders wait for their ticket and none are lost.

### Scaling

| Deployment | Scaled by | Signal | Pods, 8 GB machine | Pods, larger cluster |
| --- | --- | --- | --- | --- |
| `order-api` | HPA | CPU | 1 to 3 | 2 to 10 |
| `inventory` | KEDA | Kafka lag | 1 to 3 | 1 to 6 |
| `analytics-consumer` | KEDA | Kafka lag | 1 to 2 | 1 to 6 |
| `ticket-worker` | KEDA | RabbitMQ queue length | 0 to 2 | 0 to 10 |
| `analytics-api` | Fixed | None | 1 | 2 |
| `frontend` | Fixed | None | 1 | 2 |
| `outbox-relay` | Fixed | None | 1 | 1 |

KEDA creates its own HPA, so a deployment never has both. Six Kafka partitions cap each consumer at 6 useful pods. Each pod keeps a small PostgreSQL connection pool; PgBouncer is added if load tests show a connection limit.

### Performance targets

These are starting targets, to be revised after the first load test.

| Measure | Target |
| --- | --- |
| `POST /api/orders`, 95th percentile | Under 300 ms |
| Order decided, normal load | Under 2 seconds |
| Ticket ready, normal load with a worker running | Under 10 seconds |
| Dashboard delay | Under 3 seconds |
| Seats sold twice | 0 |
| Accepted orders lost | 0 |

### Observability and security

- Logs are JSON and carry the order ID.
- One trace follows an order through Kafka and RabbitMQ.
- Metrics cover request rate, errors, latency, unsent outbox events, Kafka lag and queue length. An alert fires when unsent outbox events keep growing.
- Containers run as non-root, and no secrets are stored in Git.

### Target machine

The development machine runs Ubuntu 24.04 on an 8 GB machine, with 7.3 GB usable. The whole project is designed to fit it by running one heavy tool at a time.

| Memory budget during a cluster load test | Estimate |
| --- | --- |
| Ubuntu, with the browser closed | 1.5 GB |
| k3s, KEDA and the operators | 1.9 GB |
| SeatRush, PostgreSQL, Kafka and RabbitMQ | 2.0 GB |
| Extra pods from autoscaling | 0.7 GB |
| One heavy tool, such as Prometheus with Grafana | 0.9 GB |
| Total | 7.0 GB |

These figures are estimates, to be replaced by measured usage in each phase.

- The cluster is a single k3s node.
- Kafka, RabbitMQ and PostgreSQL run one instance each, and Kafka’s Java heap is capped at 384 MB.
- Every container has a memory limit, in Docker Compose and in Kubernetes.
- Docker Compose and k3s never run at the same time.
- During load tests, the dashboards are opened from a phone or another computer.

## Build order and acceptance

The application is built in four steps with Docker Compose, and each step ends with something usable.

1. **Orders:** `order-api`, PostgreSQL and the event page. Done when a buyer can place an order and see it as `pending`.
2. **Decisions:** Kafka, `outbox-relay`, `inventory` and the live order page. Done when two orders for one seat give one `confirmed` and one `rejected`.
3. **Tickets:** RabbitMQ, `ticket-worker` and the PDF download. Done when a confirmed order gives a PDF, and a job that always fails reaches `tickets.dead`.
4. **Dashboard:** both `analytics` deployments and the SSE dashboard. Done when dashboard totals match the `orders` table.

### The application is ready for Kubernetes when

- [ ] `docker compose up` starts everything from a clean clone
- [ ] 500 simultaneous orders for 100 seats confirm exactly 100, with every seat requested at least once
- [ ] Stopping Kafka during a sale loses no accepted order
- [ ] Killing `inventory` or `ticket-worker` mid-job loses no order and creates no second ticket
- [ ] Sending the same order twice with one `Idempotency-Key` creates one order
- [ ] Unit and end-to-end tests pass in GitHub Actions

## Phases after the application

Each phase starts once the one before it is done, and heavy tools are switched off when their phase ends.

| Phase | Tools running | Done when |
| --- | --- | --- |
| 1. Kubernetes | k3s, Helm, operators for Kafka, RabbitMQ and PostgreSQL | An order reaches `ticket_ready` in the cluster |
| 2. Monitoring | Prometheus, Grafana, Alertmanager; then Loki and Tempo in turn | One dashboard shows latency, lag and queue length, and a test alert fires |
| 3. Autoscaling | HPA, KEDA, k6, Prometheus with Grafana | Pods rise under load and return to their minimum, with no order lost |
| 4. Kernel | Cilium with Hubble, then Tetragon | Traffic between services is visible, and a shell opened in a pod is detected |
| 5. GitOps | ArgoCD | A Git commit updates the cluster without a manual command |
| 6. Failure tests | k6, Prometheus with Grafana | Restarting Kafka, RabbitMQ or any service pod loses no order |

The cluster is recreated for phase 4, because Cilium replaces the default k3s network.

Running three Kafka brokers and surviving the loss of one is outside this plan, because it needs a larger machine.

## Risks

| Risk | Response |
| --- | --- |
| The machine runs out of memory and swaps, which distorts load tests | Run one heavy tool at a time, check swap before each test, and lower the pod maximums if needed |
| Scaled-up pods use all PostgreSQL connections | Small connection pools per pod; add PgBouncer if tests show a limit |
| The single `outbox-relay` pod becomes the bottleneck | Send events in batches and alert on unsent events |
| PDFs make the database grow | Fine at this size; move to object storage if the volume rises |
| `ticket-worker` starts slowly from zero pods | Measure it; keep one pod running during a sale if needed |
