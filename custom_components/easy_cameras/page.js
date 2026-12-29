// Offers the Cameras page in Home Assistant's "Add dashboard". page.py says what is on it.

// In the language of who reads, or in English, as Home Assistant does.
const texts = new URL(import.meta.url).searchParams;
const text = (what) =>
  texts.get(`${what}.${document.documentElement.lang}`) ??
  texts.get(`${what}.en`);

// The entity that changes when the page does.
let changes;

class CamerasPage extends HTMLElement {
  static noEditor = true;

  static getCreateSuggestions() {
    return { title: text("title"), icon: "mdi:cctv" };
  }

  static async generate(_config, hass) {
    const answer = await hass
      .callWS({ type: "easy_cameras/page", language: hass.locale.language })
      .catch(({ message }) => Promise.reject(new Error(message)));
    changes = answer.changes ?? changes;
    return answer.page;
  }

  // While Easy Cameras takes a new camera in, the page stays as it is.
  static shouldRegenerate(_config, before, now) {
    const change = now.states[changes];
    return (
      // A new browser learns the language of its user once the page is there.
      before.locale.language !== now.locale.language ||
      (before.states[changes] !== change && change?.state !== "unavailable")
    );
  }
}

customElements.define("ll-strategy-dashboard-easy-cameras", CamerasPage);

window.customStrategies ??= [];
window.customStrategies.push({
  type: "easy-cameras",
  strategyType: "dashboard",
  name: "Easy Cameras",
  get description() {
    return text("description");
  },
  documentationURL: "https://github.com/KelianS/ha-easy-cameras",
});
