/**
 * PrizeSlotConfig admin: show kind-specific reward fields only.
 */
(function () {
  var KIND_FIELDS = {
    stars: ["stars_amount"],
    gift: ["telegram_gift"],
    nft: ["nft_asset"],
    premium: ["premium_months"],
  };
  var ALL_FIELDS = ["stars_amount", "premium_months", "telegram_gift", "nft_asset"];

  function fieldRow(name) {
    return (
      document.querySelector(".form-row.field-" + name) ||
      document.querySelector(".field-box.field-" + name) ||
      document.querySelector("[class*='field-" + name + "']") ||
      (document.getElementById("id_" + name) &&
        document.getElementById("id_" + name).closest(".form-row, .flex, div"))
    );
  }

  function syncKindFields() {
    var kindSelect = document.getElementById("id_kind");
    if (!kindSelect) return;
    var kind = kindSelect.value || "";
    var visible = KIND_FIELDS[kind] || [];
    ALL_FIELDS.forEach(function (name) {
      var row = fieldRow(name);
      if (!row) return;
      var show = visible.indexOf(name) !== -1;
      row.style.display = show ? "" : "none";
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    syncKindFields();
    var kindSelect = document.getElementById("id_kind");
    if (kindSelect) {
      kindSelect.addEventListener("change", syncKindFields);
    }
  });
})();
