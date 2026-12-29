// Offers the Cameras page in Home Assistant's "Add dashboard". page.py says what is on it.

// In Home Assistant's language, like the page.
const texts = new URL(import.meta.url).searchParams;

// The entity that changes when the page does.
let changes;

class CamerasPage extends HTMLElement {
  static noEditor = true;

  static getCreateSuggestions() {
    return { title: texts.get("title"), icon: "mdi:cctv" };
  }

  static async generate(_config, hass) {
    const answer = await hass
      .callWS({ type: "easy_cameras/page" })
      .catch(({ message }) => Promise.reject(new Error(message)));
    changes = answer.changes ?? changes;
    return answer.page;
  }

  // While Easy Cameras takes a new camera in, the page stays as it is.
  static shouldRegenerate(_config, { states: before }, { states: now }) {
    return (
      before[changes] !== now[changes] && now[changes]?.state !== "unavailable"
    );
  }
}

customElements.define("ll-strategy-dashboard-easy-cameras", CamerasPage);

window.customStrategies ??= [];
window.customStrategies.push({
  type: "easy-cameras",
  strategyType: "dashboard",
  name: "Easy Cameras",
  description: texts.get("description"),
  documentationURL: "https://github.com/KelianS/ha-easy-cameras",
});
