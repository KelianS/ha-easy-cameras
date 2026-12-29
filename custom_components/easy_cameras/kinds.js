// Asks what Frigate should look for: on one camera, or on those it does not have yet.
// Opened by any of Home Assistant's cards:
//
//   tap_action: { action: fire-dom-event, easy_cameras: { looks_for: switch.a } }
//
// Without a switch, it is about the cameras Frigate does not have yet.

const DOMAIN = "easy_cameras";

const STYLE = `
  dialog {
    box-sizing: border-box; width: min(420px, 100vw - 32px);
    max-height: calc(100dvh - 32px); padding: 24px 24px 0; overflow: auto;
    border: 0; border-radius: 24px; font: inherit;
    color: var(--primary-text-color);
    background: var(--ha-card-background, var(--card-background-color, #fff));
  }
  ::backdrop { background: rgb(0 0 0 / .5) }
  form { background: inherit }
  h2 { margin: 0; font-size: 1.4em; font-weight: 400 }
  p { margin: 12px 0; line-height: 1.5; color: var(--secondary-text-color) }
  [role=alert], [role=status] { flex: 1 0 100%; margin: 0; white-space: pre-line }
  [role=alert] { color: var(--error-color) }
  label, summary {
    display: flex; align-items: center; gap: 16px; min-height: 44px;
    cursor: pointer;
  }
  summary { color: var(--primary-color); font-weight: 500 }
  input { width: 20px; height: 20px; margin: 0; accent-color: var(--primary-color) }
  div { /* Within reach, however long the list. */
    position: sticky; bottom: 0; background: inherit; padding: 16px 0 24px;
    display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 0 8px;
  }
  button {
    font: inherit; font-weight: 500; min-height: 44px; padding: 0 20px;
    border: 0; border-radius: 22px; cursor: pointer;
    color: var(--primary-color); background: none;
  }
  [type=submit] {
    color: var(--text-primary-color, #fff); background: var(--primary-color);
  }
  :disabled { opacity: .5 }
  :focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px }
`;

const make = (tag, properties = {}, ...inside) => {
  const element = Object.assign(document.createElement(tag), properties);
  element.append(...inside);
  return element;
};

// As card.js does, and why it does not leave it to Home Assistant's pages.
async function theWords(hass, which) {
  const { resources } = await hass.callWS({
    type: "frontend/get_translations",
    language: hass.locale.language,
    category: which,
    integration: [DOMAIN],
  });
  return (key, values = {}) =>
    (resources[key] ?? "").replace(/{(\w+)}/g, (_, name) => values[name]);
}

async function ask(hass, entity) {
  const [words, names, errors, known] = await Promise.all([
    theWords(hass, "common"),
    theWords(hass, "selector"),
    theWords(hass, "exceptions"),
    hass
      .callWS({ type: `${DOMAIN}/kinds`, entity })
      .catch((error) => ({ error })),
  ]);
  const word = (key) => words(`component.${DOMAIN}.common.${key}`);
  const why = ({ translation_key, translation_placeholders, message }) =>
    errors(
      `component.${DOMAIN}.exceptions.${translation_key}.message`,
      translation_placeholders,
    ) || message;
  const choice = (value) =>
    make(
      "label",
      {},
      make("input", {
        type: "checkbox",
        value,
        checked: known.chosen.includes(value),
      }),
      names(`component.${DOMAIN}.selector.kind.options.${value}`) ||
        value.replaceAll("_", " "),
    );

  const alert = make("p", { role: "alert" });
  const cancel = make("button", {
    type: "button",
    textContent: word("cancel"),
    onclick: () => dialog.close(),
  });
  const save = make("button", { type: "submit", textContent: word("save") });
  const status = make("p", { role: "status" });
  let isSaving = false;
  // Frigate has it by then: nobody leaves before it answers.
  const saving = (is) => {
    isSaving = is;
    status.textContent = is ? word("saving") : "";
    dialog.closedBy = is ? "none" : "closerequest";
    // Home Assistant replaces `form.elements` with one that cannot be read here.
    for (const one of form.querySelectorAll("input, button")) one.disabled = is;
  };
  const title = make("h2", { textContent: word("looks_for") });
  const form = make("form", {}, title);
  if (known.error) alert.textContent = why(known.error);
  else
    form.append(
      make("p", { textContent: word("looks_for_help") }),
      ...known.everyday.map(choice),
      make(
        "details",
        { open: known.others.some((kind) => known.chosen.includes(kind)) },
        make("summary", { textContent: word("looks_for_others") }),
        ...known.others.map(choice),
      ),
    );
  form.append(make("div", {}, status, alert, cancel, ...(known.error ? [] : [save])));

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const ticked = [...form.querySelectorAll("input:checked")];
    const kinds = ticked.map(({ value }) => value);
    alert.textContent = "";
    saving(true);
    try {
      const { told } = await hass.callWS({
        type: `${DOMAIN}/look_for`,
        entity,
        kinds,
      });
      saving(false);
      if (!told.length) return dialog.close();
      // Done, but not for every camera.
      alert.textContent = told.map(why).join("\n");
      cancel.textContent = hass.localize("ui.common.close");
      form.replaceChildren(title, alert, make("div", {}, cancel));
    } catch (error) {
      alert.textContent = why(error);
      saving(false);
    }
  });

  const dialog = make("dialog", { ariaLabel: word("looks_for") }, form);
  const host = make("div");
  host.attachShadow({ mode: "open" });
  host.shadowRoot.append(make("style", { textContent: STYLE }), dialog);
  dialog.addEventListener("cancel", (event) => {
    if (isSaving) event.preventDefault();
  });
  dialog.addEventListener("close", () => host.remove());
  document.body.append(host);
  dialog.showModal();
}

window.addEventListener("ll-custom", (event) => {
  const { [DOMAIN]: about } = event.detail;
  if (!about) return;
  // The card that was pressed knows Home Assistant.
  const { hass } = event.composedPath().find((element) => element.hass);
  ask(hass, about.looks_for);
});
