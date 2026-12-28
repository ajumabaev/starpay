/** Inline boot scripts for root layout <head> — must run before React hydrates. */

/**
 * Loads telegram-web-app.js only when the page can be a Mini App (launch params in the hash,
 * a persisted session, a Telegram WebView bridge, an iframe host or a Telegram UA). Plain
 * browser visits and crawlers skip the render-blocking third-party script entirely.
 * `window.__starpayTg` records the decision so boot code does not wait for a script that is absent.
 * The script is appended, not injected with document.write: a parser-blocking cross-site
 * document.write is what Chrome drops on a weak connection.
 */
export const STARPay_TG_LOADER = `(function(){var U="https://telegram.org/js/telegram-web-app.js";function add(){if(document.querySelector("script[data-starpay-tg]"))return;var s=document.createElement("script");s.src=U;s.async=true;s.setAttribute("data-starpay-tg","1");s.onload=s.onerror=function(){try{s.remove()}catch(e){}};document.head.appendChild(s)}try{var need=(location.hash||"").indexOf("tgWebApp")>-1;if(!need){try{need=!!sessionStorage.getItem("__telegram__initParams")}catch(e){}}if(!need)need=!!(window.TelegramWebviewProxy||window.TelegramWebview||window.TelegramGameProxy);if(!need)need=/Telegram/i.test(navigator.userAgent||"");if(!need){try{need=window.parent!==window}catch(e){need=true}}window.__starpayTg=need;if(need)add()}catch(e){window.__starpayTg=true;add()}})();`;

/**
 * Drops a parser-inserted Telegram tag left by an older document.write loader.
 * The current loader marks its own tag and removes it after load, so leave that one alone.
 */
export const STARPay_TG_LOADER_CLEANUP = `(function(){try{var l=document.querySelectorAll('script[src^="https://telegram.org/js/telegram-web-app.js"]');for(var i=0;i<l.length;i++){if(l[i].getAttribute("data-starpay-tg"))continue;l[i].parentNode.removeChild(l[i])}}catch(e){}})();`;

/**
 * Mini App must never paint the landing: the React redirect below runs after SSR HTML is
 * already painted, which flashes the marketing page. This runs in <head> before <body> and
 * hands the Mini App straight to /{lang}/shop when it lands on the marketing home.
 */
export const STARPay_MINI_APP_REDIRECT_BOOT = `(function(){try{var K={en:1,ru:1,uz:1};var seg=location.pathname.split("/");var loc=(seg[1]&&K[seg[1]])?seg[1]:null;var rest=(loc?seg.slice(2):seg.slice(1)).filter(Boolean);var isHome=rest.length===0||rest[0]==="marketing"||rest[0]==="offer";if(!isHome)return;var need=window.__starpayTg;if(need===undefined){try{need=!!(window.Telegram&&window.Telegram.WebApp&&String(window.Telegram.WebApp.initData||"").trim())}catch(e){need=false}}if(!need)return;location.replace("/"+(loc||"ru")+"/shop")}catch(e){}})();`;

export const STARPay_POINTER_BOOT = `(function(){try{var p=Element.prototype,r=p.releasePointerCapture;if(!r)return;p.releasePointerCapture=function(id){try{if(this.hasPointerCapture&&this.hasPointerCapture(id))r.call(this,id)}catch(e){if(e&&e.name!=="NotFoundError")throw e}};var s=p.setPointerCapture;if(s){p.setPointerCapture=function(id){try{s.call(this,id)}catch(e){if(e&&e.name!=="NotFoundError"&&e.name!=="InvalidStateError")throw e}}}}catch(e){}})();`;

export const STARPay_LOCALE_BOOT = `(function(){try{var K={en:1,ru:1,uz:1},loc=null;try{var s=localStorage.getItem("starpay-locale");if(K[s])loc=s}catch(e){}if(!loc){var m=document.cookie.match(/(?:^|; )starpay-locale=([^;]*)/);var c=m&&decodeURIComponent(m[1]);if(K[c])loc=c}if(!loc){var tg=window.Telegram&&window.Telegram.WebApp&&window.Telegram.WebApp.initDataUnsafe&&window.Telegram.WebApp.initDataUnsafe.user;var tgl=tg&&tg.language_code?tg.language_code.slice(0,2):null;if(K[tgl])loc=tgl}if(!loc){var p=location.pathname.split("/")[1];if(K[p])loc=p}if(!loc){var n=(navigator.language||"").slice(0,2);if(K[n])loc=n}if(loc)document.documentElement.lang=loc}catch(e){}})();`;

