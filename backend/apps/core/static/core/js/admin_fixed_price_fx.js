/**
 * Bidirectional USD ↔ UZS sync for App Config fixed prices and Spend gift tiers.
 * Editing USD keeps USD exact and updates UZS; editing UZS keeps UZS exact and updates USD.
 */
(function () {
  var RATE_INPUT = "id_fx_usd_uzs_rate";
  var PAIRS = [
    { usd: "id_stars_usd_per_star", uzs: "id_stars_uzs_per_star", last: "id_fx_last_stars" },
    { usd: "id_gifts_usd_per_star", uzs: "id_gifts_uzs_per_star", last: "id_fx_last_gifts" },
    { usd: "id_nft_usd_per_star", uzs: "id_nft_uzs_per_star", last: "id_fx_last_nft" },
    { usd: "id_premium_usd_price_3", uzs: "id_premium_uzs_price_3", last: "id_fx_last_premium_3" },
    { usd: "id_premium_usd_price_6", uzs: "id_premium_uzs_price_6", last: "id_fx_last_premium_6" },
    { usd: "id_premium_usd_price_12", uzs: "id_premium_uzs_price_12", last: "id_fx_last_premium_12" },
    // Spend gift tier change form (threshold stored as USD).
    { usd: "id_threshold_usd", uzs: "id_threshold_uzs", last: "id_fx_last_threshold" },
  ];

  function rate() {
    var el = document.getElementById(RATE_INPUT);
    var n = el ? Number(String(el.value || "").replace(",", ".")) : NaN;
    return Number.isFinite(n) && n > 0 ? n : 12500;
  }

  function parseNum(raw) {
    var n = Number(String(raw || "").replace(/\s+/g, "").replace(",", "."));
    return Number.isFinite(n) ? n : 0;
  }

  function fmtUsd(n) {
    if (!Number.isFinite(n) || n <= 0) return "0";
    return (Math.round(n * 1e6) / 1e6).toFixed(6).replace(/\.?0+$/, "") || "0";
  }

  function fmtUzs(n) {
    if (!Number.isFinite(n) || n <= 0) return "0";
    var rounded = Math.round(n * 100) / 100;
    if (typeof window.starpayFormatUzsAmount === "function") {
      return window.starpayFormatUzsAmount(String(rounded));
    }
    var text = rounded.toFixed(2).replace(/\.?0+$/, "");
    var parts = text.split(".");
    parts[0] = parts[0].replace(/\B(?=(\d{3})+(?!\d))/g, " ");
    return parts.join(".");
  }

  function bindPair(pair) {
    var usd = document.getElementById(pair.usd);
    var uzs = document.getElementById(pair.uzs);
    var last = document.getElementById(pair.last);
    if (!usd || !uzs) return;

    var syncing = false;

    function setLast(side) {
      if (last) last.value = side;
    }

    usd.addEventListener("input", function () {
      if (syncing) return;
      syncing = true;
      setLast("usd");
      var v = parseNum(usd.value);
      uzs.value = v > 0 ? fmtUzs(v * rate()) : "0";
      syncing = false;
    });

    uzs.addEventListener("input", function () {
      if (syncing) return;
      syncing = true;
      setLast("uzs");
      var v = parseNum(uzs.value);
      usd.value = v > 0 ? fmtUsd(v / rate()) : "0";
      syncing = false;
    });
  }

  function init() {
    PAIRS.forEach(bindPair);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
