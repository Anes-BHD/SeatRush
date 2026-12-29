CREATE TABLE IF NOT EXISTS events (
    id             serial PRIMARY KEY,
    name           text NOT NULL,
    venue          text NOT NULL,
    sale_starts_at timestamptz NOT NULL
);

CREATE TABLE IF NOT EXISTS seats (
    id       serial PRIMARY KEY,
    event_id int NOT NULL REFERENCES events,
    label    text NOT NULL,
    order_id uuid,                -- empty means the seat is free
    UNIQUE (event_id, label)
);

CREATE TABLE IF NOT EXISTS orders (
    id              uuid PRIMARY KEY,
    seat_id         int NOT NULL REFERENCES seats,
    buyer_name      text NOT NULL,
    status          text NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'confirmed', 'rejected', 'ticket_ready')),
    idempotency_key text UNIQUE,
    created_at      timestamptz NOT NULL DEFAULT now(),
    decided_at      timestamptz
);
CREATE INDEX IF NOT EXISTS orders_seat ON orders (seat_id);
-- The database itself refuses a second sale of a seat.
CREATE UNIQUE INDEX IF NOT EXISTS orders_one_sale_per_seat
    ON orders (seat_id) WHERE status IN ('confirmed', 'ticket_ready');

CREATE TABLE IF NOT EXISTS outbox (
    id          bigserial PRIMARY KEY,
    topic       text NOT NULL,
    key         text NOT NULL,
    payload     jsonb NOT NULL,
    traceparent text,
    sent_at     timestamptz       -- empty means not yet published
);
CREATE INDEX IF NOT EXISTS outbox_unsent ON outbox (id) WHERE sent_at IS NULL;

CREATE TABLE IF NOT EXISTS tickets (
    order_id   uuid PRIMARY KEY REFERENCES orders,
    pdf        bytea NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS sales_stats (
    event_id  int NOT NULL,
    second    timestamptz NOT NULL,
    orders    int NOT NULL DEFAULT 0,
    confirmed int NOT NULL DEFAULT 0,
    rejected  int NOT NULL DEFAULT 0,
    PRIMARY KEY (event_id, second)
);

-- event_id here is the ID of a Kafka message, not a ticketed event.
CREATE TABLE IF NOT EXISTS processed_events (
    event_id text PRIMARY KEY
);
