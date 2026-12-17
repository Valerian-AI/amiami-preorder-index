/** Tailwind is compiled ahead of time into static/css/app.css, so the app works offline. */
module.exports = {
  content: ["./templates/**/*.html", "./static/js/app.js"],
  theme: { extend: {} },
  plugins: [],
};
