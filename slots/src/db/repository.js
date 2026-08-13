import Database from 'better-sqlite3';
import { randomUUID } from 'node:crypto';

const SCHEMA = `
CREATE TABLE IF NOT EXISTS bookings (
  id TEXT PRIMARY KEY,
  resource TEXT NOT NULL,
  start TEXT NOT NULL,
  end TEXT NOT NULL,
  owner TEXT NOT NULL,
  created_at TEXT NOT NULL,
  CHECK (start < end)
);
CREATE INDEX IF NOT EXISTS idx_bookings_resource_window ON bookings(resource, start, end);
`;

export function createDb(path = process.env.SLOTS_DB ?? 'slots.db') {
  const db = new Database(path);
  db.exec(SCHEMA);
  return db;
}

export function insertBooking(db, { resource, start, end, owner }) {
  const booking = {
    id: randomUUID(),
    resource,
    start,
    end,
    owner,
    created_at: new Date().toISOString(),
  };
  db.prepare(
    'INSERT INTO bookings (id, resource, start, end, owner, created_at) VALUES (@id, @resource, @start, @end, @owner, @created_at)',
  ).run(booking);
  return booking;
}

export function findBooking(db, id) {
  return db.prepare('SELECT * FROM bookings WHERE id = ?').get(id) ?? null;
}

export function deleteBooking(db, id) {
  return db.prepare('DELETE FROM bookings WHERE id = ?').run(id).changes > 0;
}
