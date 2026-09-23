/** Locale tabs — switch panels for en/ru/uz fields. */
(function () {
  function bind(root) {
    if (root.getAttribute("data-sp-bound") === "1") return;
    root.setAttribute("data-sp-bound", "1");
    var tabs = root.querySelectorAll(".sp-locale-tab");
    var panels = root.querySelectorAll(".sp-locale-panel");
    tabs.forEach(function (tab) {
      tab.addEventListener("click", function () {
        var target = tab.getAttribute("data-panel");
        tabs.forEach(function (t) {
          var on = t === tab;
          t.classList.toggle("is-active", on);
          t.setAttribute("aria-selected", on ? "true" : "false");
        });
        panels.forEach(function (p) {
          var on = p.id === target;
          p.classList.toggle("is-active", on);
          if (on) p.removeAttribute("hidden");
          else p.setAttribute("hidden", "hidden");
        });
      });
    });
  }

  function init(scope) {
    (scope || document).querySelectorAll("[data-sp-locale-tabs]").forEach(bind);
  }

  document.addEventListener("DOMContentLoaded", function () {
    init(document);
  });
  document.addEventListener("formset:added", function (ev) {
    init(ev.target || document);
  });
})();
