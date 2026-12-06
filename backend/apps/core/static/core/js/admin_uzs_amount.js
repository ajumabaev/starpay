/**
 * Live UZS amount formatting: ``100 000`` / ``100 000.01`` (no trailing ``.00``).
 * Bind via ``data-starpay-uzs-format="1"`` or ``input[name="threshold_uzs"]``.
 */
(function () {
  function formatSpacedUzs(raw, opts) {
    var stripFracZeros = !(opts && opts.keepFracZeros);
    var s = String(raw || "").replace(/[^\d.,]/g, "");
    if (!s) {
      return "";
    }
    var sep = "";
    var sepIndex = -1;
    for (var i = 0; i < s.length; i += 1) {
      var ch = s.charAt(i);
      if (ch === "." || ch === ",") {
        sep = ".";
        sepIndex = i;
        break;
      }
    }
    var intRaw = sepIndex >= 0 ? s.slice(0, sepIndex) : s;
    var fracRaw = sepIndex >= 0 ? s.slice(sepIndex + 1).replace(/\D+/g, "") : "";
    intRaw = intRaw.replace(/\D+/g, "");
    if (!intRaw && sep) {
      intRaw = "0";
    }
    var intDigits = intRaw.replace(/^0+(?=\d)/, "") || (intRaw ? "0" : "");
    var spaced = intDigits.replace(/\B(?=(\d{3})+(?!\d))/g, " ");
    if (sepIndex < 0) {
      return spaced;
    }
    if (!stripFracZeros) {
      return spaced + "." + fracRaw;
    }
    var frac = fracRaw.replace(/0+$/, "");
    if (!frac && /[.,]$/.test(String(raw || "").replace(/\s+/g, ""))) {
      return spaced + ".";
    }
    return frac ? spaced + "." + frac : spaced;
  }

  function bind(input) {
    if (!input || input.dataset.starpayUzsFormatBound === "1") {
      return;
    }
    input.dataset.starpayUzsFormatBound = "1";
    input.setAttribute("inputmode", "decimal");
    input.setAttribute("autocomplete", "off");
    input.setAttribute("spellcheck", "false");

    function apply(stripFracZeros) {
      var start = input.selectionStart;
      var before = input.value;
      var formatted = formatSpacedUzs(before, { keepFracZeros: !stripFracZeros });
      if (formatted === before) {
        return;
      }
      var digitsBeforeCaret = before.slice(0, start).replace(/[^\d]/g, "").length;
      var hadSepBeforeCaret = /[.,]/.test(before.slice(0, start));
      input.value = formatted;
      var caret = formatted.length;
      var seen = 0;
      var passedSep = false;
      for (var i = 0; i < formatted.length; i += 1) {
        var ch = formatted.charAt(i);
        if (ch === ".") {
          passedSep = true;
          if (hadSepBeforeCaret && seen >= digitsBeforeCaret) {
            caret = i + 1;
            break;
          }
          continue;
        }
        if (/\d/.test(ch)) {
          seen += 1;
        }
        if (seen >= digitsBeforeCaret && (!hadSepBeforeCaret || passedSep)) {
          caret = i + 1;
          break;
        }
      }
      try {
        input.setSelectionRange(caret, caret);
      } catch (_err) {
        /* ignore */
      }
    }

    input.addEventListener("input", function () {
      apply(false);
    });
    input.addEventListener("blur", function () {
      apply(true);
    });
    apply(true);
  }

  function scan(root) {
    var scope = root && root.querySelectorAll ? root : document;
    scope
      .querySelectorAll('input[data-starpay-uzs-format="1"], input[name="threshold_uzs"]')
      .forEach(bind);
  }

  window.starpayFormatUzsAmount = function (value) {
    return formatSpacedUzs(value, { keepFracZeros: false });
  };

  document.addEventListener("DOMContentLoaded", function () {
    scan(document);
  });
  document.addEventListener("htmx:afterSwap", function (event) {
    scan(event && event.target ? event.target : document);
  });
})();
