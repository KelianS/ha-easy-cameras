// One camera: its live picture, what turns it, and what Frigate kept of it.
// Home Assistant plays the live picture, and draws the icons.
//
//   type: custom:easy-cameras-camera
//   entity: camera.front_door
//   turn: { left: button.a, up: button.b, down: button.c, right: button.d }
//
// `turn` is for a camera that other buttons turn, one step a press.

const DOMAIN = "easy_cameras";
const TAG = "easy-cameras-camera";
const NOTHING = { action: "none" };

const LISTED = 20;
const STEP = 500; // How long a camera turns, in milliseconds.
const TURNS = {
  up: { tilt: "UP" },
  left: { pan: "LEFT" },
  right: { pan: "RIGHT" },
  down: { tilt: "DOWN" },
};
const MOST_ZOOM = 8;
const PRESS_ZOOM = 2.5;
const TWICE = 350; // Two presses, in milliseconds.
const STILL = 8; // A finger that moved less than that pressed, in pixels.

// What Frigate names, that we name too (seen_...), with an icon. The rest keeps
// Frigate's word, under an eye.
const KINDS = {
  person: "account",
  dog: "dog-side",
  cat: "cat",
  bird: "bird",
  horse: "horse",
  cow: "cow",
  sheep: "sheep",
  car: "car",
  motorcycle: "motorbike",
  bicycle: "bicycle",
  bus: "bus",
  truck: "truck",
  package: "package-variant-closed",
};

