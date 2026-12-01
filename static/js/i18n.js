(function () {
  var dictionaries = { en: {}, kn: {} };
  var currentLang = "en";
  var CACHE_KEY = "smartgov_kn_cache_v2";
  var autoCache = {};

  try {
    autoCache = JSON.parse(localStorage.getItem(CACHE_KEY) || "{}") || {};
  } catch (e) {
    autoCache = {};
  }

  function saveCache() {
    try {
      localStorage.setItem(CACHE_KEY, JSON.stringify(autoCache));
    } catch (e) {}
  }

  function normalizeLang(lang) {
    if (!lang || typeof lang !== "string") return "en";
    return lang.trim().toLowerCase().indexOf("kn") === 0 ? "kn" : "en";
  }

  function readCookie(name) {
    var prefix = name + "=";
    var parts = document.cookie ? document.cookie.split(";") : [];
    for (var i = 0; i < parts.length; i++) {
      var item = parts[i].trim();
      if (item.indexOf(prefix) === 0) {
        return decodeURIComponent(item.substring(prefix.length));
      }
    }
    return "";
  }

  function writeCookie(name, value, days) {
    var expires = "";
    if (days) {
      var date = new Date();
      date.setTime(date.getTime() + days * 24 * 60 * 60 * 1000);
      expires = "; expires=" + date.toUTCString();
    }
    document.cookie = name + "=" + encodeURIComponent(value) + expires + "; path=/; SameSite=Lax";
  }

  function getSavedLang() {
    var saved = "";
    try { saved = localStorage.getItem("lang") || ""; } catch (e) {}
    if (!saved) saved = readCookie("lang");
    return normalizeLang(saved || document.documentElement.lang || "en");
  }

  function registerTranslations(bundle) {
    if (!bundle || typeof bundle !== "object") return;
    ["en", "kn"].forEach(function (lang) {
      if (bundle[lang] && typeof bundle[lang] === "object") {
        Object.keys(bundle[lang]).forEach(function (key) {
          dictionaries[lang][key] = bundle[lang][key];
        });
      }
    });
  }

  function t(key) {
    if (!key) return "";
    if (dictionaries[currentLang] && Object.prototype.hasOwnProperty.call(dictionaries[currentLang], key)) {
      return dictionaries[currentLang][key];
    }
    if (dictionaries.en && Object.prototype.hasOwnProperty.call(dictionaries.en, key)) {
      return dictionaries.en[key];
    }
    return key;
  }

  function getLanguage() {
    return currentLang;
  }

  function hasEnglishLetters(str) {
    return /[A-Za-z]{2,}/.test(str);
  }

  function shouldSkipNode(el) {
    if (!el) return true;
    var tag = el.tagName;
    if (tag === "SCRIPT" || tag === "STYLE" || tag === "NOSCRIPT" || tag === "CODE" || tag === "PRE") {
      return true;
    }
    if (el.closest("[data-no-translate], #lang-switch")) return true;
    return false;
  }

  function collectTextNodes() {
    var nodes = [];
    var walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, {
      acceptNode: function (node) {
        var parent = node.parentElement;
        if (shouldSkipNode(parent)) return NodeFilter.FILTER_REJECT;
        var raw = node.nodeValue;
        if (!raw || !raw.trim()) return NodeFilter.FILTER_REJECT;
        return NodeFilter.FILTER_ACCEPT;
      }
    });
    var n;
    while ((n = walker.nextNode())) {
      if (n._origText === undefined) {
        n._origText = n.nodeValue;
      }
      nodes.push(n);
    }
    return nodes;
  }

  function collectPlaceholders() {
    var inputs = [];
    document.querySelectorAll("input[placeholder], textarea[placeholder]").forEach(function (el) {
      if (shouldSkipNode(el)) return;
      if (el.dataset.origPlaceholder === undefined) {
        el.dataset.origPlaceholder = el.getAttribute("placeholder") || "";
      }
      inputs.push(el);
    });
    return inputs;
  }

  function translatePageToKannada() {
    var textNodes = collectTextNodes();
    var inputs = collectPlaceholders();
    var missingSet = {};

    textNodes.forEach(function (node) {
      var trimmed = node._origText.trim();
      if (!hasEnglishLetters(trimmed)) return;
      if (autoCache[trimmed]) {
        node.nodeValue = node._origText.replace(trimmed, autoCache[trimmed]);
      } else {
        missingSet[trimmed] = true;
      }
    });

    inputs.forEach(function (el) {
      var orig = el.dataset.origPlaceholder.trim();
      if (!hasEnglishLetters(orig)) return;
      if (autoCache[orig]) {
        el.setAttribute("placeholder", autoCache[orig]);
      } else {
        missingSet[orig] = true;
      }
    });

    var missing = Object.keys(missingSet);
    if (missing.length === 0) return;

    var csrfMeta = document.querySelector('meta[name="csrf-token"]');
    var headers = { "Content-Type": "application/json" };
    if (csrfMeta) headers["X-CSRFToken"] = csrfMeta.getAttribute("content");

    fetch("/api/translate", {
      method: "POST",
      headers: headers,
      body: JSON.stringify({ target: "kn", texts: missing })
    })
      .then(function (res) { return res.ok ? res.json() : null; })
      .then(function (data) {
        if (!data || !Array.isArray(data.translations)) return;
        for (var i = 0; i < missing.length; i++) {
          if (data.translations[i]) {
            autoCache[missing[i]] = data.translations[i];
          }
        }
        saveCache();
        if (currentLang !== "kn") return;

        textNodes.forEach(function (node) {
          var trimmed = node._origText.trim();
          if (autoCache[trimmed]) {
            node.nodeValue = node._origText.replace(trimmed, autoCache[trimmed]);
          }
        });
        inputs.forEach(function (el) {
          var orig = el.dataset.origPlaceholder.trim();
          if (autoCache[orig]) {
            el.setAttribute("placeholder", autoCache[orig]);
          }
        });
      })
      .catch(function () {});
  }

  function restoreEnglish() {
    collectTextNodes().forEach(function (node) {
      if (node._origText !== undefined) {
        node.nodeValue = node._origText;
      }
    });
    collectPlaceholders().forEach(function (el) {
      if (el.dataset.origPlaceholder !== undefined) {
        el.setAttribute("placeholder", el.dataset.origPlaceholder);
      }
    });
  }

  function applyLanguage(lang) {
    currentLang = normalizeLang(lang);
    document.documentElement.lang = currentLang;

    try { localStorage.setItem("lang", currentLang); } catch (e) {}
    writeCookie("lang", currentLang, 365);

    if (currentLang === "en") {
      restoreEnglish();
    }

    document.querySelectorAll("[data-i18n]").forEach(function (el) {
      var key = el.getAttribute("data-i18n");
      if (key && dictionaries[currentLang] && dictionaries[currentLang][key]) {
        el.textContent = dictionaries[currentLang][key];
      }
    });

    document.querySelectorAll("[data-i18n-placeholder]").forEach(function (el) {
      var key = el.getAttribute("data-i18n-placeholder");
      if (key && dictionaries[currentLang] && dictionaries[currentLang][key]) {
        el.setAttribute("placeholder", dictionaries[currentLang][key]);
      }
    });

    if (currentLang === "kn") {
      translatePageToKannada();
    }
  }

  currentLang = getSavedLang();

  window.registerTranslations = registerTranslations;
  window.t = t;
  window.applyLanguage = applyLanguage;
  window.getLanguage = getLanguage;

  document.addEventListener("DOMContentLoaded", function () {
    applyLanguage(getSavedLang());
  });
})();