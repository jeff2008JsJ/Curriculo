(() => {
  const defaultKey = "proximo-passo-theme";
  const defaultAccent = "#2e75b6";
  const system = matchMedia("(prefers-color-scheme: dark)");
  const root = document.documentElement;
  let key = root.dataset.themeScope === "member" ? null :
    root.dataset.themeScope === "catalog" ? defaultKey + ".catalog" : defaultKey;
  const themeColor = document.querySelector('meta[name="theme-color"]');
  const systemBase = () => system.matches ? "dark" : "light";

  function readPreference() {
    if (!key) return null;
    try {
      const saved = JSON.parse(localStorage.getItem(key));
      if (!["light", "dark", "custom"].includes(saved?.mode)) return null;
      return {
        mode: saved.mode,
        base: ["light", "dark"].includes(saved.base) ? saved.base : systemBase(),
        accent: /^#[\da-f]{6}$/i.test(saved.accent) ? saved.accent.toLowerCase() : defaultAccent,
      };
    } catch {
      return null;
    }
  }

  function luminance(rgb) {
    return rgb.map(value => {
      const channel = value / 255;
      return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
    }).reduce((sum, value, index) => sum + value * [0.2126, 0.7152, 0.0722][index], 0);
  }

  function contrast(a, b) {
    return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
  }

  function customColors(accent, dark) {
    const rgb = accent.slice(1).match(/../g).map(channel => parseInt(channel, 16));
    const target = dark ? 255 : 0;
    // Use the hardest background for accent text: --soft-blue in each palette.
    const background = luminance(dark ? [38, 55, 79] : [233, 239, 247]);
    for (let step = 0; step <= 100; step++) {
      const mixed = rgb.map(channel => Math.round(channel + (target - channel) * step / 100));
      const lightness = luminance(mixed);
      if (contrast(lightness, background) < 4.5 || (dark ? lightness <= background : lightness >= background)) continue;
      return {
        color: "#" + mixed.map(channel => channel.toString(16).padStart(2, "0")).join(""),
        ink: contrast(lightness, 0) >= contrast(lightness, 1) ? "#000" : "#fff",
      };
    }
  }

  let preference = readPreference();

  function applyTheme() {
    const mode = preference?.mode ?? systemBase();
    const base = mode === "custom" ? preference.base : mode;
    root.dataset.theme = mode;
    root.dataset.themeBase = base;
    if (themeColor) themeColor.content = base === "dark" ? "#131c29" : "#f7f9fc";
    if (mode === "custom") {
      const { color, ink } = customColors(preference.accent, base === "dark");
      root.style.setProperty("--custom-accent", color);
      root.style.setProperty("--custom-accent-fg", ink);
    } else {
      root.style.removeProperty("--custom-accent");
      root.style.removeProperty("--custom-accent-fg");
    }
  }

  applyTheme();
  system.addEventListener("change", () => { if (!preference) applyTheme(); });
  let renderScope = () => {};
  window.addEventListener("proximo-passo:theme-scope", event => {
    key = event.detail ?? (root.dataset.themeScope === "catalog" ? defaultKey + ".catalog" : null);
    preference = readPreference();
    applyTheme();
    renderScope();
  });

  document.addEventListener("DOMContentLoaded", () => {
    const picker = document.querySelector(".theme-picker");
    if (!picker) return;
    const mode = picker.querySelector("[data-theme-mode]");
    const base = picker.querySelector("[data-theme-base]");
    const accent = picker.querySelector("[data-theme-accent]");
    const custom = picker.querySelector(".theme-custom");
    const summary = picker.querySelector("summary");

    function renderPicker() {
      mode.value = preference?.mode ?? "";
      base.value = preference?.base ?? systemBase();
      accent.value = preference?.accent ?? defaultAccent;
      custom.hidden = mode.value !== "custom";
    }

    function saveTheme(next) {
      preference = next;
      applyTheme();
      renderPicker();
      try {
        if (key) localStorage.setItem(key, JSON.stringify(preference));
      } catch {
        // The theme still works for this page when storage is unavailable.
      }
    }

    mode.addEventListener("change", () => saveTheme({
      mode: mode.value,
      base: preference?.base ?? systemBase(),
      accent: accent.value,
    }));
    base.addEventListener("change", () => saveTheme({ ...preference, base: base.value }));
    accent.addEventListener("input", () => saveTheme({ ...preference, accent: accent.value }));
    picker.addEventListener("keydown", event => {
      if (event.key !== "Escape" || !picker.open) return;
      event.preventDefault();
      picker.open = false;
      summary.focus();
    });
    document.addEventListener("click", event => {
      if (!picker.contains(event.target)) picker.open = false;
    });
    window.addEventListener("storage", event => {
      if (event.key !== key && event.key !== null) return;
      preference = readPreference();
      applyTheme();
      renderPicker();
    });
    renderScope = () => {
      picker.open = false;
      renderPicker();
    };
    renderPicker();
    picker.hidden = false;
  });
})();
