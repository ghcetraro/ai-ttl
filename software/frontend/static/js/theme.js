(() => {
  function appSlug() {
    return document.documentElement.dataset.appSlug || "app";
  }

  function storageKey(suffix) {
    return appSlug() + "-" + suffix;
  }

  function getStoredTheme() {
    try {
      return localStorage.getItem(storageKey("theme")) === "light" ? "light" : "dark";
    } catch (_err) {
      return "dark";
    }
  }

  function applyThemeColor(theme) {
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) {
      meta.content = theme === "light" ? "#f4f6f8" : "#0f1419";
    }
  }

  function updateThemeUi(theme) {
    const isLight = theme === "light";
    document.querySelectorAll("[data-theme-option]").forEach((button) => {
      const option = button.getAttribute("data-theme-option");
      const active = option === theme;
      button.classList.toggle("active", active);
      button.setAttribute("aria-pressed", String(active));
    });
    const desc = document.getElementById("theme-setting-desc");
    if (desc) {
      desc.textContent = isLight ? "Modo claro activo" : "Modo oscuro activo";
    }
  }

  function setTheme(theme, persist = true) {
    const value = theme === "light" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", value);
    applyThemeColor(value);
    updateThemeUi(value);
    if (persist) {
      try {
        localStorage.setItem(storageKey("theme"), value);
      } catch (_err) {
        /* ignore */
      }
      fetch("/tema", {
        method: "POST",
        headers: { "Content-Type": "application/x-www-form-urlencoded" },
        body: new URLSearchParams({ theme: value }),
        credentials: "same-origin",
      }).catch(() => {});
    }
  }

  function initTheme() {
    setTheme(getStoredTheme(), false);
    document.querySelectorAll("[data-theme-option]").forEach((button) => {
      button.addEventListener("click", () => {
        setTheme(button.getAttribute("data-theme-option") || "dark");
      });
    });
    fetch("/tema", { credentials: "same-origin" })
      .then((response) => (response.ok ? response.json() : null))
      .then((data) => {
        if (!data) return;
        if (data.theme === "light" || data.theme === "dark") {
          setTheme(data.theme, false);
          try { localStorage.setItem(storageKey("theme"), data.theme); } catch (_err) {}
          return;
        }
        fetch("/tema", {
          method: "POST",
          headers: { "Content-Type": "application/x-www-form-urlencoded" },
          body: new URLSearchParams({ theme: getStoredTheme() }),
          credentials: "same-origin",
        }).catch(() => {});
      })
      .catch(() => {});
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initTheme);
  } else {
    initTheme();
  }
})();
