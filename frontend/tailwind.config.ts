import type { Config } from "tailwindcss";

const config: Config = {
  darkMode: "class",
  content: [
    "./src/pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/components/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/app/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      fontFamily: {
        sans: ["var(--font-inter)", "system-ui", "sans-serif"],
        mono: ["var(--font-mono)", "ui-monospace", "monospace"],
      },
      colors: {
        canvas: "var(--bg-canvas)",
        surface: "var(--bg-surface)",
        elevated: "var(--bg-elevated)",
        border: "var(--border-subtle)",
        foreground: "var(--text-primary)",
        muted: "var(--text-muted)",
        accent: {
          DEFAULT: "#4F6EF7",
          hover: "#3E5DE8",
          soft: "rgba(79, 110, 247, 0.14)",
        },
        profit: "#10B981",
        loss: "#EF4444",
        warn: "#F59E0B",
      },
    },
  },
  plugins: [],
};

export default config;
