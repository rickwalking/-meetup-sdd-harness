import { defineConfig } from 'vitest/config';

export default defineConfig({
  test: {
    // Native modules (better-sqlite3): never switch to the threads pool.
    // Vitest 4 defaults to 'forks'; pinned here so nobody "optimizes" it away.
    pool: 'forks',
    passWithNoTests: true,
    coverage: {
      provider: 'v8',
      // Without include, unimported files vanish from the report and inflate %.
      include: ['src/**/*.js'],
      // Entrypoint only wires listen(); not unit-testable. Integration covers the app via supertest.
      exclude: ['src/index.js'],
      reporter: ['text', 'json-summary'],
      thresholds: {
        // The committed floor. It only goes UP, via `npm run ratchet` (human-gated).
        lines: 100,
        functions: 100,
        branches: 90.9,
        statements: 100,
      },
    },
  },
});