/** Theme on <html> before paint — system on marketing landing for guests; else stored preference. */
export const STARPay_THEME_BOOT = `(function(){try{var K={system:1,light:1,dark:1},pref="system";var seg=location.pathname.split("/");var LK={en:1,ru:1,uz:1};var loc=(seg[1]&&LK[seg[1]])?seg[1]:null;var rest=(loc?seg.slice(2):seg.slice(1)).filter(Boolean);var isOffer=rest[0]==="offer";var isHome=rest.length===0||rest[0]==="marketing"||isOffer;if(!isHome&&rest[0]==="legal"){var LD={terms:1,privacy:1,cookies:1};if(LD[rest[1]])isHome=true}var hasSession=false;try{hasSession=localStorage.getItem("starpay-has-session")==="1"}catch(e){}if(!isOffer&&!(isHome&&!hasSession)){try{var s=localStorage.getItem("starpay-theme-mode");if(K[s])pref=s}catch(e){}}function tgActive(){try{var t=window.Telegram&&window.Telegram.WebApp;return t&&String(t.initData||"").trim().length>0}catch(e){return false}}function sysDark(){try{return window.matchMedia("(prefers-color-scheme: dark)").matches}catch(e){return true}}var eff=pref==="light"?"light":pref==="dark"?"dark":(sysDark()?"dark":"light");if(pref==="system"&&tgActive()){try{var cs=window.Telegram.WebApp.colorScheme;if(cs==="light"||cs==="dark")eff=cs}catch(e){}}var d=document.documentElement;d.classList.remove("light","dark");d.classList.add(eff);d.style.colorScheme=eff;function syncTgChrome(){try{var t=window.Telegram&&window.Telegram.WebApp;if(!tgActive())return;var C=eff==="light"?["#f4f3ef","#f4f3ef","#ffffff"]:["#080808","#080808","#080808"];t.setHeaderColor&&t.setHeaderColor(C[0]);t.setBackgroundColor&&t.setBackgroundColor(C[1]);t.setBottomBarColor&&t.setBottomBarColor(C[2])}catch(e){}}syncTgChrome()}catch(e){document.documentElement.classList.add("dark")}})();`;

/** Lock viewport zoom only inside a real Telegram Mini App session (initData). */
export const STARPay_VIEWPORT_BOOT = `(function(){function tg(){try{return window.Telegram&&window.Telegram.WebApp}catch(e){return null}}function active(t){return t&&String(t.initData||"").trim().length>0}function lock(){try{var t=tg();if(!active(t))return;var m=document.querySelector('meta[name="viewport"]');if(m)m.setAttribute("content","width=device-width,initial-scale=1,minimum-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover")}catch(e){}}lock();setTimeout(lock,0);setTimeout(lock,250);setTimeout(lock,1000);})();`;

export const STARPay_TG_SHELL = `(function(){var compactDone=false;function atLeast(t,v){try{return t.isVersionAtLeast&&t.isVersionAtLeast(v)}catch(e){return false}}function active(t){return t&&String(t.initData||"").trim().length>0}function m(){try{var t=window.Telegram&&window.Telegram.WebApp;if(!active(t))return;document.documentElement.classList.add("tg-webapp");t.ready&&t.ready();if(!compactDone){if(atLeast(t,"7.7")&&t.disableVerticalSwipes)t.disableVerticalSwipes();if(atLeast(t,"8.0")&&t.isFullscreen&&t.exitFullscreen)t.exitFullscreen();compactDone=true}}catch(e){}}m();setTimeout(m,0);setTimeout(m,250);setTimeout(m,1000);})();`;

/** Desktop browser shell — sidebar offset before React hydrates (skipped in Telegram Mini App). */
export const STARPay_SIDEBAR_BOOT = `(function(){try{function active(){try{var t=window.Telegram&&window.Telegram.WebApp;return t&&String(t.initData||"").trim().length>0}catch(e){return false}}if(active())return;var d=document.documentElement;var kw='starpay-app-sidebar-width';var ko='starpay-app-sidebar-open';var raw=null;try{raw=localStorage.getItem(kw)}catch(e){}var w=240;if(raw){var n=Number(raw);if(Number.isFinite(n))w=Math.min(280,Math.max(56,Math.round(n)))}var openRaw=null;try{openRaw=localStorage.getItem(ko)}catch(e){}var preferOpen=openRaw==null||openRaw==='1'||openRaw==='true';var desktop=false;try{desktop=window.matchMedia('(min-width: 1024px)').matches}catch(e){}var offsetPx='0px';if(desktop){offsetPx=(preferOpen?w:56)+'px'}d.style.setProperty('--sidebar-boot-offset',offsetPx)}catch(e){}})();`;
