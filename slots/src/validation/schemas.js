import { z } from 'zod';

// ADR-001: UTC only. z.string().datetime() with no offset option accepts
// solely the 'Z' suffix — local time and offsets are rejected by the schema.
const utcInstant = z.string().datetime();

export const createBookingSchema = z
  .object({
    resource: z.string().min(1),
    start: utcInstant,
    end: utcInstant,
    owner: z.string().min(1),
  })
  .refine((b) => b.start < b.end, { message: 'start must be before end' });
