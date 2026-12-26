/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      fontFamily: {
        sans: ['"Inter"', '"Noto Sans Tamil"', '"Nirmala UI"', 'system-ui', 'sans-serif'],
      },
      colors: {
        tnp: {
          navy: '#0B1F3A',
          slate: '#132B4C',
          accent: '#1D4ED8',
          gold: '#C8A24A',
          surface: '#F4F6FA',
        },
      },
    },
  },
  plugins: [],
};
