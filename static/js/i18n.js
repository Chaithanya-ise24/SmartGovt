(function () {
  var dictionaries = { en: {}, kn: {} };
  var currentLang = "en";

  function normalizeLang(lang) {
    if (!lang || typeof lang !== "string") return "en";
    var clean = lang.trim().toLowerCase();
    return clean.indexOf("kn") === 0 ? "kn" : "en";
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
    try {
      saved = localStorage.getItem("lang") || "";
    } catch (e) {}
    if (!saved) {
      saved = readCookie("lang");
    }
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

  function applyLanguage(lang) {
    currentLang = normalizeLang(lang);
    document.documentElement.lang = currentLang;

    try {
      localStorage.setItem("lang", currentLang);
    } catch (e) {}
    writeCookie("lang", currentLang, 365);

    document.querySelectorAll("[data-i18n]").forEach(function (el) {
      var key = el.getAttribute("data-i18n");
      if (key) {
        el.textContent = t(key);
      }
    });

    document.querySelectorAll("[data-i18n-placeholder]").forEach(function (el) {
      var key = el.getAttribute("data-i18n-placeholder");
      if (key) {
        el.setAttribute("placeholder", t(key));
      }
    });

    document.querySelectorAll("[data-i18n-title]").forEach(function (el) {
      var key = el.getAttribute("data-i18n-title");
      if (key) {
        el.setAttribute("title", t(key));
      }
    });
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