const STYLE = `
  :host {
    display: block; container-type: inline-size;
    color: var(--primary-text-color);
    --margin: 0px;
    --top: calc(var(--header-height, 56px) + 8px);
  }
  :host([alone]) { --margin: 16px }
  [hidden] { display: none !important }
  button, a {
    font: inherit; color: inherit; text-decoration: none; cursor: pointer;
    background: none; border: 0; padding: 0;
    -webkit-tap-highlight-color: transparent;
  }
  :focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px }
  p { margin: 0; padding: 0 4px; color: var(--quiet); line-height: 1.5 }
  .icon { width: 24px; height: 24px; pointer-events: none }

  .view {
    --mdc-icon-size: 24px;
    --surface: var(--ha-card-background, var(--card-background-color, #fff));
    --raised: color-mix(in srgb, var(--primary-text-color) 9%, var(--surface));
    --quiet: var(--secondary-text-color);
    --ha-card-border-radius: 16px;
    --ha-card-border-width: 0;
    --ha-card-box-shadow: none;
    display: grid; gap: 16px; box-sizing: border-box;
    max-width: 1024px; margin: auto; padding: var(--margin);
  }
  .side, .panel { display: grid; gap: 16px; align-content: start; min-width: 0 }

  .screen {
    position: sticky; top: var(--top); z-index: 2; align-self: start;
    display: grid; align-items: center; aspect-ratio: 16/9; overflow: hidden;
    border-radius: 16px; background: #101412; color: #eef2ef;
  }
  :host([preview]) .screen { position: relative; top: 0 }
  .screen:fullscreen { --video-max-height: none; aspect-ratio: auto; border-radius: 0 }
  .screen:fullscreen .stage {
    height: auto; aspect-ratio: 16/9; margin: auto;
    width: min(100vw, 100vh * 16 / 9);
  }
  .stage {
    width: 100%; height: 100%; overflow: hidden; touch-action: pan-y;
    user-select: none; -webkit-user-select: none; -webkit-touch-callout: none;
  }
  .stage.zoomed { touch-action: none; cursor: grab }
  .stage > * {
    display: block; width: 100%; height: 100%;
    transform: var(--zoom); transform-origin: 0 0;
  }
  .stage > :not(video, .say) { pointer-events: none; --ha-card-background: transparent }
  video { object-fit: contain }
  .over { position: absolute; right: 12px; bottom: 12px; display: flex; gap: 8px }
  .over.clip { bottom: auto; top: 12px }
  .over button {
    display: grid; place-items: center; width: 44px; height: 44px;
    border-radius: 50%; background: rgb(16 20 18 / .6);
  }
  .say {
    display: grid; place-content: center; justify-items: center; gap: 12px;
    box-sizing: border-box; padding: 24px; text-align: center; line-height: 1.4;
  }
  .say .pill { order: 1; background: rgb(255 255 255 / .16) }

  .tabs {
    position: sticky; z-index: 1;
    top: calc(var(--top) + (100cqi - 2 * var(--margin)) * 9 / 16 + 8px);
    display: flex; padding: 4px; border-radius: 28px; background: var(--surface);
  }
  :host([preview]) .tabs { position: static }
  .tabs button {
    flex: 1; height: 44px; border-radius: 22px;
    font-weight: 500; color: var(--quiet);
  }
  .tabs [aria-selected=true] {
    background: var(--raised); color: var(--primary-text-color);
  }

  .pad {
    position: relative; width: 160px; height: 160px; margin: 8px auto;
    border-radius: 50%; background: var(--surface); touch-action: none;
    user-select: none; -webkit-user-select: none; -webkit-touch-callout: none;
  }
  .pad::after {
    content: ""; position: absolute; inset: 58px;
    border-radius: 50%; background: var(--raised);
  }
  .pad button {
    position: absolute; width: 52px; height: 52px;
    display: grid; place-items: center; border-radius: 50%;
  }
  .pad .on { background: var(--primary-color); color: var(--text-primary-color) }
  .up { top: 2px; left: 54px }
  .down { bottom: 2px; left: 54px }
  .left { left: 2px; top: 54px }
  .right { right: 2px; top: 54px }

  .switch {
    display: flex; align-items: center; gap: 16px; text-align: start;
    min-height: 64px; padding: 0 16px; border-radius: 16px;
    background: var(--surface); font-weight: 500;
  }
  .switch .icon { flex: none; color: var(--quiet) }
  .switch:disabled { opacity: .5; cursor: default }
  .track {
    flex: none; box-sizing: border-box; width: 46px; height: 28px; padding: 4px;
    margin-inline-start: auto; border-radius: 14px;
    background: color-mix(in srgb, var(--primary-text-color) 26%, var(--surface));
  }
  .track::after {
    content: ""; display: block; width: 20px; height: 20px;
    border-radius: 50%; background: #fff; transition: transform .15s;
  }
  [aria-checked=true] .track { background: var(--primary-color) }
  [aria-checked=true] .track::after { transform: translateX(18px) }
  [aria-checked=true] .track:dir(rtl)::after { transform: translateX(-18px) }
  .row {
    display: flex; align-items: center; gap: 16px; text-align: start;
    min-height: 64px; padding: 12px 16px; box-sizing: border-box; border-radius: 16px;
    background: var(--surface);
  }
  .row b { font-weight: 500 }
  .row small { display: block; margin-top: 4px; font-size: 14px; color: var(--quiet) }
  .row span:first-child { flex: 1; min-width: 0 }
  .row span + span { font-weight: 500; color: var(--primary-color) }

  h3 { margin: 0 0 8px 4px; font-size: 13px; font-weight: 500; color: var(--quiet) }
  h3::first-letter, b span::first-letter { text-transform: uppercase }
  .day { border-radius: 16px; overflow: hidden; background: var(--surface) }
  .day button {
    display: flex; gap: 12px; align-items: center; text-align: start;
    width: 100%; min-height: 76px; padding: 10px;
  }
  .day button + button { border-top: 1px solid var(--divider-color) }
  .day [aria-current=true] { background: var(--raised) }
  .day img {
    flex: none; width: 88px; height: 56px; object-fit: cover;
    border-radius: 12px; background: var(--raised);
  }
  .day img:not([src]) { visibility: hidden }
  .day b {
    display: flex; align-items: center; gap: 8px;
    font-size: 17px; font-weight: 500; overflow-wrap: anywhere;
  }
  .day b span { display: block; min-width: 0 }
  .day .icon {
    --mdc-icon-size: 18px; flex: none; box-sizing: border-box;
    width: 28px; height: 28px; padding: 5px;
    border-radius: 50%; background: var(--raised);
  }
  .day small { display: block; margin-top: 4px; font-size: 15px; color: var(--quiet) }
  .pill {
    justify-self: start; display: flex; align-items: center; gap: 8px;
    min-height: 44px; padding: 0 20px 0 16px; border-radius: 22px;
    background: var(--surface); font-weight: 500;
  }

  @container (min-width: 768px) {
    .view:has(.side:not(:empty)) {
      grid-template-columns: minmax(0, 1fr) 352px; gap: 24px;
    }
    .side .tabs { top: var(--top) }
  }`;

const pause = (time) => new Promise((done) => setTimeout(done, time));

const make = (tag, properties = {}, ...children) => {
  const element = Object.assign(document.createElement(tag), properties);
  element.append(...children.filter(Boolean));
  return element;
};

