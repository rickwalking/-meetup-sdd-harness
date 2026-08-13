import express from 'express';

import { bookingsRouter } from './routes/bookings.js';

export function createApp(db) {
  const app = express();
  app.use(express.json());
  app.use('/bookings', bookingsRouter(db));
  return app;
}
