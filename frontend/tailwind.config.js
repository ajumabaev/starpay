/** @type {import('tailwindcss').Config} */
module.exports = {
  content: [
    './index.html',
    './src/**/*.{js,ts,jsx,tsx}',
  ],
  theme: {
    extend: {
      colors: {
        primary: 'var(--bg-primary)',
        secondary: 'var(--bg-secondary)',
        accent: 'var(--accent-primary)',
        'accent-muted': 'var(--accent-secondary)',
        'on-primary': 'var(--text-primary)',
        'on-secondary': 'var(--text-secondary)',
        muted: 'var(--text-muted)',
        error: 'var(--text-error)',
        success: 'var(--text-success)',
        warning: '#FBBF24',
      },
      fontFamily: {
        sans: ['Inter', '-apple-system', 'BlinkMacSystemFont', 'Segoe UI', 'Roboto', 'sans-serif'],
      },
      spacing: {
        '4.5': '1.125rem',
        '5.5': '1.375rem',
        '13': '3.25rem',
      },
      borderRadius: {
        '3xl': '1.5rem',
        '4xl': '2rem',
      },
      fontSize: {
        '11px': '0.6875rem',
        '13px': '0.8125rem',
      },
    },
  },
  plugins: [],
};
