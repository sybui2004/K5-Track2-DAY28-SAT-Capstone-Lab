CREATE EXTENSION IF NOT EXISTS vector;

CREATE SCHEMA crm;
CREATE SCHEMA erp;
CREATE SCHEMA serving;
CREATE SCHEMA ops;

CREATE FUNCTION ops.touch_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  NEW.updated_at := now();
  RETURN NEW;
END $$;

CREATE TABLE crm.accounts (
  id           text PRIMARY KEY,
  display_name text NOT NULL,
  region       text NOT NULL,
  segment      text NOT NULL CHECK (segment IN ('sme', 'mid', 'enterprise')),
  status       text NOT NULL CHECK (status IN ('active', 'paused', 'pending')),
  credit_vnd   bigint NOT NULL CHECK (credit_vnd >= 0),
  updated_at   timestamptz NOT NULL DEFAULT now()
);

-- ON DELETE CASCADE: xóa một khách thì đơn và yêu cầu của khách đó cũng bị xóa, sự kiện delete đi hết qua CDC.
CREATE TABLE erp.orders (
  id         text PRIMARY KEY,
  account_id text NOT NULL REFERENCES crm.accounts (id) ON DELETE CASCADE,
  amount_vnd bigint NOT NULL CHECK (amount_vnd >= 0),
  status     text NOT NULL CHECK (status IN ('draft', 'confirmed', 'paid')),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON erp.orders (account_id);

CREATE TABLE erp.credit_requests (
  id              text PRIMARY KEY,
  account_id      text NOT NULL REFERENCES crm.accounts (id) ON DELETE CASCADE,
  requested_vnd   bigint NOT NULL CHECK (requested_vnd > 0),
  reason          text NOT NULL,
  status          text NOT NULL DEFAULT 'submitted' CHECK (status IN ('submitted', 'approved', 'rejected')),
  idempotency_key text NOT NULL UNIQUE,
  updated_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON erp.credit_requests (account_id);

CREATE TRIGGER touch BEFORE UPDATE ON crm.accounts FOR EACH ROW EXECUTE FUNCTION ops.touch_updated_at();
CREATE TRIGGER touch BEFORE UPDATE ON erp.orders FOR EACH ROW EXECUTE FUNCTION ops.touch_updated_at();
CREATE TRIGGER touch BEFORE UPDATE ON erp.credit_requests FOR EACH ROW EXECUTE FUNCTION ops.touch_updated_at();

CREATE TABLE serving.account_features (
  account_id          text PRIMARY KEY,
  credit_vnd          bigint NOT NULL,
  confirmed_orders    bigint NOT NULL,
  confirmed_total_vnd bigint NOT NULL,
  open_requests       bigint NOT NULL,
  gold_version        bigint NOT NULL,
  updated_at          timestamptz NOT NULL DEFAULT now()
);

-- Debezium ghi nhịp tim vào đây để replication slot luôn tiến, dù nguồn nhàn rỗi còn DB khác vẫn sinh WAL.
CREATE TABLE ops.cdc_heartbeat (id int PRIMARY KEY, ts timestamptz NOT NULL);

CREATE PUBLICATION day28_publication FOR TABLE crm.accounts, erp.orders, erp.credit_requests, ops.cdc_heartbeat;

-- Quyền tối thiểu
GRANT USAGE ON SCHEMA crm, erp, ops TO cdc;
GRANT SELECT ON crm.accounts, erp.orders, erp.credit_requests TO cdc;
GRANT SELECT, INSERT, UPDATE ON ops.cdc_heartbeat TO cdc;

GRANT USAGE ON SCHEMA serving TO ingest;
GRANT SELECT, INSERT, UPDATE, DELETE ON serving.account_features TO ingest;

GRANT USAGE ON SCHEMA crm, erp, serving TO agent_app;
GRANT SELECT ON crm.accounts, erp.orders, erp.credit_requests, serving.account_features TO agent_app;
GRANT INSERT ON erp.credit_requests TO agent_app;
