import type { Config } from 'tailwindcss';

const config: Config = {
  content: ['./app/**/*.{ts,tsx}', './components/**/*.{ts,tsx}', './lib/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        stage: '#150a05',
        glow: '#3a1a0c',
        ink: '#fbeee3',
        apricot: '#f1b98a',
        cream: '#f6ece2',
        'cream-ink': '#1d110a',
      },
      fontFamily: {
        sans: ['var(--font-inter)', 'Inter', 'system-ui', 'sans-serif'],
        display: ['var(--font-inter-tight)', 'Inter Tight', 'Inter', 'system-ui', 'sans-serif'],
      },
      maxWidth: { prose: '78ch' },
    },
  },
  plugins: [],
};

export default config;
