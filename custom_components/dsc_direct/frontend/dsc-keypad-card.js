// DSC Direct keypad card: every click is forwarded to the panel over the WebSocket API.
// Service calls are not used here because Home Assistant records their data, including typed codes.
const KEYS = '123456789*0#'.split('');
const FUNCTION_KEYS = [['a', 'F1 · W domu'], ['b', 'F2 · Poza domem'], ['c', 'F3 · Gong'], ['d', 'F4 · Reset'], ['e', 'F5 · Wyjście'], ['<', '◀'], ['>', '▶']];
const EMERGENCY_KEYS = [['F', 'Pożar (F)'], ['A', 'Pomoc (A)'], ['P', 'Napad (P)']];
const LEDS = [['ready', 'Gotowość'], ['armed', 'Czuwanie'], ['memory', 'Pamięć'], ['bypass', 'Bypass'], ['trouble', 'Usterka'], ['program', 'Program'], ['fire', 'Pożar']];
const HOLD_MS = 2000;

const STYLE = `
ha-card{padding:16px}
.head{display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:10px}
.head b{font-size:18px}
.lcd{background:#0d2a22;color:#cdeee2;border-radius:10px;padding:10px 12px;font-family:monospace;min-height:48px;display:grid;gap:2px}
.typed{color:#51e1be;letter-spacing:6px;min-height:20px}
.leds{display:flex;flex-wrap:wrap;gap:6px;margin:10px 0}
.led{font-size:12px;padding:2px 8px;border-radius:12px;border:1px solid var(--divider-color);color:var(--secondary-text-color)}
.led.on{background:var(--success-color,#43a047);color:#fff;border-color:transparent}
.led.flash{background:var(--warning-color,#ffa000);color:#fff;border-color:transparent;animation:blink 1s steps(2) infinite}
@keyframes blink{50%{opacity:.35}}
.keys{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin:10px 0}
.row{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0}
button{font:inherit;border:1px solid var(--divider-color);border-radius:10px;background:var(--card-background-color);color:var(--primary-text-color);cursor:pointer;padding:8px}
.keys button{min-height:52px;font-size:22px;font-weight:600}
.row button{flex:1;min-width:60px;font-size:12px}
button.hit{background:var(--primary-color);color:var(--text-primary-color,#fff)}
.emergency button{border-color:var(--error-color,#db4437);color:var(--error-color,#db4437)}
.emergency button.hold{background:var(--error-color,#db4437);color:#fff}
button:disabled{opacity:.45;cursor:not-allowed}
.msg{min-height:18px;font-size:13px;color:var(--secondary-text-color)}
.msg.error{color:var(--error-color,#db4437)}
`;

class DscKeypadCard extends HTMLElement {
  setConfig(config) {
    const partition = Number(config.partition);
    if (!Number.isInteger(partition) || partition < 1 || partition > 8) {
      throw new Error('dsc-keypad-card: ustaw "partition" (1–8).');
    }
    this._config = { ...config, partition };
    this._queue = Promise.resolve();
    this._sequence = 0;
    this._typed = 0;
    this._build();
  }

  set hass(hass) {
    this._hass = hass;
    this._update();
  }

  getCardSize() {
    return 8;
  }

  static getStubConfig() {
    return { partition: 1 };
  }

  _el(parent, tag, text = '', cls = '') {
    const element = document.createElement(tag);
    element.textContent = text;
    if (cls) element.className = cls;
    parent.append(element);
    return element;
  }

