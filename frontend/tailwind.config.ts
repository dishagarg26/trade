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
          DEFAULT: "#6366F1",
          hover: "#4F46E5",
          soft: "rgba(99, 102, 241, 0.16)",
        },
        cyanbrand: "#06B6D4",
        violetbrand: "#A855F7",
        profit: "#10B981",
        loss: "#F43F5E",
        warn: "#F59E0B",
      },
    },
  },
  plugins: [],
};

export default config;
