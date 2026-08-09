/**
 * Dynamic add/remove rows for NFT collection gift type IDs.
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
    "nft-coll-remove border border-red-300 dark:border-red-700 rounded-default shadow-xs " +
    "px-3 py-2 text-sm font-medium whitespace-nowrap " +
    "bg-white dark:bg-base-900 text-red-600 dark:text-red-400 " +
    "hover:bg-red-50 dark:hover:bg-red-950/40 cursor-pointer";

  function createRow(name, value) {
    var row = document.createElement("div");
    row.className = "nft-coll-row";

    var input = document.createElement("input");
    input.type = "text";
    input.name = name + "_item";
    input.value = value || "";
    input.className = INPUT_CLASS;
    input.setAttribute("inputmode", "numeric");
    input.setAttribute("autocomplete", "off");
    input.setAttribute("spellcheck", "false");
    input.placeholder = "Gift type ID";

    var remove = document.createElement("button");
    remove.type = "button";
    remove.className = REMOVE_CLASS;
    remove.setAttribute("aria-label", "Remove");
    remove.textContent = "Remove";

    row.appendChild(input);
    row.appendChild(remove);
    return row;
  }

  function bindWidget(root) {
    if (!root || root.dataset.bound === "1") return;
    root.dataset.bound = "1";

    var name = root.getAttribute("data-name") || "nft_collections";
    var list = root.querySelector(".nft-coll-list");
    var addBtn = root.querySelector(".nft-coll-add");
    if (!list || !addBtn) return;

    addBtn.addEventListener("click", function () {
      var row = createRow(name, "");
      list.appendChild(row);
      var input = row.querySelector("input");
      if (input) input.focus();
    });

    list.addEventListener("click", function (event) {
      var btn = event.target.closest(".nft-coll-remove");
      if (!btn || !list.contains(btn)) return;
      var row = btn.closest(".nft-coll-row");
      if (!row) return;
      row.remove();
      if (!list.querySelector(".nft-coll-row")) {
        list.appendChild(createRow(name, ""));
      }
    });
  }

  function init() {
    document.querySelectorAll(".nft-coll-widget").forEach(bindWidget);
  }

  document.addEventListener("DOMContentLoaded", init);
})();
