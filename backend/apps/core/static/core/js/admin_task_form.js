/**
 * TaskDefinition admin: show target_count only for invite/buy metrics.
 */
(function () {
  var COUNT_METRICS = { invite_count: true, buy_count: true };

  function targetRow() {
    return (
      document.querySelector(".form-row.field-target_count") ||
      document.querySelector(".field-box.field-target_count") ||
      document.querySelector("[class*='field-target_count']") ||
      (document.getElementById("id_target_count") &&
        document.getElementById("id_target_count").closest(".form-row, .flex, div"))
    );
  }

  function syncTargetCount() {
    var metricSelect = document.getElementById("id_metric");
    var row = targetRow();
    if (!metricSelect || !row) return;
    var show = Boolean(COUNT_METRICS[metricSelect.value || ""]);
    row.style.display = show ? "" : "none";
    var input = document.getElementById("id_target_count");
    if (input) {
      input.required = show;
      if (!show && (!input.value || input.value === "0")) {
        input.value = "1";
      }
    }
  }

  document.addEventListener("DOMContentLoaded", function () {
    syncTargetCount();
    var metricSelect = document.getElementById("id_metric");
    if (metricSelect) {
      metricSelect.addEventListener("change", syncTargetCount);
    }
  });
})();
