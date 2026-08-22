/**
 * Dynamic add/remove rows for volume discount tiers (min_qty + percent).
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

  var REMOVE_CLASS =
    "vol-disc-remove border border-red-300 dark:border-red-700 rounded-default shadow-xs " +
    "px-3 py-2 text-sm font-medium whitespace-nowrap " +
    "bg-white dark:bg-base-900 text-red-600 dark:text-red-400 " +
    "hover:bg-red-50 dark:hover:bg-red-950/40 cursor-pointer";

  function createRow(name) {
    var row = document.createElement("div");
    row.className = "vol-disc-row";

    var qty = document.createElement("input");
    qty.type = "number";
    qty.name = name + "_min_qty";
    qty.className = INPUT_CLASS + " vol-disc-col-qty";
    qty.min = "1";
    qty.step = "1";
    qty.setAttribute("inputmode", "numeric");
    qty.setAttribute("autocomplete", "off");
    qty.placeholder = "From";

    var pct = document.createElement("input");
    pct.type = "number";
    pct.name = name + "_percent";
    pct.className = INPUT_CLASS + " vol-disc-col-pct";
    pct.min = "0";
    pct.max = "50";
    pct.step = "0.1";
    pct.setAttribute("inputmode", "decimal");
    pct.setAttribute("autocomplete", "off");
    pct.placeholder = "%";

    var remove = document.createElement("button");
    remove.type = "button";
    remove.className = REMOVE_CLASS;
    remove.setAttribute("aria-label", "Remove");
    remove.textContent = "Remove";

    row.appendChild(qty);
    row.appendChild(pct);
    row.appendChild(remove);
    return row;
  }

  function bindWidget(root) {
    var name = root.getAttribute("data-name");
    if (!name) return;
    var list = root.querySelector(".vol-disc-list");
    var addBtn = root.querySelector(".vol-disc-add");
    if (!list || !addBtn) return;

    addBtn.addEventListener("click", function () {
      list.appendChild(createRow(name));
    });

    list.addEventListener("click", function (ev) {
      var btn = ev.target.closest(".vol-disc-remove");
      if (!btn || !list.contains(btn)) return;
      var row = btn.closest(".vol-disc-row");
      if (!row) return;
      var rows = list.querySelectorAll(".vol-disc-row");
      if (rows.length <= 1) {
        row.querySelectorAll("input").forEach(function (input) {
          input.value = "";
        });
        return;
      }
      row.remove();
    });
  }

  function init() {
    document.querySelectorAll(".vol-disc-widget").forEach(bindWidget);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
