/**
 * Uzbekistan phone national formatting: ``90 123 45 67`` (9 digits).
 * Bind via ``data-starpay-uz-phone="1"``. Prefix ``+998`` is a separate readonly span.
 */
(function () {
  function formatNational(raw) {
    var digits = String(raw || "").replace(/\D+/g, "");
    if (digits.indexOf("998") === 0) {
      digits = digits.slice(3);
    } else if (digits.length === 10 && digits.charAt(0) === "8") {
      digits = digits.slice(1);
    }
    digits = digits.slice(0, 9);
    if (!digits) {
      return "";
    }
    var out = digits.slice(0, 2);
    if (digits.length > 2) {
      out += " " + digits.slice(2, 5);
    }
    if (digits.length > 5) {
      out += " " + digits.slice(5, 7);
    }
    if (digits.length > 7) {
      out += " " + digits.slice(7, 9);
    }
    return out;
  }

  function bind(input) {
    if (!input || input.dataset.starpayUzPhoneBound === "1") {
      return;
    }
    input.dataset.starpayUzPhoneBound = "1";
    input.setAttribute("inputmode", "numeric");
    input.setAttribute("autocomplete", "tel-national");
    input.setAttribute("spellcheck", "false");
    input.setAttribute("maxlength", "14");

    function apply() {
      var start = input.selectionStart;
      var before = input.value;
      var formatted = formatNational(before);
      if (formatted === before) {
        return;
      }
      var digitsBeforeCaret = before.slice(0, start).replace(/\D+/g, "").length;
      input.value = formatted;
      var caret = formatted.length;
      var seen = 0;
      for (var i = 0; i < formatted.length; i += 1) {
        if (/\d/.test(formatted.charAt(i))) {
          seen += 1;
        }
        if (seen >= digitsBeforeCaret) {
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

    input.addEventListener("input", apply);
    input.addEventListener("blur", apply);
    apply();
  }

  function scan(root) {
    var scope = root && root.querySelectorAll ? root : document;
    scope.querySelectorAll('input[data-starpay-uz-phone="1"]').forEach(bind);
  }

  window.starpayFormatUzPhone = formatNational;

  document.addEventListener("DOMContentLoaded", function () {
    scan(document);
  });
  document.addEventListener("htmx:afterSwap", function (event) {
    scan(event && event.target ? event.target : document);
  });
})();
