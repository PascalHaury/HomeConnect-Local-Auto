// Developer-only contract check. No code from this file runs in Home Assistant.
// Read the official Apache-2.0 frontend sources; do not copy them into the integration.
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import vm from "node:vm";

const base = "https://raw.githubusercontent.com/home-assistant";
const versions = ["2026.4.0", "2026.8.1", "2026.10.4"];
const url = "https://api.home-connect.com/security/oauth/device_verify?code=SYNTHETIC";
const step = {
  type: "external", handler: "homeconnect_local_auto", step_id: "device_auth", url,
  description_placeholders: { verification_uri_complete: url },
};
const html = (strings, ...values) => strings.reduce((result, part, index) => result + part + (values[index] ?? ""), "");
const translations = JSON.parse(await readFile(new URL("../custom_components/homeconnect_local_auto/translations/en.json", import.meta.url), "utf8"));
const keys = [];
const externalDescriptionKey = "ui.panel.config.integrations.config_flow.external_step.description";
const openWebsiteKey = "ui.panel.config.integrations.config_flow.external_step.open_site";
// Built-in frontend strings live under ui.*, not the integration's component.* tree.
const builtInTranslations = {
  [externalDescriptionKey]: "This step requires you to visit an external website to be completed.",
  [openWebsiteKey]: "Open website",
};
const hass = { localize(key, placeholders = {}) {
  keys.push(key);
  const componentPrefix = "component.homeconnect_local_auto.";
  let value = key.startsWith(componentPrefix)
    ? key.slice(componentPrefix.length).split(".").reduce((object, field) => object?.[field], translations)
    : builtInTranslations[key];
  if (typeof value !== "string") return "";
  for (const [field, replacement] of Object.entries(placeholders)) value = value.replaceAll(`{${field}}`, replacement);
  return value;
} };
async function source(path) {
  const response = await fetch(`${base}/${path}`, { signal: AbortSignal.timeout(30000) });
  assert.equal(response.status, 200, path);
  return response.text();
}
function method(text, name, next) {
  const declaration = new RegExp(`^\\s*(?:private )?${name}\\(`, "m").exec(text);
  assert(declaration, `Native frontend method ${name} exists`);
  const start = declaration.index + declaration[0].indexOf(name);
  const end = text.indexOf(next, start);
  assert(start >= 0 && end > start, `Native frontend method ${name} exists`);
  return text.slice(start, end).trim().replace(/,\s*$/, "")
    .replaceAll("this._params!", "this._params").replaceAll("this._step!", "this._step")
    .replaceAll(" as ConfigEntry", "");
}
for (const version of versions) {
  keys.length = 0;
  const manifest = JSON.parse(await source(`core/${version}/homeassistant/components/frontend/manifest.json`));
  const tag = manifest.requirements.find((requirement) => requirement.startsWith("home-assistant-frontend==")).split("==")[1];
  const prefix = `frontend/${tag}/src/dialogs/config-flow/`;
  const [renderers, dialog, external] = await Promise.all([
    source(prefix + "show-dialog-config-flow.ts"), source(prefix + "dialog-data-entry-flow.ts"),
    source(prefix + "step-flow-external.ts"),
  ]);
  const sandbox = { html, nothing: "", sanitizeHttpUrl: value => value, hass, step };
  const progressMethod = method(renderers, "renderShowFormProgressDescription", "    renderMenuHeader");
  const renderProgress = vm.runInNewContext(`({${progressMethod}})`, sandbox);
  const progress = { ...step, type: "progress", progress_action: "authorize_device" };
  const content = renderProgress.renderShowFormProgressDescription(hass, progress);
  assert(content.includes(`[**Sign in to Home Connect**](${url})`));
  assert.equal(keys.at(-1), "component.homeconnect_local_auto.config.progress.authorize_device");
  assert(!content.includes("{verification_uri_complete}"));
  const externalDescription = method(renderers, "renderExternalStepDescription", "    renderCreateEntryDescription");
  const flowConfig = vm.runInNewContext(`({${externalDescription}})`, sandbox);
  const description = flowConfig.renderExternalStepDescription(hass, step);
  assert(description.includes(builtInTranslations[externalDescriptionKey]), "The native generic external description resolves");
  assert(keys.includes(externalDescriptionKey));
  // Older releases request config.<step_id>.description, which is not a valid
  // integration translation schema path. Their native generic text is enough.
  if (externalDescription.includes(".config.step.${step.step_id}.description")) {
    assert(description.includes(translations.config.step.device_auth.description));
  } else {
    assert(!description.includes(translations.config.step.device_auth.description));
  }
  if (dialog.includes("_renderFooter(")) {
    const footerMethod = method(dialog, "_renderFooter", "  protected firstUpdated");
    const nativeFooter = vm.runInNewContext(`({${footerMethod}})`, sandbox);
    nativeFooter._step = step;
    nativeFooter._params = {};
    nativeFooter.hass = hass;
    const footer = nativeFooter._renderFooter();
    assert(footer.includes(`href=${url}`), "Native external footer carries the complete URL");
    assert(footer.includes('slot="primaryAction"'), "Popup-blocked fallback is the primary action");
    assert(footer.includes(builtInTranslations[openWebsiteKey]));
  } else {
    // Older supported releases render their prominent button inside the external step.
    const render = external.slice(external.indexOf("protected render()"), external.indexOf("  protected firstUpdated"))
      .replace("protected render(): TemplateResult", "render()");
    const native = vm.runInNewContext(`({${render}})`, sandbox);
    native.step = step;
    native.flowConfig = flowConfig;
    native.hass = hass;
    const content = native.render();
    assert(content.includes(`href=${url}`));
    assert(content.includes('class="open-button"'));
    assert(content.includes(builtInTranslations[openWebsiteKey]));
  }

  const opened = [];
  const nativeOpen = external.slice(external.indexOf("protected firstUpdated"), external.indexOf("  static get styles"))
    .replace(/protected firstUpdated\([^)]*\)/, "firstUpdated(changedProps)");
  assert(nativeOpen.includes("window.open("));
  const browser = vm.runInNewContext(`class Base { firstUpdated() {} }; class Native extends Base { ${nativeOpen} }; new Native()`,
    { ...sandbox, window: { open: target => opened.push(target) } });
  browser.step = step;
  browser.firstUpdated(new Map());
  assert.deepEqual(opened, [url], "Native automatic browser navigation uses the complete URL");
  assert(dialog.includes("subscribeDataEntryFlowProgressed"));
  assert(dialog.includes("flowConfig.fetchFlow(this.hass, this._step.flow_id)"));
  console.log(`HA ${version} / frontend ${tag}: native navigation, primary fallback, progress localization and event-fetch contract passed`);
}
