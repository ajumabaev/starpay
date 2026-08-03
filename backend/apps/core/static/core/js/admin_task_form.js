/**
 * Show only task-type–relevant config fields on TaskDefinition admin forms.
 */
(function () {
  function syncTaskFields() {
    var typeSelect = document.getElementById("id_task_type");
    if (!typeSelect) return;
    var type = typeSelect.value || "";
    var map = {
      target: ["invite_users", "deposit_count"],
      channel: ["subscribe_channel"],
      channel_id: ["subscribe_channel"],
      channel_url: ["subscribe_channel"],
    };
    Object.keys(map).forEach(function (name) {
      var row =
        document.querySelector(".form-row.field-" + name) ||
        document.querySelector(".field-" + name) ||
        document.getElementById("id_" + name)?.closest(".form-row, .flex, div");
      if (!row) return;
      var show = map[name].indexOf(type) !== -1;
      row.style.display = show ? "" : "none";
    });
    var configRow =
      document.querySelector(".form-row.field-config") ||
      document.querySelector(".field-config");
    if (configRow) {
      configRow.style.display = "none";
    }
  }

  document.addEventListener("DOMContentLoaded", function () {
    syncTaskFields();
    var typeSelect = document.getElementById("id_task_type");
    if (typeSelect) {
      typeSelect.addEventListener("change", syncTaskFields);
    }
  });
})();
