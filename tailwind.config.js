/** @type {import('tailwindcss').Config} */
module.exports = {
  // The device decides, unless the settings page set a theme: <html data-theme="…">.
  darkMode: ["variant", [
    '@media (prefers-color-scheme: dark) { &:not(:is([data-theme="light"] *)) }',
    '&:is([data-theme="dark"] *)',
  ]],
  content: ["./app/templates/**/*.html", "./app/static/**/*.js"],
  theme: {
    extend: {},
  },
  plugins: [],
}
