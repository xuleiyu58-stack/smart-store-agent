import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./src/pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/components/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/app/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        brand: {
          50: "#EEF3F8",
          100: "#D9E4F0",
          200: "#B3C9E1",
          500: "#2C5282",
          600: "#1E3A5F",
          700: "#162D4B",
          800: "#102138",
          900: "#0A1626",
        },
        surface: {
          canvas: "#F8FAFC",
          card: "#FFFFFF",
          subtle: "#F1F5F9",
        },
      },
      fontFamily: {
        sans: [
          '"Segoe UI Variable"',
          '"PingFang SC"',
          '"Hiragino Sans GB"',
          '"Microsoft YaHei UI"',
          '"Microsoft YaHei"',
          "-apple-system",
          "BlinkMacSystemFont",
          "sans-serif",
        ],
        mono: [
          '"Cascadia Code"',
          '"JetBrains Mono"',
          "Consolas",
          "ui-monospace",
          "SFMono-Regular",
          "monospace",
        ],
      },
      boxShadow: {
        card: "0 1px 2px rgba(15, 23, 42, 0.04), 0 1px 3px rgba(15, 23, 42, 0.03)",
        elevated: "0 4px 12px rgba(15, 23, 42, 0.06), 0 1px 2px rgba(15, 23, 42, 0.04)",
      },
    },
  },
  plugins: [],
};

export default config;
