import { defineConfig, globalIgnores } from 'eslint/config';
import nextVitals from 'eslint-config-next/core-web-vitals';
import nextTs from 'eslint-config-next/typescript';

const eslintConfig = defineConfig([
  ...nextVitals,
  ...nextTs,
  {
    rules: {
      // Kept disabled exactly as in the previous .eslintrc.json: plain <img>
      // elements are an accepted pattern in this project.
      '@next/next/no-img-element': 'off',
      // react-hooks/refs and react-hooks/set-state-in-effect (new in
      // eslint-plugin-react-hooks v7, which ships with eslint-config-next@16)
      // are intentionally left ENABLED here. The handful of pre-existing
      // patterns that genuinely require them are excepted line-by-line in the
      // source files with documented `eslint-disable-next-line` comments.
    },
  },
  // Override default ignores of eslint-config-next.
  globalIgnores([
    // Default ignores of eslint-config-next:
    '.next/**',
    'out/**',
    'build/**',
    'next-env.d.ts',
  ]),
]);

export default eslintConfig;
