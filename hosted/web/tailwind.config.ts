import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        brand: { DEFAULT: "#2f6f4f", light: "#e6f2ec", dark: "#1d4a34" },
      },
    },
  },
  plugins: [],
};

export default config;
