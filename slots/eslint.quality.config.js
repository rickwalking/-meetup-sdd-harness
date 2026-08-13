import sonarjs from 'eslint-plugin-sonarjs';

// Quality lane ONLY (the base eslint.config.js handles correctness/style).
// The ratchet hash-locks this file: raising a threshold or downgrading a
// severity here invalidates the baseline until a human-gated rebaseline.
export default [
  {
    files: ['src/**/*.js'],
    plugins: { sonarjs },
    rules: {
      complexity: ['error', 10],
      'max-lines': ['error', 400],
      'max-lines-per-function': ['error', 80],
      'sonarjs/cognitive-complexity': ['error', 15],
    },
  },
];