// What Home Assistant's own cards do for the action "fire-dom-event".
const fire = (card, detail) =>
  card.dispatchEvent(
    new CustomEvent("ll-custom", { bubbles: true, composed: true, detail }),
  );

// Three things that Home Assistant and Frigate's integration do not promise.
// Without them: narrower margins, a button that opens nothing, Frigate's own title.
const isAlone = (layout) => layout === "panel";
const openHomeAssistantsView = (card, entityId) =>
  card.dispatchEvent(
    new CustomEvent("hass-more-info", {
      bubbles: true,
      composed: true,
      detail: { entityId },
    }),
  );
const whatWasSeen = ({ title, frigate }) => {
  const { label, sub_label, start_time, data } = frigate?.event ?? {};
  if (!label || !start_time) return { title };
  const [name] = [sub_label].flat();
  return { name, kind: label, at: start_time, score: data?.top_score };
};

// What Home Assistant's pages ask, once for all the cards of a page. Its own
// loadBackendTranslation asks only once: who comes meanwhile, or after the line was
// cut, gets no words.
const words = {};
const theWords = (hass, which) => {
  const { language } = hass.locale;
  const asked = `${language} ${which}`;
  words[asked] ??= hass
    .callWS({
      type: "frontend/get_translations",
      language,
      category: which,
      integration: [DOMAIN],
    })
    .then(
      ({ resources }) =>
        (key, values) =>
          (resources[key] ?? "").replace(/{(\w+)}/g, (_, name) => values[name]),
    )
    .catch((error) => {
      delete words[asked];
      throw error;
    });
  return words[asked];
};

// Look closer at what `stage` holds: two fingers, the wheel, or two presses. Then a
// drag moves it. While it is whole, one finger scrolls the page and a press goes through.
function zoomable(stage, { zoomed, pressed, zoomsOnTwoPresses }) {
  const fingers = new Map();
  let zoom = 1;
  let x = 0;
  let y = 0;
  let travelled = 0;
  let isOurs = false; // The last press: what `stage` holds must not hear it.
  let lastPress = 0;
  let lastScroll = 0;

  const put = (to, left = 0, top = 0) => {
    zoom = to < 1.02 ? 1 : Math.min(MOST_ZOOM, to);
    x = Math.min(0, Math.max(stage.clientWidth * (1 - zoom), left));
    y = Math.min(0, Math.max(stage.clientHeight * (1 - zoom), top));
    const where = `translate(${x}px, ${y}px) scale(${zoom})`;
    stage.style.setProperty("--zoom", zoom > 1 ? where : "none");
    stage.classList.toggle("zoomed", zoom > 1);
    zoomed(zoom > 1);
  };
  const inside = ({ clientX, clientY }) => {
    const { left, top } = stage.getBoundingClientRect();
    return [clientX - left, clientY - top];
  };
  // What was at `from` comes to `to`, `by` times larger.
  const closer = (by, [fromX, fromY], [toX, toY]) => {
    by = Math.min(MOST_ZOOM, Math.max(1, zoom * by)) / zoom;
    put(zoom * by, toX - (fromX - x) * by, toY - (fromY - y) * by);
  };
  // The middle of the fingers, and how far apart they are.
  const spread = () => {
    const [[ax, ay], [bx, by] = [ax, ay]] = [...fingers.values()];
    return [[(ax + bx) / 2, (ay + by) / 2], Math.hypot(ax - bx, ay - by)];
  };

  stage.addEventListener("pointerdown", (event) => {
    fingers.set(event.pointerId, inside(event));
    // Two fingers never press.
    travelled = fingers.size > 1 ? Infinity : 0;
    if (zoom > 1 || fingers.size > 1)
      for (const finger of fingers.keys()) stage.setPointerCapture(finger);
  });
  stage.addEventListener("pointermove", (event) => {
    // A mouse can be let go outside, where it is not heard.
    if (!event.buttons) fingers.delete(event.pointerId);
    if (!fingers.has(event.pointerId)) return;
    const [from, wide] = spread();
    fingers.set(event.pointerId, inside(event));
    const [to, wider] = spread();
    travelled +=
      Math.hypot(to[0] - from[0], to[1] - from[1]) + Math.abs(wider - wide);
    if (fingers.size === 2) closer(wider / (wide || 1), from, to);
    else if (zoom > 1) closer(1, from, to);
  });
  // Not on a click: right after a drag, a browser does not make one.
  stage.addEventListener("pointerup", (event) => {
    if (!fingers.delete(event.pointerId) || fingers.size) return;
    const moved = travelled > STILL;
    isOurs = zoom > 1 || moved;
    if (moved) return;
    const twice = event.timeStamp - lastPress < TWICE;
    lastPress = twice ? 0 : event.timeStamp;
    if (zoom > 1) {
      pressed();
      if (twice) put(1);
    } else if (twice && zoomsOnTwoPresses())
      closer(PRESS_ZOOM, inside(event), inside(event));
  });
  stage.addEventListener("pointercancel", ({ pointerId }) =>
    fingers.delete(pointerId),
  );
  // Two fingers are ours, never the page's.
  stage.addEventListener(
    "touchstart",
    (event) => {
      if (event.touches.length > 1 && event.cancelable) event.preventDefault();
    },
    { passive: false },
  );
  stage.addEventListener(
    "click",
    (event) => {
      if (!isOurs) return;
      isOurs = false;
      event.stopPropagation();
      event.preventDefault();
    },
    true,
  );
  stage.addEventListener(
    "wheel",
    (event) => {
      // The page scrolls first: only a wheel with nothing left to scroll looks closer.
      const scrolls =
        event.deltaY > 0 ||
        window.scrollY > 0 ||
        event.timeStamp - lastScroll < TWICE;
      if (zoom === 1 && !event.ctrlKey && scrolls) {
        lastScroll = event.timeStamp;
        return;
      }
      event.preventDefault();
      const by = Math.exp(-event.deltaY / (event.ctrlKey ? 100 : 400));
      closer(by, inside(event), inside(event));
    },
    { passive: false },
  );
  // Turned, or full screen: where it was no longer means anything.
  new ResizeObserver(() => put(1)).observe(stage);
  return () => put(1);
}

