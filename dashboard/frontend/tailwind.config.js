/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{jsx,js}"],
  theme: {
    extend: {
      colors: {
        navy: {
          950: "#060a14",
          900: "#0a0e1a",
          800: "#0f1524",
          700: "#141d30",
          600: "#1a2540",
          500: "#1e2a4a",
        },
        alert: {
          known: "#ef4444",
          fanin: "#3b82f6",
          velocity: "#84cc16",
          spoof: "#a855f7",
        },
        priority: {
          critical: "#dc2626",
          high: "#ef4444",
          elevated: "#f97316",
          review: "#eab308",
          low: "#22c55e",
        },
      },
      fontFamily: {
        mono: ["JetBrains Mono", "Fira Code", "Consolas", "monospace"],
      },
    },
  },
  plugins: [],
};
