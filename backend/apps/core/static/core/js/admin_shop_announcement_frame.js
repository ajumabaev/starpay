/**
 * Shop announcement form — show upload fields for locale/theme toggles.
 */
(function () {
  var LOCALES = ["en", "ru", "uz"];
  var APPEARANCES = ["light", "dark"];

  var ALL_FIELDS = ["image"]
    .concat(["image_light", "image_dark"])
    .concat(LOCALES.map(function (loc) {
      return "image_" + loc;
    }))
    .concat(
      LOCALES.flatMap(function (loc) {
        return APPEARANCES.map(function (app) {
          return "image_" + loc + "_" + app;
        });
      }),
    );

  function fieldRow(input) {
    if (!input) return null;
    return (
      input.closest(".form-row") ||
      input.closest(".fieldBox") ||
      input.closest("[class*='field-']") ||
      input.parentElement
    );
  }

  function toggleChecked(name) {
    var el = document.querySelector('input[name="' + name + '"], input[id="id_' + name + '"]');
    if (!el) return true;
    if (el.type === "checkbox") return el.checked;
    return el.value === "on" || el.value === "true" || el.value === "1";
  }

  function activeFields(sameLocales, sameThemes) {
    if (sameLocales && sameThemes) return ["image"];
    if (sameLocales && !sameThemes) return ["image_light", "image_dark"];
    if (!sameLocales && sameThemes) {
      return LOCALES.map(function (loc) {
        return "image_" + loc;
      });
    }
    var out = [];
    LOCALES.forEach(function (loc) {
      APPEARANCES.forEach(function (app) {
        out.push("image_" + loc + "_" + app);
      });
    });
    return out;
  }

  function apply() {
    var sameLocales = toggleChecked("same_image_all_locales");
    var sameThemes = toggleChecked("same_image_all_themes");
    var visible = activeFields(sameLocales, sameThemes);
    ALL_FIELDS.forEach(function (name) {
      var input = document.getElementById("id_" + name);
      var row = fieldRow(input);
      if (!row) return;
      row.style.display = visible.indexOf(name) >= 0 ? "" : "none";
    });
  }

  function bind() {
    ["same_image_all_locales", "same_image_all_themes"].forEach(function (name) {
      var toggle = document.querySelector(
        'input[name="' + name + '"], input[id="id_' + name + '"]',
      );
      if (!toggle) return;
      toggle.addEventListener("change", apply);
      toggle.addEventListener("click", function () {
        setTimeout(apply, 0);
      });
    });
    apply();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bind);
  } else {
    bind();
  }
})();