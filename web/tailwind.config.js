/** @type {import('tailwindcss').Config} */
module.exports = {
  content: [
    "./app/**/*.{js,ts,jsx,tsx,mdx}",
    "./pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./components/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  darkMode: "class",
  theme: {
    extend: {
      colors: {
        primary: {
          DEFAULT: "#0F766E", // teal
          dark: "#0D655E",
          light: "#14B8A6",
        },
        danger: {
          DEFAULT: "#B91C1C",
          warning: "#B45309", // amber refusal
        },
        surface: {
          light: "#FFFFFF",
          dark: "#0B1220",
          cardDark: "#131C31",
          borderDark: "#1E293B",
        },
      },
      borderRadius: {
        chip: "999px",
        card: "8px",
      },
    },
  },
  plugins: [],
};

