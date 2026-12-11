import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

const script = readFileSync(new URL("../public/theme.js", import.meta.url), "utf8");
const css = readFileSync(new URL("../public/theme.css", import.meta.url), "utf8");
const key = "proximo-passo-theme";

function eventTarget(properties = {}) {
  const handlers = new Map();
  return {
    ...properties,
    addEventListener: (type, handler) => handlers.set(type, handler),
    emit: (type, event) => handlers.get(type)?.(event),
  };
}

function boot(saved, dark = false, { scope, keys } = {}) {
  const mode = eventTarget();
  const base = eventTarget();
  const accent = eventTarget();
  const custom = {};
  const controls = { "[data-theme-mode]": mode, "[data-theme-base]": base, "[data-theme-accent]": accent, ".theme-custom": custom };
  const picker = eventTarget({ hidden: true, querySelector: selector => controls[selector] });
  const media = eventTarget({ matches: dark });
  const vars = new Map();
  const root = { dataset: { themeScope: scope }, style: { setProperty: (key, value) => vars.set(key, value), removeProperty: key => vars.delete(key) } };
  const document = eventTarget({ documentElement: root, querySelector: selector => selector === ".theme-picker" ? picker : null });
  const window = eventTarget();
  const localStorage = keys ? { getItem: name => keys.get(name), setItem: (name, value) => keys.set(name, value) } : {
    getItem(name) { assert.equal(name, key); return saved; },
    setItem(name, value) { assert.equal(name, key); saved = value; },
  };
  runInNewContext(script, { document, window, localStorage, matchMedia: () => media });
  return { mode, base, accent, custom, picker, media, vars, root, document, window, localStorage, saved: () => saved };
}

function contrast(a, b) {
  const luminance = hex => {
    let color = hex.slice(1);
    if (color.length === 3) color = color.replace(/./g, d => d + d);
    const [r, g, b] = color.match(/../g).map(part => parseInt(part, 16) / 255).map(
      channel => channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4,
    );
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const values = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (values[0] + 0.05) / (values[1] + 0.05);
}

test("initial theme is applied before DOMContentLoaded and follows the system until explicitly chosen", () => {
  const page = boot("not valid json", true);
  assert.equal(page.root.dataset.themeBase, "dark");
  assert.equal(page.picker.hidden, true);
  page.media.matches = false;
  page.media.emit("change");
  assert.equal(page.root.dataset.themeBase, "light");
  page.document.emit("DOMContentLoaded");
  assert.equal(page.picker.hidden, false);
  assert.equal(page.mode.value, "");
  page.mode.value = "dark";
  page.mode.emit("change");
  assert.equal(page.root.dataset.themeBase, "dark");
  page.media.emit("change");
  assert.equal(page.root.dataset.themeBase, "dark");
  assert.equal(boot(page.saved()).root.dataset.themeBase, "dark");
});

test("custom mode persists the original color and base, and updates other tabs", () => {
  const page = boot(null, true);
  page.document.emit("DOMContentLoaded");
  page.mode.value = "custom";
  page.mode.emit("change");
  assert.equal(page.base.value, "dark");
  assert.equal(page.custom.hidden, false);
  page.base.value = "light";
  page.base.emit("change");
  page.accent.value = "#ffff00";
  page.accent.emit("input");
  assert.deepEqual(JSON.parse(page.saved()), { mode: "custom", base: "light", accent: "#ffff00" });
  const reloaded = boot(page.saved(), true);
  assert.equal(reloaded.root.dataset.theme, "custom");
  assert.equal(reloaded.root.dataset.themeBase, "light");
  assert.notEqual(reloaded.vars.get("--custom-accent"), "#ffff00");
  reloaded.document.emit("DOMContentLoaded");
  assert.equal(reloaded.accent.value, "#ffff00");
  reloaded.mode.value = "dark";
  reloaded.mode.emit("change");
  assert.equal(reloaded.custom.hidden, true);
  assert.equal(reloaded.vars.has("--custom-accent"), false);
  reloaded.mode.value = "custom";
  reloaded.mode.emit("change");
  assert.deepEqual(JSON.parse(reloaded.saved()), JSON.parse(page.saved()));
  reloaded.localStorage.setItem(key, JSON.stringify({ mode: "light" }));
  reloaded.window.emit("storage", { key });
  assert.equal(reloaded.mode.value, "light");
  assert.equal(reloaded.root.dataset.themeBase, "light");
});

test("custom accent and button text meet WCAG AA on both base palettes", () => {
  const palettes = [...css.matchAll(/:root[^{}]*\{([^{}]+)\}/g)].slice(0, 2);
  for (const [index, base] of ["light", "dark"].entries()) {
    const backgrounds = [...palettes[index][1].matchAll(/--(?:bg|surface|surface-alt|soft-blue): (#[\da-f]+)/g)].map(m => m[1]);
    assert.equal(backgrounds.length, 4);
    for (const accent of ["#000000", "#ffffff", "#ff0000", "#ffff00", "#00ff00", "#0000ff", "#888888", "#2e75b6"]) {
      const { vars } = boot(JSON.stringify({ mode: "custom", base, accent }));
      const corrected = vars.get("--custom-accent");
      for (const background of backgrounds) {
        assert.ok(contrast(corrected, background) >= 4.5, `${base}: ${accent} on ${background}`);
      }
      assert.ok(contrast(corrected, vars.get("--custom-accent-fg")) >= 4.5);
    }
  }
});

test("the destructive action uses a WCAG AA color pair on both base palettes", () => {
  const palettes = [...css.matchAll(/:root[^{}]*\{([^{}]+)\}/g)].slice(0, 2);
  for (const [, palette] of palettes) {
    const background = palette.match(/--red: (#[\da-f]+)/)[1];
    const text = palette.match(/--red-fg: (#[\da-f]+)/)[1];
    assert.ok(contrast(text, background) >= 4.5);
  }
});

test("member and catalog themes stay separate from the owner and other accounts", () => {
  const alice = "proximo-passo.member.alice.identity.v1.theme";
  const bruno = "proximo-passo.member.bruno.identity.v1.theme";
  const keys = new Map([[key, '{"mode":"dark"}'], [alice, '{"mode":"custom","base":"dark","accent":"#aa22ff"}']]);
  const panel = boot(null, false, { scope: "member", keys });
  assert.equal(panel.root.dataset.theme, "light");
  panel.window.emit("proximo-passo:theme-scope", { detail: alice });
  panel.document.emit("DOMContentLoaded");
  assert.equal(panel.mode.value, "custom");
  panel.window.emit("proximo-passo:theme-scope", { detail: bruno });
  assert.equal(panel.root.dataset.theme, "light");
  assert.equal(panel.mode.value, "");
  panel.mode.value = "dark";
  panel.mode.emit("change");
  assert.equal(JSON.parse(keys.get(bruno)).mode, "dark");
  assert.equal(JSON.parse(keys.get(alice)).mode, "custom");
  assert.equal(keys.get(key), '{"mode":"dark"}');
  const catalog = boot(null, false, { scope: "catalog", keys });
  catalog.document.emit("DOMContentLoaded");
  catalog.window.emit("proximo-passo:theme-scope", { detail: alice });
  assert.equal(catalog.mode.value, "custom");
  catalog.window.emit("proximo-passo:theme-scope", { detail: null });
  assert.equal(catalog.mode.value, "");
});