  _build() {
    const root = this.shadowRoot || this.attachShadow({ mode: 'open' });
    root.replaceChildren();
    this._el(root, 'style', STYLE);
    const card = this._el(root, 'ha-card');
    const head = this._el(card, 'div', '', 'head');
    this._title = this._el(head, 'b');
    this._el(head, 'span', 'P' + this._config.partition);
    const lcd = this._el(card, 'div', '', 'lcd');
    this._state = this._el(lcd, 'span');
    this._typedEl = this._el(lcd, 'span', '', 'typed');
    this._leds = this._el(card, 'div', '', 'leds');
    const keys = this._el(card, 'div', '', 'keys');
    this._buttons = [];
    for (const key of KEYS) {
      const button = this._el(keys, 'button', key);
      button.addEventListener('click', () => this._press(key, button));
      this._buttons.push(button);
    }
    const functions = this._el(card, 'div', '', 'row');
    for (const [key, label] of FUNCTION_KEYS) {
      const button = this._el(functions, 'button', label);
      button.addEventListener('click', () => this._press(key, button));
      this._buttons.push(button);
    }
    const emergency = this._el(card, 'div', '', 'row emergency');
    for (const [key, label] of EMERGENCY_KEYS) {
      const button = this._el(emergency, 'button', label);
      button.title = 'Przytrzymaj 2 s';
      let timer;
      const stop = () => { clearTimeout(timer); button.classList.remove('hold'); };
      button.addEventListener('pointerdown', () => {
        if (button.disabled) return;
        button.classList.add('hold');
        timer = setTimeout(() => { stop(); this._press(key); }, HOLD_MS);
      });
      for (const name of ['pointerup', 'pointerleave', 'pointercancel']) button.addEventListener(name, stop);
      this._buttons.push(button);
    }
    this._message = this._el(card, 'div', '', 'msg');
    this._update();
  }

  _entity() {
    return this._config?.entity && this._hass ? this._hass.states[this._config.entity] : undefined;
  }

  _blocked() {
    if (!this._hass) return 'Ładowanie…';
    const entity = this._entity();
    if (entity && entity.attributes.keypad === false) return 'Klawiatura zdalna wyłączona w opcjach aplikacji (ha_keypad).';
    if (entity && entity.state === 'unavailable') return 'Brak aktualnych danych z centrali.';
    return '';
  }

  _update() {
    if (!this._title) return;
    const entity = this._entity();
    this._title.textContent = this._config.name || entity?.attributes.friendly_name || 'Klawiatura DSC';
    this._state.textContent = entity ? (entity.attributes.state_text || entity.state) : 'P' + this._config.partition;
    this._leds.replaceChildren();
    const leds = entity?.attributes.keypad_leds || {};
    if (Object.keys(leds).length) {
      for (const [key, label] of LEDS) this._el(this._leds, 'span', label, 'led ' + (leds[key] || 'off'));
    }
    const blocked = this._blocked();
    for (const button of this._buttons) button.disabled = Boolean(blocked);
    if (blocked) this._show(blocked, false);
    else if (this._message.dataset.kind === 'blocked') this._show('', false);
  }

  _show(text, error) {
    this._message.textContent = text;
    this._message.className = 'msg' + (error ? ' error' : '');
    this._message.dataset.kind = error ? 'error' : text ? 'blocked' : '';
  }

  _showTyped() {
    this._typedEl.textContent = '•'.repeat(Math.min(this._typed, 8));
    clearTimeout(this._typedTimer);
    this._typedTimer = setTimeout(() => { this._typed = 0; this._typedEl.textContent = ''; }, 5000);
  }

  _press(key, button) {
    if (this._blocked()) return;
    this._typed = /^[0-9]$/.test(key) ? this._typed + 1 : 0;
    this._showTyped();
    if (button) {
      button.classList.add('hit');
      setTimeout(() => button.classList.remove('hit'), 150);
    }
    const partition = this._config.partition;
    const sequence = this._sequence;
    // Chained so the panel receives clicks in the same order as on a physical keypad.
    // After a failure the queued rest is dropped: a code with a missing digit would be a different code.
    this._queue = this._queue.then(async () => {
      if (sequence !== this._sequence) return;
      try {
        await this._hass.callWS({ type: 'dsc_direct/keypress', partition, keys: key });
      } catch (err) {
        this._sequence += 1;
        this._typed = 0;
        this._typedEl.textContent = '';
        this._show((err?.message || 'Klawisz odrzucony.') + ' Przerwano wpisywanie — naciśnij # i zacznij od nowa.', true);
        clearTimeout(this._errorTimer);
        this._errorTimer = setTimeout(() => {
          if (this._message.dataset.kind === 'error') this._show('', false);
        }, 8000);
      }
    });
  }
}

customElements.define('dsc-keypad-card', DscKeypadCard);
window.customCards = window.customCards || [];
window.customCards.push({
  type: 'dsc-keypad-card',
  name: 'DSC Direct keypad',
  description: 'Klawiatura DSC — każde kliknięcie trafia od razu do centrali.',
});
