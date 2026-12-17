/* Figure Pre-Order Indexer - dashboard logic (Alpine.js). No build step, no network needed. */

const STRINGS = window.FPI_STRINGS || {};
const LANG = window.FPI_LANG || 'en';
const LOCALE = (() => {
  const nav = (navigator.language || '').toLowerCase();
  return nav.startsWith(LANG) ? navigator.language : LANG;
})();
const CURRENCY_COLORS = ['text-sky-400', 'text-emerald-400', 'text-violet-400'];
const POLL_MS = 30 * 60 * 1000;

function app() {
  return {
    // ---- data from the server
    state: {
      app: { name: '', version: '', kofi: '', repo: '' },
      settings: { language: LANG, currencies: [], default_ordered_by: '', reminder_days: 7, notifications: false },
      fx: { base: 'JPY', rates: {}, fetched_at: null, stale: false, source: 'live' },
      available_years: [], monthly_totals: [], reminders: [], vendors: [], statuses: [],
      yearly_totals: { active_count: 0, total_count: 0, jpy: 0, converted: {} },
      items: [],
    },
    loaded: false,

    // ---- ui state
    loading: false,
    syncingId: null,
    savedBadge: false,
    savedTimer: null,
    toasts: [],
    toastSeq: 0,
    converterJpy: 10000,
    monthFilter: 'ALL',
    statusFilter: 'ALL',
    unpaidOnly: false,
    yearFilter: 'ALL',

    // ---- add form
    newUrl: '',
    newShipping: 0,
    newOrderedDate: '',
    newDeadline: '',
    newOrderedBy: '',
    newStatus: 'Pre-Ordered',
    newTransitMin: 7,
    newTransitMax: 21,

    // ---- modals
    settingsOpen: false,
    draft: { language: LANG, currencies: ['', '', ''], default_ordered_by: '', reminder_days: 7, notifications: false },
    currencyOptions: [],
    historyOpen: false,
    history: null,
    historyCurrency: 'JPY',

    // =============================================================== text and formatting
    t(key, params) {
      let text = STRINGS[key];
      if (text === undefined) return key;
      if (params) {
        for (const [name, value] of Object.entries(params)) {
          text = text.split('{' + name + '}').join(String(value));
        }
      }
      return text;
    },
    plural(n, key) {
      return this.t(key + (n === 1 ? '_one' : '_other'), { n });
    },
    money(value, currency) {
      if (value === null || value === undefined || Number.isNaN(Number(value))) return '—';
      try {
        return new Intl.NumberFormat(LOCALE, {
          style: 'currency',
          currency,
          maximumFractionDigits: currency === 'JPY' ? 0 : 2,
          minimumFractionDigits: currency === 'JPY' ? 0 : 2,
        }).format(Number(value));
      } catch (e) {
        return currency + ' ' + Number(value).toFixed(2);
      }
    },
    yen(value) {
      return this.money(value || 0, 'JPY');
    },
    parseDay(iso) {
      const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || '');
      return m ? new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3])) : null;
    },
    fmtDate(iso) {
      const d = this.parseDay(iso);
      return d ? new Intl.DateTimeFormat(LOCALE, { dateStyle: 'medium' }).format(d) : '';
    },
    fmtMonth(ym) {
      const m = /^(\d{4})-(\d{2})$/.exec(ym || '');
      if (!m) return ym || '';
      return new Intl.DateTimeFormat(LOCALE, { month: 'long', year: 'numeric' }).format(new Date(Number(m[1]), Number(m[2]) - 1, 1));
    },
    monthName(ym) {
      return ym ? this.fmtMonth(ym) : this.t('unassigned');
    },
    fmtDateTime(iso) {
      const d = new Date(iso);
      return Number.isNaN(d.getTime()) ? '' : new Intl.DateTimeFormat(LOCALE, { dateStyle: 'medium', timeStyle: 'short' }).format(d);
    },
    releaseText(item) {
      const d = this.parseDay(item.release_date);
      if (d) return new Intl.DateTimeFormat(LOCALE, { month: 'short', year: 'numeric' }).format(d);
      return item.release_label || this.t('card.tbd');
    },
    deliveryText(item) {
      if (!item.delivery_start) return this.t('card.delivery_tbd');
      return this.fmtDate(item.delivery_start) + ' – ' + this.fmtDate(item.delivery_end);
    },
    statusLabel(status) {
      return this.t('status.' + status);
    },
    statusClass(status) {
      switch (status) {
        case 'Invoice Ready': return 'bg-amber-950/90 text-amber-300 border-amber-600/70';
        case 'Paid': return 'bg-emerald-950/90 text-emerald-300 border-emerald-600/70';
        case 'Shipped': return 'bg-sky-950/90 text-sky-300 border-sky-600/70';
        case 'Delivered': return 'bg-teal-950/90 text-teal-200 border-teal-600/70';
        default: return 'bg-indigo-950/90 text-indigo-300 border-indigo-600/70';
      }
    },
    vendorClass(vendor) {
      return vendor === 'goodsmile'
        ? 'bg-orange-950/80 text-orange-300 border-orange-700/60'
        : 'bg-pink-950/80 text-pink-300 border-pink-700/60';
    },
    placeholder(w, h, label) {
      const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}">`
        + '<rect width="100%" height="100%" fill="#0f172a"/>'
        + `<text x="50%" y="50%" fill="#94a3b8" font-family="sans-serif" font-size="${Math.max(10, Math.round(h / 14))}" `
        + `text-anchor="middle" dominant-baseline="middle">${label}</text></svg>`;
      return 'data:image/svg+xml;utf8,' + encodeURIComponent(svg);
    },

    // =============================================================== currencies
    get currencies() {
      return this.state.settings.currencies || [];
    },
    currencyColor(index) {
      return CURRENCY_COLORS[index % CURRENCY_COLORS.length];
    },
    convertedJpy(cur) {
      const rate = this.state.fx.rates[cur];
      if (rate === null || rate === undefined) return null;
      return Math.round((Number(this.converterJpy) || 0) * rate * 100) / 100;
    },
    fxText() {
      const label = this.state.fx.source === 'live' ? this.t('fx.live')
        : this.state.fx.source === 'cache' ? this.t('fx.cached') : this.t('fx.offline');
      const parts = this.currencies.map((cur) => {
        const rate = this.state.fx.rates[cur];
        return rate === null || rate === undefined ? `${cur} —` : `${Number(Number(rate).toPrecision(4))} ${cur}`;
      });
      return { label, rates: parts.length ? '1 JPY = ' + parts.join(' · ') : '' };
    },
    get fxStale() {
      return !!this.state.fx.stale;
    },

    // =============================================================== feedback
    toast(kind, text, ms) {
      const id = ++this.toastSeq;
      this.toasts.push({ id, kind, text });
      setTimeout(() => this.dismissToast(id), ms || (kind === 'error' ? 9000 : 5000));
    },
    dismissToast(id) {
      this.toasts = this.toasts.filter((x) => x.id !== id);
    },
    flashSaved() {
      this.savedBadge = true;
      clearTimeout(this.savedTimer);
      this.savedTimer = setTimeout(() => { this.savedBadge = false; }, 1800);
    },
    errorText(detail) {
      const code = detail && detail.code;
      const message = (detail && detail.message) || (typeof detail === 'string' ? detail : '');
      const key = 'errors.' + code;
      if (code && STRINGS[key]) {
        return this.t(key, { message, shops: this.state.vendors.map((v) => v.label).join(', ') });
      }
      return message || this.t('errors.generic');
    },
    warningText(code) {
      return STRINGS['warnings.' + code] ? this.t('warnings.' + code) : code;
    },
    showWarnings(prefixKey, warnings) {
      if (!warnings || !warnings.length) return;
      this.toast('warn', this.t(prefixKey) + '\n• ' + warnings.map((w) => this.warningText(w)).join('\n• '), 12000);
    },
    async api(method, url, body) {
      try {
        const res = await fetch(url, {
          method,
          headers: body !== undefined ? { 'Content-Type': 'application/json' } : undefined,
          body: body !== undefined ? JSON.stringify(body) : undefined,
        });
        let data = null;
        try { data = await res.json(); } catch (e) { data = null; }
        if (!res.ok) {
          const detail = data && data.detail;
          const first = Array.isArray(detail) ? detail[0] : detail;
          return { ok: false, status: res.status, error: this.errorText(Array.isArray(detail) ? { code: 'validation', message: first && first.msg } : detail) };
        }
        return { ok: true, status: res.status, data };
      } catch (e) {
        return { ok: false, status: 0, error: this.t('errors.network', { message: e.message }) };
      }
    },

    // =============================================================== loading
    async init() {
      await this.loadState();
      this.newOrderedBy = this.state.settings.default_ordered_by || '';
      setInterval(() => this.loadState(false), POLL_MS);
      window.addEventListener('keydown', (e) => { if (e.key === 'Escape') this.closeModals(); });
    },
    async loadState(refreshFx = false) {
      const params = new URLSearchParams();
      if (refreshFx) params.set('refresh_fx', 'true');
      if (this.unpaidOnly) params.set('unpaid_only', 'true');
      if (this.yearFilter !== 'ALL') params.set('year', this.yearFilter);
      const qs = params.toString();
      const res = await this.api('GET', '/api/state' + (qs ? '?' + qs : ''));
      if (res.ok) {
        this.state = res.data;
        this.loaded = true;
        this.checkNotifications();
      } else if (!this.loaded) {
        this.toast('error', res.error);
      }
    },

    // =============================================================== derived lists
    availableOrderMonths() {
      const months = new Set();
      (this.state.items || []).forEach((i) => { if (i.order_month) months.add(i.order_month); });
      return Array.from(months).sort();
    },
    filteredCardItems() {
      const items = this.state.items || [];
      return this.statusFilter === 'ALL' ? items : items.filter((i) => i.status === this.statusFilter);
    },
    filteredLedgerItems() {
      let items = this.state.items || [];
      if (this.monthFilter !== 'ALL') items = items.filter((i) => i.order_month === this.monthFilter);
      if (this.statusFilter !== 'ALL') items = items.filter((i) => i.status === this.statusFilter);
      return items;
    },
    detectedShop() {
      const text = this.newUrl.trim();
      if (!text) return null;
      let host = '';
      try { host = new URL(text).hostname.toLowerCase(); } catch (e) { host = ''; }
      let id = null;
      if (/^(figure|neod|goods|toy|card|game|book)-/i.test(text) || /(^|\.)amiami\.(com|jp)$/.test(host)) id = 'amiami';
      else if (/(^|\.)goodsmile\.com$/.test(host)) id = 'goodsmile';
      const vendor = this.state.vendors.find((v) => v.id === id);
      return { ok: !!vendor, label: vendor ? vendor.label : '' };
    },
    shopsText() {
      return this.state.vendors.map((v) => v.label).join(', ');
    },
    reminderText(r) {
      if (r.severity === 'today') return this.t('reminders.today');
      if (r.severity === 'overdue') return this.plural(Math.abs(r.days_left), 'reminders.overdue');
      return this.plural(r.days_left, 'reminders.in_days');
    },
    reminderClass(r) {
      return r.severity === 'overdue' ? 'text-rose-300' : r.severity === 'today' ? 'text-amber-300' : 'text-sky-300';
    },
    deadlineClass(item) {
      const d = item.days_to_payment;
      if (item.is_paid || d === null || d === undefined) return 'text-slate-300';
      return d < 0 ? 'text-rose-300' : d <= this.state.settings.reminder_days ? 'text-amber-300' : 'text-slate-300';
    },
    daysText(n) {
      return n === null || n === undefined ? '' : this.t('card.days_n', { n });
    },
    priceChangeText(item) {
      const c = item.price_change;
      if (!c || !c.last_change) return '';
      const amount = this.yen(Math.abs(c.last_change));
      return this.t(c.last_change < 0 ? 'card.price_down' : 'card.price_up', { amount });
    },

    // =============================================================== actions
    async addItem() {
      if (!this.newUrl.trim()) return;
      this.loading = true;
      const res = await this.api('POST', '/api/items', {
        url: this.newUrl.trim(),
        shipping_jpy: Math.max(0, Number(this.newShipping) || 0),
        ordered_date: this.newOrderedDate || '',
        payment_deadline: this.newDeadline || null,
        ordered_by: this.newOrderedBy || '',
        status: this.newStatus || 'Pre-Ordered',
        transit_days_min: Math.max(0, Number(this.newTransitMin) || 0),
        transit_days_max: Math.max(0, Number(this.newTransitMax) || 0),
        headless: false,
      });
      this.loading = false;
      if (!res.ok) {
        this.toast('error', res.error);
        return;
      }
      this.newUrl = '';
      this.newShipping = 0;
      this.newOrderedDate = '';
      this.newDeadline = '';
      this.newStatus = 'Pre-Ordered';
      await this.loadState();
      this.flashSaved();
      if (res.data.warnings.length) this.showWarnings('toasts.added_warn', res.data.warnings);
      else this.toast('ok', this.t('toasts.added'));
    },
    async toggleActive(item) {
      await this.updateField(item.id, { is_active: !item.is_active });
    },
    async updateField(itemId, fields) {
      const res = await this.api('PATCH', `/api/items/${itemId}`, fields);
      if (!res.ok) this.toast('error', res.error);
      await this.loadState();
      if (res.ok) this.flashSaved();
    },
    async syncItem(item) {
      this.syncingId = item.id;
      const res = await this.api('POST', `/api/items/${item.id}/sync?headless=false`);
      this.syncingId = null;
      if (!res.ok) {
        this.toast('error', res.error);
      } else {
        this.flashSaved();
        if (res.data.price_changed) {
          this.toast('ok', this.t('toasts.price_changed', { old: this.yen(res.data.previous_price_jpy), new: this.yen(res.data.price_jpy) }));
        } else if (!res.data.warnings.length) {
          this.toast('ok', this.t('toasts.synced'));
        }
        this.showWarnings('toasts.synced_warn', res.data.warnings);
      }
      await this.loadState();
    },
    async deleteItem(item) {
      if (!window.confirm(this.t('card.confirm_remove', { name: item.display_name }))) return;
      const res = await this.api('DELETE', `/api/items/${item.id}`);
      if (!res.ok) this.toast('error', res.error);
      await this.loadState();
    },

    // =============================================================== notifications
    todayKey() {
      const d = new Date();
      return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
    },
    checkNotifications() {
      if (!this.state.settings.notifications || !('Notification' in window) || Notification.permission !== 'granted') return;
      for (const r of this.state.reminders) {
        const key = `fpi-notified:${r.id}:${r.payment_deadline}:${this.todayKey()}`;
        try {
          if (localStorage.getItem(key)) continue;
          new Notification(this.t('reminders.notify_title', { name: r.name }), { body: this.reminderText(r) });
          localStorage.setItem(key, '1');
        } catch (e) { /* notifications or storage unavailable: the banner still shows */ }
      }
    },

    // =============================================================== settings
    async openSettings() {
      const s = this.state.settings;
      this.draft = {
        language: s.language,
        currencies: [s.currencies[0] || '', s.currencies[1] || '', s.currencies[2] || ''],
        default_ordered_by: s.default_ordered_by,
        reminder_days: s.reminder_days,
        notifications: s.notifications,
      };
      this.settingsOpen = true;
      if (!this.currencyOptions.length) {
        const res = await this.api('GET', '/api/currencies');
        if (res.ok) this.currencyOptions = res.data;
      }
      this.$nextTick(() => { const el = document.getElementById('settings-first'); if (el) el.focus(); });
    },
    async onNotificationsToggle() {
      if (!this.draft.notifications) return;
      if (!('Notification' in window)) {
        this.draft.notifications = false;
        this.toast('warn', this.t('settings.notifications_denied'));
        return;
      }
      const permission = Notification.permission === 'default' ? await Notification.requestPermission() : Notification.permission;
      if (permission !== 'granted') {
        this.draft.notifications = false;
        this.toast('warn', this.t('settings.notifications_denied'));
      }
    },
    async saveSettings() {
      const chosen = [];
      for (const c of this.draft.currencies) if (c && !chosen.includes(c)) chosen.push(c);
      const languageChanged = this.draft.language !== this.state.settings.language;
      const res = await this.api('PUT', '/api/settings', {
        language: this.draft.language,
        currencies: chosen,
        default_ordered_by: this.draft.default_ordered_by,
        reminder_days: Number(this.draft.reminder_days),
        notifications: !!this.draft.notifications,
      });
      if (!res.ok) {
        this.toast('error', res.error);
        return;
      }
      if (languageChanged) {
        window.location.reload();
        return;
      }
      this.settingsOpen = false;
      this.newOrderedBy = res.data.default_ordered_by;
      await this.loadState();
      this.toast('ok', this.t('settings.saved'));
    },
    async setLanguage(lang) {
      if (lang === this.state.settings.language) return;
      const res = await this.api('PUT', '/api/settings', { language: lang });
      if (res.ok) window.location.reload();
      else this.toast('error', res.error);
    },
    closeModals() {
      this.settingsOpen = false;
      this.historyOpen = false;
    },

    // =============================================================== price history chart
    async openHistory(item) {
      const res = await this.api('GET', `/api/items/${item.id}/history`);
      if (!res.ok) {
        this.toast('error', res.error);
        return;
      }
      this.history = res.data;
      this.historyCurrency = 'JPY';
      this.historyOpen = true;
      this.$nextTick(() => { const el = document.getElementById('history-close'); if (el) el.focus(); });
    },
    historyRate() {
      if (this.historyCurrency === 'JPY') return 1;
      const rate = this.state.fx.rates[this.historyCurrency];
      return rate === null || rate === undefined ? 0 : rate;
    },
    historyHasData() {
      return !!(this.history && this.history.points.length);
    },
    historyIsFlat() {
      return this.historyHasData() && this.history.points.length === 1;
    },
    historySummary() {
      if (!this.historyHasData()) return null;
      const pts = this.history.points;
      const first = pts[0].price_jpy;
      const last = this.history.current_price_jpy;
      return { first, last, delta: last - first, changes: pts.length - 1 };
    },
    niceStep(raw) {
      const exp = Math.floor(Math.log10(raw));
      const fraction = raw / Math.pow(10, exp);
      const nice = fraction <= 1 ? 1 : fraction <= 2 ? 2 : fraction <= 5 ? 5 : 10;
      return nice * Math.pow(10, exp);
    },
    chartSvg() {
      if (!this.historyHasData()) return '';
      const rate = this.historyRate();
      if (!rate) return '';
      const W = 640, H = 260, L = 72, R = 18, T = 18, B = 38;
      const pts = this.history.points.map((p) => ({ x: Date.parse(p.at), v: p.price_jpy * rate, at: p.at }));
      const now = Date.now();
      let x0 = pts[0].x;
      let x1 = Math.max(now, pts[pts.length - 1].x);
      if (x1 - x0 < 86400000) x1 = x0 + 86400000;
      let lo = Math.min(...pts.map((p) => p.v));
      let hi = Math.max(...pts.map((p) => p.v));
      if (hi === lo) { const m = Math.abs(hi) || 1; lo = hi - m * 0.05; hi += m * 0.05; }
      const pad = (hi - lo) * 0.1;
      const step = this.niceStep((hi - lo + 2 * pad) / 4);
      lo = Math.floor((lo - pad) / step) * step;
      hi = Math.ceil((hi + pad) / step) * step;
      const sx = (x) => L + ((x - x0) / (x1 - x0)) * (W - L - R);
      const sy = (v) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
      const cur = this.historyCurrency;

      let grid = '';
      for (let v = lo; v <= hi + step / 1000; v += step) {
        const y = sy(v);
        grid += `<line x1="${L}" x2="${W - R}" y1="${y.toFixed(1)}" y2="${y.toFixed(1)}" class="stroke-slate-800"/>`
          + `<text x="${L - 8}" y="${(y + 4).toFixed(1)}" text-anchor="end" class="fill-slate-400" font-size="11">${this.money(v, cur)}</text>`;
      }
      let ticks = '';
      for (let i = 0; i <= 3; i++) {
        const x = x0 + ((x1 - x0) * i) / 3;
        const label = new Intl.DateTimeFormat(LOCALE, { month: 'short', day: 'numeric', year: x1 - x0 > 300 * 86400000 ? '2-digit' : undefined }).format(new Date(x));
        ticks += `<text x="${sx(x).toFixed(1)}" y="${H - 12}" text-anchor="${i === 0 ? 'start' : i === 3 ? 'end' : 'middle'}" class="fill-slate-400" font-size="11">${label}</text>`;
      }
      let d = `M ${sx(pts[0].x).toFixed(1)} ${sy(pts[0].v).toFixed(1)}`;
      for (let i = 1; i < pts.length; i++) {
        d += ` H ${sx(pts[i].x).toFixed(1)} V ${sy(pts[i].v).toFixed(1)}`;
      }
      d += ` H ${sx(x1).toFixed(1)}`;
      const dots = pts.map((p) => {
        const tip = `${this.money(p.v, cur)} · ${this.fmtDateTime(p.at)}`;
        return `<circle cx="${sx(p.x).toFixed(1)}" cy="${sy(p.v).toFixed(1)}" r="5" class="fill-indigo-400 stroke-slate-900" stroke-width="2"><title>${tip}</title></circle>`;
      }).join('');
      return `<svg viewBox="0 0 ${W} ${H}" class="w-full h-auto" role="img" aria-label="${this.t('history.aria')}">`
        + grid + ticks
        + `<path d="${d}" fill="none" class="stroke-indigo-400" stroke-width="2.5" stroke-linejoin="round"/>`
        + dots + '</svg>';
    },
  };
}
