/**
 * Case drop skin picker: searches market.csgo through the admin proxy endpoint.
 * Selecting a row only fills a hidden input — the catalog row is created on save.
 */
(function () {
  const DEBOUNCE_MS = 300;
  let categoriesPromise = null;

  function loadCategories(url) {
    if (!categoriesPromise) {
      categoriesPromise = fetch(url, { credentials: "same-origin" })
        .then((response) => (response.ok ? response.json() : { categories: [] }))
        .then((data) => data.categories || [])
        .catch(() => []);
    }
    return categoriesPromise;
  }

  function formatRow(row) {
    const parts = [row.category, row.exterior].filter(Boolean).join(" · ");
    const volume = row.volume ? ` · vol ${row.volume}` : "";
    return {
      title: row.skin_ref,
      meta: `${parts}${volume}`,
      price: `$${row.market_price_usd} → $${row.buy_price_usd}`,
    };
  }

  function isTemplateRow(root) {
    // The admin keeps a hidden __prefix__ row it clones for new inlines; wiring it
    // would mark the clones as ready and leave them dead.
    return Boolean(root.closest(".empty-form")) || root.innerHTML.includes("__prefix__");
  }

  function initPicker(root) {
    if (root.dataset.StarPayReady === "1" || isTemplateRow(root)) return;
    root.dataset.StarPayReady = "1";

    const searchUrl = root.dataset.searchUrl;
    const categoriesUrl = root.dataset.categoriesUrl;
    const valueInput = root.querySelector('[data-role="value"]');
    const selectedName = root.querySelector('[data-role="selected-name"]');
    const toggle = root.querySelector('[data-role="toggle"]');
    const panel = root.querySelector('[data-role="panel"]');
    const closeButton = root.querySelector('[data-role="close"]');
    const query = root.querySelector('[data-role="query"]');
    const category = root.querySelector('[data-role="category"]');
    const exterior = root.querySelector('[data-role="exterior"]');
    const quality = root.querySelector('[data-role="quality"]');
    const minPrice = root.querySelector('[data-role="min-price"]');
    const maxPrice = root.querySelector('[data-role="max-price"]');
    const sort = root.querySelector('[data-role="sort"]');
    const status = root.querySelector('[data-role="status"]');
    const results = root.querySelector('[data-role="results"]');

    let timer = null;
    let requestId = 0;

    function openPanel() {
      panel.hidden = false;
      loadCategories(categoriesUrl).then((values) => {
        if (category.options.length > 1) return;
        values.forEach((value) => {
          const option = document.createElement("option");
          option.value = value;
          option.textContent = value;
          category.appendChild(option);
        });
      });
      query.focus();
    }

    function closePanel() {
      panel.hidden = true;
    }

    function select(row) {
      valueInput.value = row.skin_ref;
      selectedName.textContent = row.skin_ref;
      selectedName.classList.remove("starpay-skin-picker__placeholder");
      valueInput.dispatchEvent(new Event("change", { bubbles: true }));
      closePanel();
    }

    function render(data) {
      results.textContent = "";
      if (!data.rows.length) {
        status.textContent = data.message || status.dataset.empty || "—";
        return;
      }
      status.textContent = data.summary || "";
      data.rows.forEach((row) => {
        const view = formatRow(row);
        const item = document.createElement("li");
        item.className = "starpay-skin-picker__result";

        const button = document.createElement("button");
        button.type = "button";
        button.className = "starpay-skin-picker__result-button";
        button.addEventListener("click", () => select(row));

        const title = document.createElement("span");
        title.className = "starpay-skin-picker__result-title";
        title.textContent = view.title;

        const meta = document.createElement("span");
        meta.className = "starpay-skin-picker__result-meta";
        meta.textContent = view.meta;

        const price = document.createElement("span");
        price.className = "starpay-skin-picker__result-price";
        price.textContent = view.price;

        button.append(title, meta, price);
        item.appendChild(button);
        results.appendChild(item);
      });
    }

    function search() {
      const params = new URLSearchParams();
      params.set("q", query.value.trim());
      if (category.value) params.set("category", category.value);
      if (exterior.value) params.set("exterior", exterior.value);
      if (quality.value) params.set("quality", quality.value);
      if (minPrice.value) params.set("min_price", minPrice.value);
      if (maxPrice.value) params.set("max_price", maxPrice.value);
      if (sort.value) params.set("sort", sort.value);

      const currentRequest = ++requestId;
      status.textContent = status.dataset.loading || "…";
      fetch(`${searchUrl}?${params.toString()}`, { credentials: "same-origin" })
        .then((response) => {
          if (!response.ok) throw new Error(String(response.status));
          return response.json();
        })
        .then((data) => {
          if (currentRequest !== requestId) return;
          render(data);
        })
        .catch(() => {
          if (currentRequest !== requestId) return;
          results.textContent = "";
          status.textContent = status.dataset.error || "market.csgo error";
        });
    }

    function scheduleSearch() {
      if (timer) window.clearTimeout(timer);
      timer = window.setTimeout(search, DEBOUNCE_MS);
    }

    toggle.addEventListener("click", () => (panel.hidden ? openPanel() : closePanel()));
    closeButton.addEventListener("click", closePanel);
    query.addEventListener("input", scheduleSearch);
    [category, exterior, quality, sort].forEach((control) =>
      control.addEventListener("change", search),
    );
    [minPrice, maxPrice].forEach((control) => control.addEventListener("input", scheduleSearch));
    query.addEventListener("keydown", (event) => {
      if (event.key === "Escape") closePanel();
    });
  }

  function initAll(scope) {
    (scope || document).querySelectorAll(".starpay-skin-picker").forEach(initPicker);
  }

  document.addEventListener("DOMContentLoaded", function () {
    initAll(document);
    // Inline rows are cloned by the admin formset JS, which does not always emit
    // a native formset:added event — observe the DOM instead of guessing.
    const observer = new MutationObserver((records) => {
      records.forEach((record) => {
        record.addedNodes.forEach((node) => {
          if (node.nodeType !== 1) return;
          if (node.classList.contains("starpay-skin-picker")) initPicker(node);
          else initAll(node);
        });
      });
    });
    observer.observe(document.body, { childList: true, subtree: true });
  });
})();
