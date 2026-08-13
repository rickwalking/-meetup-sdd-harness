import { Router } from 'express';

import { insertBooking, findBooking, deleteBooking } from '../db/repository.js';
import { createBookingSchema } from '../validation/schemas.js';

const ERRORS = {
  validation: 'validation',
  notFound: 'not_found',
};

export function bookingsRouter(db) {
  const router = Router();

  router.post('/', (req, res) => {
    const parsed = createBookingSchema.safeParse(req.body);
    if (!parsed.success) {
      return res.status(422).json({ error: ERRORS.validation, issues: parsed.error.issues });
    }
    const booking = insertBooking(db, parsed.data);
    return res.status(201).json({ id: booking.id });
  });

  router.get('/:id', (req, res) => {
    const booking = findBooking(db, req.params.id);
    if (!booking) {
      return res.status(404).json({ error: ERRORS.notFound });
    }
    return res.status(200).json(booking);
  });

  router.delete('/:id', (req, res) => {
    if (!deleteBooking(db, req.params.id)) {
      return res.status(404).json({ error: ERRORS.notFound });
    }
    return res.status(204).send();
  });

  return router;
}
