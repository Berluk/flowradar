/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{vue,js,ts,jsx,tsx}",
  ],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        surface: {
          900: '#0a0e1a',
          800: '#0f1629',
          700: '#141e35',
          600: '#1a2640',
          500: '#1e2d4a',
        },
        accent: {
          cyan:   '#00ffcc',
          red:    '#ff0044',
          amber:  '#ffaa00',
          blue:   '#3b82f6',
          purple: '#8b5cf6',
        },
        border: {
          subtle: '#1e2d4a',
          muted: '#243352',
        }
      },
      fontFamily: {
        mono: ['JetBrains Mono', 'Fira Code', 'Consolas', 'monospace'],
        sans: ['Inter', 'system-ui', 'sans-serif'],
      },
      animation: {
        'pulse-slow': 'pulse 3s cubic-bezier(0.4, 0, 0.6, 1) infinite',
        'glow': 'glow 2s ease-in-out infinite alternate',
        'blink': 'blink 0.9s step-end infinite',
        'wave': 'wave 3s ease-in-out infinite',
        'fade-in': 'fadeIn 0.4s ease-out forwards',
      },
      keyframes: {
        glow: {
          '0%': { boxShadow: '0 0 5px rgba(0,255,204,0.3)' },
          '100%': { boxShadow: '0 0 20px rgba(0,255,204,0.6), 0 0 40px rgba(0,255,204,0.2)' },
        },
        blink: {
          '0%, 100%': { opacity: '1' },
          '50%': { opacity: '0' },
        },
        wave: {
          '0%, 100%': { transform: 'translateY(0)' },
          '50%': { transform: 'translateY(-8px)' },
        },
        fadeIn: {
          '0%': { opacity: '0', transform: 'translateY(6px)' },
          '100%': { opacity: '1', transform: 'translateY(0)' },
        },
      },
      boxShadow: {
        'glow-cyan': '0 0 20px rgba(0,255,204,0.25)',
        'glow-red':  '0 0 20px rgba(255,0,68,0.25)',
        'panel': '0 4px 24px rgba(0,0,0,0.4)',
      }
    },
  },
  plugins: [],
}
