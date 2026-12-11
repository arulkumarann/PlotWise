const c = (v) => `rgb(var(${v}) / <alpha-value>)`

/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  darkMode: ['class', '[data-theme="dark"]'],
  theme: {
    extend: {
      colors: {
        ink: c('--ink'),
        muted: c('--muted'),
        line: c('--line'),
        card: c('--card'),
        base: c('--base'),
        brand: { DEFAULT: c('--brand'), soft: c('--brand-soft'), deep: c('--brand-deep') },
        ok: c('--ok'),
        warn: c('--warn'),
        bad: c('--bad'),
      },
      fontFamily: {
        display: ['"Instrument Serif"', 'Georgia', 'serif'],
        sans: ['"Inter Variable"', 'Inter', 'system-ui', 'sans-serif'],
        mono: ['"JetBrains Mono"', 'ui-monospace', 'monospace'],
      },
      borderRadius: { '4xl': '2rem' },
      boxShadow: {
        glow: '0 10px 30px -8px rgb(var(--brand) / 0.55)',
        soft: '0 20px 50px -24px rgb(var(--ink) / 0.25)',
      },
      keyframes: {
        shimmer: { '0%': { backgroundPosition: '-200% 0' }, '100%': { backgroundPosition: '200% 0' } },
        float: { '0%,100%': { transform: 'translateY(0)' }, '50%': { transform: 'translateY(-8px)' } },
        pulseRing: { '0%': { boxShadow: '0 0 0 0 rgb(var(--brand) / 0.45)' }, '100%': { boxShadow: '0 0 0 14px rgb(var(--brand) / 0)' } },
      },
      animation: {
        shimmer: 'shimmer 2.2s linear infinite',
        float: 'float 7s ease-in-out infinite',
        pulseRing: 'pulseRing 1.6s ease-out infinite',
      },
    },
  },
  plugins: [],
}
