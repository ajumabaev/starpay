/**
 * Shop announcement carousel rows — add, remove, reorder, file preview.
 */
(function () {
  var INPUT_CLASS =
    "border border-base-200 bg-white font-medium min-w-20 placeholder-base-400 " +
    "rounded-default shadow-xs text-font-default-light text-sm " +
    "focus:outline-2 focus:-outline-offset-2 focus:outline-primary-600 " +
    "group-[.errors]:border-red-600 focus:group-[.errors]:outline-red-600 " +
    "dark:bg-base-900 dark:border-base-700 dark:text-font-default-dark " +
    "dark:group-[.errors]:border-red-500 dark:focus:group-[.errors]:outline-red-500 " +
    "dark:scheme-dark disabled:!bg-base-50 dark:disabled:!bg-base-800 " +
    "px-3 py-2 w-full";

  var BTN_CLASS =
    "border border-base-200 dark:border-base-700 rounded-default shadow-xs " +
    "px-3 py-2 text-sm font-medium whitespace-nowrap " +
    "bg-white dark:bg-base-900 text-font-default-light dark:text-font-default-dark " +
    "hover:bg-base-50 dark:hover:bg-base-800 cursor-pointer";

  var BTN_DANGER_CLASS =
    "deposit-guide-remove border border-red-300 dark:border-red-700 rounded-default shadow-xs " +
    "px-3 py-2 text-sm font-medium whitespace-nowrap " +
    "bg-white dark:bg-base-900 text-red-600 dark:text-red-400 " +
    "hover:bg-red-50 dark:hover:bg-red-950/40 cursor-pointer";

  function reindexRows(list) {
    var rows = list.querySelectorAll(".deposit-guide-row:not(.deposit-guide-row--removed)");
    rows.forEach(function (row, index) {
      row.dataset.index = String(index);
      row.querySelectorAll("[name]").forEach(function (el) {
        el.name = el.name.replace(/_\d+(?=_|$)/, "_" + index);
        if (el.id) el.id = el.id.replace(/_\d+(?=_|$)/, "_" + index);
      });
    });
    return rows.length;
  }

  function createRow(name, index) {
    var row = document.createElement("div");
    row.className = "deposit-guide-row";
    row.dataset.index = String(index);
    row.innerHTML =
      '<input type="hidden" name="' +
      name +
      "_frame_id_" +
      index +
      '" value="">' +
      '<input type="hidden" name="' +
      name +
      "_media_id_" +
      index +
      '" value="">' +
      '<input type="hidden" name="' +
      name +
      "_removed_" +
      index +
      '" value="0" class="deposit-guide-removed-flag">' +
      '<div class="deposit-guide-preview">' +
      '<span class="deposit-guide-thumb-empty">No image</span>' +
      "</div>" +
      '<div class="deposit-guide-fields">' +
      '<label class="deposit-guide-label">Link' +
      '<input type="url" name="' +
      name +
      "_href_" +
      index +
      '" class="' +
      INPUT_CLASS +
      '" maxlength="512" autocomplete="off" placeholder="https://..." required>' +
      "</label>" +
      '<label class="deposit-guide-label">Upload / replace' +
      '<input type="file" name="' +
      name +
      "_file_" +
      index +
      '" accept="image/*" class="deposit-guide-file">' +
      "</label>" +
      '<div class="deposit-guide-actions">' +
      '<button type="button" class="deposit-guide-move-up ' +
      BTN_CLASS +
      '" aria-label="Move up">↑</button>' +
      '<button type="button" class="deposit-guide-move-down ' +
      BTN_CLASS +
      '" aria-label="Move down">↓</button>' +
      '<button type="button" class="' +
      BTN_DANGER_CLASS +
      '">Remove</button>' +
      "</div>" +
      "</div>";
    return row;
  }

  function previewFile(input) {
    var row = input.closest(".deposit-guide-row");
    if (!row) return;
    var preview = row.querySelector(".deposit-guide-preview");
    if (!preview || !input.files || !input.files[0]) return;
    var file = input.files[0];
    var reader = new FileReader();
    reader.onload = function () {
      preview.innerHTML =
        '<img src="' + reader.result + '" alt="" class="deposit-guide-thumb deposit-guide-thumb--wide">';
    };
    reader.readAsDataURL(file);
  }

  function bindWidget(root) {
    if (!root || root.dataset.bound === "1") return;
    root.dataset.bound = "1";

    var name = root.getAttribute("data-name") || "shop_announcement_media";
    var list = root.querySelector(".deposit-guide-list");
    var addBtn = root.querySelector(".deposit-guide-add");
    if (!list || !addBtn) return;

    addBtn.addEventListener("click", function () {
      var index = reindexRows(list);
      var row = createRow(name, index);
      list.appendChild(row);
      root.dataset.nextIndex = String(index + 1);
      var input = row.querySelector('input[type="url"]');
      if (input) input.focus();
    });

    list.addEventListener("click", function (event) {
      var removeBtn = event.target.closest(".deposit-guide-remove");
      if (removeBtn && list.contains(removeBtn)) {
        var row = removeBtn.closest(".deposit-guide-row");
        if (!row) return;
        var flag = row.querySelector(".deposit-guide-removed-flag");
        if (flag) flag.value = "1";
        row.classList.add("deposit-guide-row--removed");
        row.style.display = "none";
        reindexRows(list);
        return;
      }

      var upBtn = event.target.closest(".deposit-guide-move-up");
      if (upBtn && list.contains(upBtn)) {
        var upRow = upBtn.closest(".deposit-guide-row");
        if (!upRow || upRow.classList.contains("deposit-guide-row--removed")) return;
        var prev = upRow.previousElementSibling;
        while (prev && prev.classList.contains("deposit-guide-row--removed")) {
          prev = prev.previousElementSibling;
        }
        if (prev) list.insertBefore(upRow, prev);
        reindexRows(list);
        return;
      }

      var downBtn = event.target.closest(".deposit-guide-move-down");
      if (downBtn && list.contains(downBtn)) {
        var downRow = downBtn.closest(".deposit-guide-row");
        if (!downRow || downRow.classList.contains("deposit-guide-row--removed")) return;
        var next = downRow.nextElementSibling;
        while (next && next.classList.contains("deposit-guide-row--removed")) {
          next = next.nextElementSibling;
        }
        if (next) list.insertBefore(next, downRow);
        reindexRows(list);
      }
    });

    list.addEventListener("change", function (event) {
      var input = event.target.closest(".deposit-guide-file");
      if (input) previewFile(input);
    });
  }

  function init() {
    document.querySelectorAll(".shop-announcement-widget").forEach(bindWidget);
  }

  document.addEventListener("DOMContentLoaded", init);
})();