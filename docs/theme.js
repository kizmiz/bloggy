// Docs theme: System, Light or Dark. Loaded without defer in <head>, so a pinned theme is
// applied before the page paints; the toggle is added once the page has loaded.
(function () {
  var KEY = "bloggy-theme";
  var NEXT = { system: "light", light: "dark", dark: "system" };
  var LABEL = { system: "System", light: "Light", dark: "Dark" };
  var ICON = {
    system:
      '<circle cx="8" cy="8" r="6" stroke="currentColor" stroke-width="1.4" fill="none"/>' +
      '<path d="M8 2a6 6 0 0 1 0 12Z" fill="currentColor"/>',
    light:
      '<circle cx="8" cy="8" r="3" fill="currentColor"/>' +
      '<path d="M8 1v2M8 13v2M1 8h2M13 8h2M3 3l1.4 1.4M11.6 11.6 13 13M3 13l1.4-1.4M11.6 4.4 13 3" ' +
      'stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/>',
    dark: '<path d="M13.5 10A6 6 0 0 1 6 2.5a6 6 0 1 0 7.5 7.5Z" fill="currentColor"/>',
  };

  function read() {
    try {
      var saved = localStorage.getItem(KEY);
      return saved === "light" || saved === "dark" ? saved : "system";
    } catch (e) {
      return "system";
    }
  }

  function apply(theme) {
    var root = document.documentElement;
    if (theme === "system") root.removeAttribute("data-theme");
    else root.setAttribute("data-theme", theme);
  }

  var theme = read();
  apply(theme);

  function render(button) {
    button.innerHTML =
      '<svg viewBox="0 0 16 16" aria-hidden="true">' + ICON[theme] + "</svg>" + LABEL[theme];
    button.title = "Theme: " + LABEL[theme] + ". Click for " + NEXT[theme] + ".";
    button.setAttribute(
      "aria-label",
      "Theme: " + LABEL[theme] + ". Switch to " + NEXT[theme] + ".",
    );
  }

  document.addEventListener("DOMContentLoaded", function () {
    // Pages with a top bar get it on the right; the tour page puts it under the tagline.
    var home = document.querySelector(".top") || document.querySelector(".side .tag");
    if (!home) return;
    var button = document.createElement("button");
    button.type = "button";
    button.className = "theme-toggle";
    render(button);
    button.addEventListener("click", function () {
      theme = NEXT[theme];
      apply(theme);
      try {
        if (theme === "system") localStorage.removeItem(KEY);
        else localStorage.setItem(KEY, theme);
      } catch (e) {
        // Storage can be refused; the choice still holds while the page is open.
      }
      render(button);
    });
    if (home.classList.contains("top")) home.appendChild(button);
    else home.insertAdjacentElement("afterend", button);
  });
})();
