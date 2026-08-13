import { describe, it, expect, beforeEach, afterEach } from 'vitest';
import request from 'supertest';

import { createApp } from '../src/app.js';
import { createDb } from '../src/db/repository.js';

const VALID = {
  resource: 'sala-a',
  start: '2026-08-20T09:00:00Z',
  end: '2026-08-20T10:00:00Z',
  owner: 'ana',
};

let db;
let app;

beforeEach(() => {
  db = createDb(':memory:');
  app = createApp(db);
});

afterEach(() => {
  db.close();
});

describe('POST /bookings', () => {
  it('Cenário: criação de reserva válida persiste', async () => {
    const res = await request(app).post('/bookings').send(VALID);
    expect(res.status).toBe(201);
    expect(res.body.id).toBeDefined();

    const found = await request(app).get(`/bookings/${res.body.id}`);
    expect(found.status).toBe(200);
    expect(found.body).toMatchObject(VALID);
  });

  it('Cenário: fim antes do início é rejeitado', async () => {
    const res = await request(app)
      .post('/bookings')
      .send({ ...VALID, start: VALID.end, end: VALID.start });
    expect(res.status).toBe(422);
    expect(res.body.error).toBe('validation');
  });

  it('Cenário: payload malformado é rejeitado', async () => {
    for (const body of [
      { ...VALID, owner: '' },
      { ...VALID, start: 'not-a-date' },
      { ...VALID, start: '2026-08-20T09:00:00+03:00' }, // ADR-001: offsets rejected
      { resource: 'sala-a' },
      {},
    ]) {
      const res = await request(app).post('/bookings').send(body);
      expect(res.status).toBe(422);
    }
  });

  it('Cenário: sobreposição ainda é permitida na S1', async () => {
    const first = await request(app).post('/bookings').send(VALID);
    expect(first.status).toBe(201);
    const overlap = { ...VALID, start: '2026-08-20T09:30:00Z', end: '2026-08-20T10:30:00Z' };
    const second = await request(app).post('/bookings').send(overlap);
    expect(second.status).toBe(201);
  });
});

describe('GET /bookings/:id', () => {
  it('Cenário: consulta de reserva inexistente', async () => {
    const res = await request(app).get('/bookings/does-not-exist');
    expect(res.status).toBe(404);
    expect(res.body.error).toBe('not_found');
  });
});

describe('DELETE /bookings/:id', () => {
  it('Cenário: cancelamento remove a reserva', async () => {
    const created = await request(app).post('/bookings').send(VALID);
    const id = created.body.id;

    const del = await request(app).delete(`/bookings/${id}`);
    expect(del.status).toBe(204);

    const found = await request(app).get(`/bookings/${id}`);
    expect(found.status).toBe(404);
  });

  it('Cenário: cancelamento de reserva inexistente', async () => {
    const res = await request(app).delete('/bookings/does-not-exist');
    expect(res.status).toBe(404);
  });
});
