-- Optional TimescaleDB table for app-layer price snapshots. The application
-- works on plain PostgreSQL too; db.init() converts this table to a hypertable
-- only when the timescaledb extension is available.
CREATE TABLE IF NOT EXISTS price_ticks(
  time TIMESTAMPTZ NOT NULL,
  symbol TEXT NOT NULL,
  price_usdt DOUBLE PRECISION NOT NULL,
  source TEXT NOT NULL,
  PRIMARY KEY(time, symbol));
CREATE INDEX IF NOT EXISTS idx_price_ticks_symbol_time ON price_ticks(symbol, time DESC);
