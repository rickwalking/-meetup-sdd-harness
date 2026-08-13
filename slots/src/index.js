import { createApp } from './app.js';
import { createDb } from './db/repository.js';

const PORT = process.env.PORT ?? 3000;

const db = createDb();
const app = createApp(db);

app.listen(PORT, () => {
  console.log(`slots listening on :${PORT}`);
});
