(function () {
  function formatCardNumber(value) {
    var digits = String(value || "").replace(/\D+/g, "").slice(0, 19);
    var parts = digits.match(/.{1,4}/g);
    return parts ? parts.join(" ") : "";
  }

  function bind(input) {
    if (!input || input.dataset.starpayCardFormatBound === "1") {
      return;
    }
    input.dataset.starpayCardFormatBound = "1";
    input.setAttribute("inputmode", "numeric");
    input.setAttribute("autocomplete", "off");
    input.setAttribute("spellcheck", "false");
    input.setAttribute("maxlength", "23");

    function apply() {
      var start = input.selectionStart;
      var before = input.value;
      var formatted = formatCardNumber(before);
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
    scope.querySelectorAll('input[name="number"]').forEach(bind);
  }

  document.addEventListener("DOMContentLoaded", function () {
    scan(document);
  });
  document.addEventListener("htmx:afterSwap", function (event) {
    scan(event && event.target ? event.target : document);
  });
})();
