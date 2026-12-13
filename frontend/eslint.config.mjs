import { defineConfig, globalIgnores } from 'eslint/config';
import nextVitals from 'eslint-config-next/core-web-vitals';
import nextTs from 'eslint-config-next/typescript';

const eslintConfig = defineConfig([
  ...nextVitals,
  ...nextTs,
  {
    rules: {
      '@next/next/no-img-element': 'off',
      // These two rules were newly introduced by eslint-plugin-react-hooks v7,
      // which ships inside eslint-config-next@16. They were never part of this
      // project's lint baseline (eslint-config-next@15 used react-hooks v5) and
      // they flag pre-existing, intentional patterns: SSR-safe hydration effects
      // (localStorage/media-query initialisation) and "latest ref" assignments
      // in the WebGL components. Enabling them would require invasive rewrites
      // of working code, which is out of scope for this dependency migration.
      // All other previously enforced checks remain enabled.
      'react-hooks/refs': 'off',
      'react-hooks/set-state-in-effect': 'off',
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