class Camera extends HTMLElement {
  static getStubConfig(_hass, entities, others) {
    const all = [...entities, ...others];
    return { entity: all.find((id) => id.startsWith("camera.")) ?? "" };
  }

  static getConfigForm() {
    const selector = { entity: { domain: "camera" } };
    return { schema: [{ name: "entity", required: true, selector }] };
  }

  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this.letGo = () => (this.held = null);
    this.photos = new Map();
  }

  setConfig(config) {
    if (!config.entity) throw new Error("entity: a camera is needed");
    this.config = config;
    // Nothing of another camera stays.
    this.letGo();
    this.release();
    this.next = this.asked = this.video = this.clip = null;
    this.about = this.view = this.elements = undefined;
    this.shadowRoot.replaceChildren();
    if (this._hass) this.ask();
  }

  set preview(preview) {
    // In the card's editor, the page that scrolls is not the page.
    this.toggleAttribute("preview", !!preview);
  }

  set layout(layout) {
    this.toggleAttribute("alone", isAlone(layout));
  }

  getCardSize() {
    return 10;
  }

  getGridOptions() {
    return { columns: 12 };
  }

  set hass(hass) {
    const before = this._hass;
    this._hass = hass;
    const changes = this.about?.changes;
    if (!before) {
      if (this.config) this.ask();
    } else if (changes && before.states[changes] !== hass.states[changes])
      this.ask();
    for (const element of this.elements ?? []) element.hass = hass;
    this.follow();
  }

  // A page hidden or left no longer hears the finger let go.
  connectedCallback() {
    document.addEventListener("visibilitychange", this.letGo);
    window.addEventListener("blur", this.letGo);
    if (this.isToAsk) this.ask();
    if (this.view) this.read();
  }

  disconnectedCallback() {
    this.letGo();
    document.removeEventListener("visibilitychange", this.letGo);
    window.removeEventListener("blur", this.letGo);
    if (this.clip) this.live();
    this.asked = this.listed = null;
    this.release();
  }

  // What goes with this camera: Easy Cameras says it, again when that changes.
  async ask() {
    const { config, _hass: hass } = this;
    const [about, helpers, localize, names] = await Promise.all(
      [
        hass.callWS({ type: `${DOMAIN}/camera`, entity: config.entity }),
        window.loadCardHelpers(),
        theWords(hass, "common"),
        theWords(hass, "selector"),
      ].map((answer) => answer.catch(() => null)),
    );
    if (config !== this.config) return;
    const isReady = helpers && localize && names;
    this.isToAsk = !about?.changes || !isReady;
    // Home Assistant is starting, or the line was cut.
    if (!about || !isReady)
      setTimeout(() => this.isConnected && this.ask(), 5000);
    if (!isReady) return;
    const now = about ?? this.about ?? {};
    if (this.about && JSON.stringify(now) === JSON.stringify(this.about))
      return;
    this.about = now;
    this.helpers = helpers;
    this.word = (key, values) =>
      localize(`component.${DOMAIN}.common.${key}`, values);
    this.kind = (kind) =>
      names(`component.${DOMAIN}.selector.kind.options.${kind}`) ||
      kind.replaceAll("_", " ");
    this.build();
  }

  build() {
    this.letGo();
    this.release();
    this.elements = new Set();
    this.picture = this.news = this.listed = this.clip = undefined;
    // Easy Cameras knows this camera, or it is any other.
    this.isOurs = "own" in this.about;
    this.own = this.isOurs ? this.about.own : this.config.entity;
    this.turns = this.config.turn ?? this.about.turn;

    this.stage = make("div", { className: "stage" });
    this.over = make("div", { className: "over" });
    this.back = this.button("whole", "magnify-minus-outline", () =>
      this.whole(),
    );
    this.whole = zoomable(this.stage, {
      zoomed: (zoomed) => {
        this.back.hidden = !zoomed;
        if (this.video) this.video.controls = !zoomed;
      },
      pressed: () => {
        if (this.video?.paused) this.video.play();
        else this.video?.pause();
      },
      // On a video, two presses belong to the browser's player.
      zoomsOnTwoPresses: () => !this.video,
    });

    const { recording, kept, offer } = this.about;
    this.pad = this.turns && this.arrows();
    this.switch = recording && this.recordingSwitch(recording);
    this.controls = make(
      "div",
      { className: "panel" },
      this.pad,
      this.switch,
      recording && this.lookedFor(recording),
    );
    this.gone = make("p", { textContent: this.word("controls_back") });
    this.note = make("p");
    this.list = make("div", { className: "panel" }, ...this.offered());
    // A tab is there when it holds something.
    const panels = [
      (this.turns || recording) && [
        "controls",
        make("div", {}, this.controls, this.gone),
      ],
      (kept || offer) && [
        "detections",
        make("div", { className: "panel" }, this.note, this.list),
      ],
    ].filter(Boolean);
    const tabs = panels.length > 1 && this.tabs(panels);
    this.view = make(
      "div",
      { className: "view" },
      make("div", { className: "screen" }, this.stage, this.over),
      make(
        "div",
        { className: "side" },
        tabs,
        ...panels.map(([, panel]) => panel),
      ),
    );
    this.shadowRoot.replaceChildren(
      make("style", { textContent: STYLE }),
      this.view,
    );
    this.follow();
  }

  // One of Home Assistant's own cards or elements.
  native(element) {
    element.hass = this._hass;
    this.elements.add(element);
    return element;
  }

  icon(name) {
    const icon = this.helpers.createHuiElement({
      type: "icon",
      icon: `mdi:${name}`,
      title: null,
      tap_action: NOTHING,
      hold_action: NOTHING,
    });
    icon.hass = this._hass;
    icon.classList.add("icon");
    return icon;
  }

  button(word, icon, onclick) {
    const title = this.word(word);
    return make(
      "button",
      { title, ariaLabel: title, onclick },
      this.icon(icon),
    );
  }

  // It stays where it was pressed until Home Assistant answers.
  recordingSwitch(entity) {
    const press = async () => {
      if (button.isAsked) return;
      button.isAsked = true;
      const isOn = button.ariaChecked !== "true";
      button.ariaChecked = String(isOn);
      const what = isOn ? "turn_on" : "turn_off";
      await this._hass
        .callService("switch", what, {}, { entity_id: entity })
        .catch(() => {}); // Home Assistant said why.
      button.isAsked = false;
      this.follow();
    };
    const button = make(
      "button",
      { className: "switch", role: "switch", onclick: press },
      this.icon("record-rec"),
      make("span", { textContent: this.word("recording") }),
      make("span", { className: "track" }),
    );
    return button;
  }

  // What Frigate looks for, and for who can change it, how: kinds.js asks.
  lookedFor(looks_for) {
    this.kinds = make("small");
    const about = make(
      "span",
      {},
      make("b", { textContent: this.word("looks_for_now") }),
      this.kinds,
    );
    if (!this._hass.user.is_admin)
      return make("div", { className: "row" }, about);
    if (!this.about.is_ours) {
      const where = this.word("change_in_frigate");
      about.append(make("small", { textContent: where }));
      return make("div", { className: "row" }, about);
    }
    const onclick = () => fire(this, { [DOMAIN]: { looks_for } });
    const change = make("span", { textContent: this.word("change") });
    return make("button", { className: "row", onclick }, about, change);
  }

  // Why there is nothing to see again, and for who can change it, how.
  offered() {
    const { offer } = this.about;
    if (!offer) return [];
    const what = offer === "connect" ? "offer_connect" : "offer";
    const why = make("p", { textContent: this.word(what) });
    if (offer !== "send") return [why];
    const send = this.helpers.createCardElement({
      type: "button",
      name: this.word("send_to_frigate"),
      show_icon: false,
      tap_action: { action: "fire-dom-event", [DOMAIN]: {} },
      hold_action: NOTHING,
    });
    return [why, this.native(send)];
  }

  tabs(panels) {
    const tabs = panels.map(([word, panel]) => {
      const name = this.word(word);
      Object.assign(panel, { role: "tabpanel", ariaLabel: name });
      return make("button", { textContent: name, role: "tab" });
    });
    const open = (chosen) => {
      this.tab = panels[chosen][0];
      tabs.forEach((tab, at) => {
        tab.ariaSelected = String(at === chosen);
        tab.tabIndex = at === chosen ? 0 : -1;
        panels[at][1].hidden = at !== chosen;
      });
      if (this.tab === "detections") this.read();
      else if (this.clip) this.live();
    };
    tabs.forEach((tab, at) => {
      tab.addEventListener("click", () => open(at));
      tab.addEventListener("keydown", ({ key }) => {
        if (key !== "ArrowLeft" && key !== "ArrowRight") return;
        open(1 - at);
        tabs[1 - at].focus();
      });
    });
    // The one that was open, when the view is made again.
    open(this.tab === "detections" ? 1 : 0);
    return make("div", { className: "tabs", role: "tablist" }, ...tabs);
  }

  // What changes by itself: the camera answers or not, Frigate records it or not,
  // something was just seen.
  follow() {
    if (!this.view) return;
    const { answers, picture: frigates, recording, news = [] } = this.about;
    const state = (entity) => this._hass.states[entity]?.state;
    const isThere = (entity) =>
      ![undefined, "unavailable"].includes(state(entity));
    // Frigate's picture spares the camera.
    const pictures = [state(recording) === "on" && frigates, this.own];
    const picture =
      (state(answers) !== "off" &&
        pictures.find((entity) => entity && isThere(entity))) ||
      null;
    this.controls.hidden = !picture;
    this.gone.hidden = !!picture;
    if (this.switch && !this.switch.isAsked) {
      this.switch.ariaChecked = String(state(recording) === "on");
      this.switch.disabled = !isThere(recording);
    }
    this.note.hidden = !picture || state(recording) !== "off";
    // While Frigate does not answer, what it looked for stays.
    const kinds = this._hass.states[recording]?.attributes.looks_for;
    if (kinds) {
      this.kinds.textContent =
        kinds.map(this.kind).join(", ") || this.word("looks_for_nothing");
      this.note.textContent = this.word(
        kinds.length ? "recording_off" : "nothing_looked_for",
      );
    }
    if (picture !== this.picture) {
      // From Frigate's picture to the camera's own, one looks at the same place.
      const isSamePlace = this.picture && picture;
      this.picture = picture;
      if (!this.clip) this.live(isSamePlace);
    }
    const heard = JSON.stringify(news.map(state));
    if (heard !== this.news) {
      this.news = heard;
      this.read();
    }
  }

  // Something in the frame, and the buttons over it.
  show(what, ...over) {
    this.video = what.tagName === "VIDEO" ? what : null;
    this.over.classList.toggle("clip", !!this.video);
    this.stage.replaceChildren(what);
    this.over.replaceChildren(this.back, ...over.filter(Boolean));
  }

  say(words, more) {
    const said = make("span", { textContent: words });
    this.whole();
    this.show(make("div", { className: "say" }, more, said));
  }

  live(isSamePlace = false) {
    if (!isSamePlace) this.whole();
    this.mark(null);
    this.elements.delete(this.playing);
    const { picture: entity } = this;
    if (!entity) {
      if (!this.isOurs && !this._hass.states[this.own])
        this.say(this.word("unknown", { entity: this.own }));
      else this.say(this.word("off"), this.icon("camera-off"));
      return;
    }
    this.playing = this.native(
      this.helpers.createCardElement({
        type: "picture-entity",
        entity,
        camera_view: "live",
        show_name: false,
        show_state: false,
        aspect_ratio: "16:9",
        fit_mode: "contain",
        tap_action: NOTHING,
        hold_action: NOTHING,
        double_tap_action: NOTHING,
      }),
    );
    // Home Assistant's own view of the camera has its sound.
    const listen = async () => {
      // Full screen would hide it.
      if (document.fullscreenElement) await document.exitFullscreen();
      openHomeAssistantsView(this, entity);
    };
    const fill = () =>
      document.fullscreenElement
        ? document.exitFullscreen()
        : this.stage.parentElement.requestFullscreen();
    this.show(
      this.playing,
      this.button("sound", "volume-high", listen),
      document.fullscreenEnabled && this.button("full", "fullscreen", fill),
    );
  }

  arrows() {
    const pad = make("div", { className: "pad", role: "group" });
    pad.ariaLabel = this.word("turn");
    const ways = Object.keys(TURNS).filter(
      (way) => typeof this.turns === "string" || this.turns[way],
    );
    pad.append(...ways.map((way) => this.arrow(way)));
    return pad;
  }

  arrow(way) {
    const button = this.button(`turn_${way}`, `chevron-${way}`, (event) => {
      // From a keyboard or a screen reader: a finger was heard going down.
      if (!event.detail) this.turn(way);
    });
    button.className = way;
    button.addEventListener("pointerdown", (event) => {
      if (event.button) return;
      button.setPointerCapture(event.pointerId);
      this.held = way;
      this.turn(way);
    });
    for (const end of ["pointerup", "pointercancel", "lostpointercapture"])
      button.addEventListener(end, this.letGo);
    button.addEventListener("contextmenu", (event) => event.preventDefault());
    return button;
  }

  // One step a press; held, one step after the other. Each stops by itself, and the
  // next one waits for that.
  async turn(way) {
    this.next = way;
    if (this.turning) return;
    this.turning = true;
    try {
      while ((way = this.next)) {
        this.next = null;
        const button = this.pad.querySelector(`.${way}`);
        button.classList.add("on");
        try {
          // A button is answered at once, and so is a camera without this move.
          await Promise.all([this.step(way), pause(STEP)]);
        } finally {
          button.classList.remove("on");
        }
        this.next ??= this.held;
      }
    } catch {
      // Home Assistant said why.
      this.next = this.held = null;
    } finally {
      this.turning = false;
    }
  }

  step(way) {
    const { turns, _hass: hass } = this;
    if (typeof turns !== "string")
      return hass.callService("button", "press", {}, { entity_id: turns[way] });
    // Home Assistant itself stops the camera, and answers only then.
    return hass.callService(
      "onvif",
      "ptz",
      {
        move_mode: "ContinuousMove",
        continuous_duration: STEP / 1000,
        ...TURNS[way],
      },
      { entity_id: turns },
    );
  }

  // The last things seen, by day.
  async read() {
    const { kept, clips: where } = this.about;
    if (!kept || !this.isConnected) return;
    const asked = (this.asked = {});
    let clips;
    try {
      const found = await this._hass.callWS({
        type: "media_source/browse_media",
        // Frigate gives the same answer for 5 seconds: another "after", long
        // before any clip, makes each question new.
        media_content_id: where.replace("///", `/${Date.now() % 1e9}//`),
      });
      clips = found.children.filter((clip) => clip.can_play).slice(0, LISTED);
    } catch {
      clips = null;
    }
    if (asked !== this.asked) return;
    if (!clips?.length) {
      this.listed = undefined;
      const why = this.word(clips ? "nothing_seen" : "not_read");
      this.list.replaceChildren(make("p", { textContent: why }));
      this.release();
      return;
    }
    const days = new Map();
    for (const clip of clips) {
      const day = this.day(whatWasSeen(clip).at);
      days.set(day, [...(days.get(day) ?? []), clip]);
    }
    const listed = JSON.stringify([...days]);
    if (listed === this.listed) return;
    this.listed = listed;
    this.list.replaceChildren(
      ...[...days].map(([day, seen]) =>
        make(
          "section",
          {},
          day && make("h3", { textContent: day }),
          make(
            "div",
            { className: "day" },
            ...seen.map((clip) => this.row(clip)),
          ),
        ),
      ),
      this.allClips("all", this.icon("history")),
    );
    this.release(clips.map(({ thumbnail }) => thumbnail));
  }

  // Home Assistant's Media, where all the clips are.
  allClips(word, icon) {
    const where = encodeURIComponent(`video,${this.about.clips}`);
    const href = `/media-browser/browser/${where}`;
    return make("a", { className: "pill", href }, icon, this.word(word));
  }

  // As the user chose to read dates in Home Assistant.
  date(seconds, options) {
    const { language, time_format, time_zone } = this._hass.locale;
    const server = this._hass.config.time_zone;
    return new Intl.DateTimeFormat(language, {
      ...options,
      ...(options.hour && { hour12: { 12: true, 24: false }[time_format] }),
      timeZone: time_zone === "server" ? server : undefined,
    }).format(seconds * 1000);
  }

  day(seconds) {
    if (!seconds) return "";
    const full = { weekday: "long", day: "numeric", month: "long" };
    const day = this.date(seconds, full);
    const { language } = this._hass.locale;
    const said = new Intl.RelativeTimeFormat(language, { numeric: "auto" });
    for (const ago of [0, 1])
      if (day === this.date(Date.now() / 1000 - ago * 86400, full))
        return said.format(-ago, "day");
    return day;
  }

  row(clip) {
    const { title, name, kind, at, score } = whatWasSeen(clip);
    const known = kind in KINDS;
    const what =
      name ||
      (known ? this.word(`seen_${kind}`) : kind?.replaceAll("_", " ")) ||
      title;
    const sure =
      score && this.word("sure", { score: String(Math.round(score * 100)) });
    const when = at && this.date(at, { hour: "numeric", minute: "2-digit" });
    const photo = make("img", { alt: "" });
    const row = make(
      "button",
      { clip: clip.media_content_id },
      photo,
      make(
        "span",
        {},
        make(
          "b",
          {},
          this.icon(known ? KINDS[kind] : "eye"),
          make("span", { textContent: what }),
        ),
        when &&
          make("small", {
            textContent: [when, sure].filter(Boolean).join(" · "),
          }),
      ),
    );
    row.ariaCurrent = String(row.clip === this.clip);
    row.addEventListener("click", () => this.play(row.clip, photo.src));
    this.photo(clip.thumbnail).then((url) => {
      if (url) photo.src = url;
    });
    return row;
  }

  // A photo is only for who is signed in.
  photo(path) {
    if (!path) return Promise.resolve(null);
    if (!this.photos.has(path))
      this.photos.set(
        path,
        this._hass
          .fetchWithAuth(path)
          .then(async (answer) =>
            answer.ok ? URL.createObjectURL(await answer.blob()) : null,
          )
          .catch(() => null),
      );
    return this.photos.get(path);
  }

  // A browser keeps each photo until it is told that nobody looks at it.
  release(shown = []) {
    for (const [path, photo] of this.photos)
      if (!shown.includes(path)) {
        this.photos.delete(path);
        photo.then((url) => url && URL.revokeObjectURL(url));
      }
  }

  // Which of the list is playing.
  mark(clip) {
    this.clip = clip;
    for (const row of this.list.querySelectorAll(".day button"))
      row.ariaCurrent = String(row.clip === clip);
  }

  async play(clip, poster) {
    this.mark(clip);
    const video = make("video", {
      controls: true,
      autoplay: true,
      playsInline: true,
      poster,
    });
    let kind;
    const failed = () => {
      if (this.video !== video) return;
      if (kind && !video.canPlayType(kind))
        this.say(this.word("not_here"), this.allClips("elsewhere"));
      else this.say(this.word("no_clip"), this.icon("video-off-outline"));
    };
    this.whole();
    this.show(video);
    try {
      const { url, mime_type } = await this._hass.callWS({
        type: "media_source/resolve_media",
        media_content_id: clip,
      });
      // Something else is looked at by now: its sound would play alone.
      if (this.video !== video) return;
      kind = mime_type;
      video.addEventListener("error", failed);
      video.src = this._hass.hassUrl(url);
      await video.play();
    } catch ({ name }) {
      // A browser may refuse a sound that no press has just asked for.
      if (this.video === video && name === "NotAllowedError") {
        video.muted = true;
        video.play().catch(() => {});
      } else if (!kind) failed();
    }
  }
}

customElements.define(TAG, Camera);

// Home Assistant offers it among the cards, and for any camera chosen there.
const texts = new URL(import.meta.url).searchParams;
window.customCards ??= [];
window.customCards.push({
  type: TAG,
  name: "Easy Cameras",
  // As page.js does.
  get description() {
    const { lang } = document.documentElement;
    return texts.get(`description.${lang}`) ?? texts.get("description.en");
  },
  preview: true,
  documentationURL: "https://github.com/KelianS/ha-easy-cameras",
  getEntitySuggestion: (_hass, entity) =>
    entity.startsWith("camera.")
      ? { config: { type: `custom:${TAG}`, entity } }
      : null,
});
