/**
 * Stars volume max % — live preview of auto-spread package tiers.
 * Mirrors backend build_auto_stars_volume_tiers (step preference 0.5; every package > 0%).
 */
(function () {
  function niceStep(maxPct) {
    var candidates = [0.5, 1, 0.25, 0.1];
    for (var i = 0; i < candidates.length; i++) {
      var step = candidates[i];
      if (Math.abs(maxPct % step) < 1e-9) return step;
    }
    return 0.5;
  }

  function buildTiers(maxPct, quantities) {
    maxPct = Math.max(0, Math.min(50, Number(maxPct) || 0));
    var qtys = (quantities || [])
      .map(function (q) {
        return parseInt(q, 10);
      })
      .filter(function (q) {
        return Number.isFinite(q) && q > 0;
      })
      .sort(function (a, b) {
        return a - b;
      });
    // unique
    qtys = qtys.filter(function (q, i, arr) {
      return i === 0 || q !== arr[i - 1];
    });
    if (!qtys.length || maxPct <= 0) return [];

    var step = niceStep(maxPct);
    var minPct = Math.min(step, maxPct);
    var n = qtys.length;
    var out = [];
    for (var i = 0; i < n; i++) {
      var pct;
      if (n === 1) pct = maxPct;
      else if (i === n - 1) pct = maxPct;
      else if (i === 0) pct = minPct;
      else {
        var raw = minPct + (i / (n - 1)) * (maxPct - minPct);
        pct = Math.round(raw / step) * step;
        pct = Math.max(minPct, Math.min(maxPct, Math.round(pct * 100) / 100));
      }
      out.push({ qty: qtys[i], pct: pct });
    }
    var best = 0;
    for (var j = 0; j < out.length; j++) {
      if (out[j].pct < best) out[j].pct = best;
      best = out[j].pct;
    }
    if (out.length) {
      out[out.length - 1].pct = maxPct;
      if (out[0].pct <= 0) out[0].pct = minPct;
    }
    return out;
  }

  function formatPct(pct) {
    var n = Number(pct);
    if (!Number.isFinite(n)) return "0";
    if (Math.abs(n - Math.round(n)) < 1e-9) return String(Math.round(n));
    return String(Math.round(n * 100) / 100);
  }

  function renderPreview(list, tiers, starSrc) {
    list.innerHTML = "";
    if (!tiers.length) {
      var empty = document.createElement("li");
      empty.className = "vol-disc-preview-empty";
      empty.textContent = "No volume discount (max is 0).";
      list.appendChild(empty);
      return;
    }
    tiers.forEach(function (row) {
      var li = document.createElement("li");
      var qty = document.createElement("span");
      qty.className = "vol-disc-preview-qty";
      qty.appendChild(document.createTextNode(String(row.qty)));
      if (starSrc) {
        var img = document.createElement("img");
        img.className = "vol-disc-preview-star";
        img.src = starSrc;
        img.alt = "";
        img.width = 14;
        img.height = 14;
        img.loading = "lazy";
        qty.appendChild(img);
      }
      var pct = document.createElement("span");
      pct.className = "vol-disc-preview-pct";
      pct.textContent = "−" + formatPct(row.pct) + "%";
      li.appendChild(qty);
      li.appendChild(pct);
      list.appendChild(li);
    });
  }

  function bindWidget(root) {
    var inputId = root.getAttribute("data-input-id");
    var packagesCsv = root.getAttribute("data-packages") || "";
    var starSrc = root.getAttribute("data-star-src") || "";
    var quantities = packagesCsv
      ? packagesCsv.split(",").map(function (s) {
          return s.trim();
        })
      : [];
    var input = inputId ? document.getElementById(inputId) : root.querySelector("input");
    var list = root.querySelector(".vol-disc-preview");
    if (!input || !list) return;

    function refresh() {
      renderPreview(list, buildTiers(input.value, quantities), starSrc);
    }

    input.addEventListener("input", refresh);
    input.addEventListener("change", refresh);
  }

  function init() {
    document.querySelectorAll(".vol-disc-max-widget").forEach(bindWidget);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
