// Applies the saved theme before the first paint, so the page never flashes the wrong one.
// Same as ui-kit's themeInitScript("homelab_kit.theme", "dark"); main.tsx's ThemeProvider takes over from here.
(function () {
  try {
    var m = localStorage.getItem("homelab_kit.theme") || "dark";
    if (m === "system") m = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    document.documentElement.setAttribute("data-theme", m);
    document.documentElement.style.colorScheme = m;
  } catch (e) {}
})();
