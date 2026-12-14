/*
 * TH / EN language switch for the dashboard.
 *
 * The page is authored in Thai. In English mode this layer translates what is on screen
 * from the dictionary in i18n-en.js (globalThis.LHS_I18N_EN), and restores the original
 * Thai when switching back. It covers static markup, everything rendered later by the
 * app (MutationObserver), common attributes, canvas text (charts) and alert/confirm.
 *
 * Dictionary keys are normalised Thai text: whitespace collapsed and every number
 * replaced by {0}, {1}, ... so "เหลือ 12 ราย" matches the key "เหลือ {0} ราย".
 * Text with no exact entry is translated piece by piece (longest known phrases first,
 * only on Thai word boundaries); unknown Thai (e.g. person names) is left as is.
 */
(() => {
  'use strict';
  const STORE_KEY = 'lhs-lang';
  const THAI = /[฀-๿]/;
  const NUM = /\d+(?:[.,:]\d+)*/g;
  const ATTRS = ['title', 'placeholder', 'aria-label', 'alt', 'label'];
  const SKIP_TAGS = new Set(['SCRIPT', 'STYLE', 'TEXTAREA', 'NOSCRIPT', 'CODE', 'PRE']);
  const raw = globalThis.LHS_I18N_EN || {};

  let lang = 'th';
  try { lang = localStorage.getItem(STORE_KEY) === 'en' ? 'en' : 'th'; } catch (e) { /* storage blocked */ }

  // ---------- dictionary ----------
  // generic form: every {n} -> {#}; value keeps the key's own {0..k} numbering
  const exact = new Map();
  for (const [k, v] of Object.entries(raw)) {
    const g = k.replace(/\{\d+\}/g, '{#}');
    if (v && !/[{}]/.test(g.replace(/\{#\}/g, ''))) exact.set(g, v);   // ignore keys with stray braces
  }
  let partialRe = null;
  function partial() {
    if (partialRe) return partialRe;
    const keys = [...exact.keys()].filter(k => (k.match(/[฀-๿]/g) || []).length >= 2)
      .sort((a, b) => b.length - a.length)
      .map(k => k.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
    partialRe = keys.length
      ? new RegExp(`(?<![\\u0E01-\\u0E4E])(?:${keys.join('|')})(?![\\u0E01-\\u0E4E])`, 'g')
      : /$^/g;
    return partialRe;
  }

  // ---------- dates formatted by the browser in Thai (th-TH) ----------
  const MONTHS_EN = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  const MONTHS_SHORT = ['ม.ค.', 'ก.พ.', 'มี.ค.', 'เม.ย.', 'พ.ค.', 'มิ.ย.', 'ก.ค.', 'ส.ค.', 'ก.ย.', 'ต.ค.', 'พ.ย.', 'ธ.ค.'];
  const MONTHS_FULL = ['มกราคม', 'กุมภาพันธ์', 'มีนาคม', 'เมษายน', 'พฤษภาคม', 'มิถุนายน', 'กรกฎาคม', 'สิงหาคม', 'กันยายน', 'ตุลาคม', 'พฤศจิกายน', 'ธันวาคม'];
  const WEEKDAYS = { 'อา.': 'Sun', 'จ.': 'Mon', 'อ.': 'Tue', 'พ.': 'Wed', 'พฤ.': 'Thu', 'ศ.': 'Fri', 'ส.': 'Sat',
    'วันอาทิตย์': 'Sunday', 'วันจันทร์': 'Monday', 'วันอังคาร': 'Tuesday', 'วันพุธ': 'Wednesday', 'วันพฤหัสบดี': 'Thursday', 'วันศุกร์': 'Friday', 'วันเสาร์': 'Saturday' };
  const esc = s => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const monthIndex = new Map([...MONTHS_SHORT.map((m, i) => [m, i]), ...MONTHS_FULL.map((m, i) => [m, i])]);
  const DATE_RE = new RegExp(`(?<![\\u0E01-\\u0E4E])(${[...monthIndex.keys()].sort((a, b) => b.length - a.length).map(esc).join('|')})(?:\\s*(?:พ\\.ศ\\.\\s*)?(2[5-6]\\d\\d))?(?![\\u0E01-\\u0E4E])`, 'g');
  const BE_RE = /พ\.ศ\.\s*(2[5-6]\d\d)/g;
  function dates(text) {
    if (WEEKDAYS[text.trim()]) return text.replace(text.trim(), WEEKDAYS[text.trim()]);
    return text
      .replace(/(\d{1,2}[:.]\d{2})\s*น\.(?![\u0E01-\u0E4E])/g, '$1')   // "10:45 น." -> "10:45"
      .replace(DATE_RE, (m, mon, be) => MONTHS_EN[monthIndex.get(mon)] + (be ? ' ' + (Number(be) - 543) : ''))
      .replace(BE_RE, (m, be) => String(Number(be) - 543));
  }

  const cache = new Map();
  function translate(text) {
    if (typeof text !== 'string' || !THAI.test(text)) return text;
    if (cache.has(text)) return cache.get(text);
    const original = text;
    const toGeneric = (s, vals) => s.replace(/\s+/g, ' ').trim().replace(NUM, m => { vals.push(m); return '{#}'; });
    // exact dictionary entries win; otherwise convert Thai dates first, then look up again
    if (!exact.has(toGeneric(text, []))) {
      text = dates(text);
      if (!THAI.test(text)) { cache.set(original, text); return text; }
    }
    const lead = text.match(/^\s*/)[0], trail = text.match(/\s*$/)[0];
    const vals = [];
    const generic = toGeneric(text, vals);
    const fill = (tpl, start) => tpl.replace(/\{(\d+)\}/g, (m, i) => vals[start + Number(i)] ?? m);
    let out;
    if (exact.has(generic)) {
      out = fill(exact.get(generic), 0);
    } else {
      let last = 0, used = 0, buf = '';
      const putBack = s => s.replace(/\{#\}/g, () => vals[used++] ?? '');
      const re = partial(); re.lastIndex = 0;
      let m;
      while ((m = re.exec(generic))) {
        buf += putBack(generic.slice(last, m.index));
        const start = used;
        used += (m[0].match(/\{#\}/g) || []).length;
        buf += fill(exact.get(m[0]), start);
        last = m.index + m[0].length;
      }
      out = buf + putBack(generic.slice(last));
    }
    out = lead + out + trail;
    if (cache.size > 20000) cache.clear();
    cache.set(original, out);
    return out;
  }

  // ---------- DOM ----------
  const textRec = new WeakMap();   // Text -> { th, en }
  const attrRec = new WeakMap();   // Element -> Map(attr -> { th, en })
  const skipped = el => {
    for (let e = el; e && e.nodeType === 1; e = e.parentElement) {
      if (SKIP_TAGS.has(e.tagName) || e.hasAttribute('data-no-i18n') || e.isContentEditable) return true;
    }
    return false;
  };

  function doText(node) {
    const d = node.data;
    let rec = textRec.get(node);
    if (!rec || (d !== rec.en && d !== rec.th)) rec = { th: d, en: null };   // new or changed by the app
    if (lang === 'en') {
      if (rec.en === null) rec.en = THAI.test(rec.th) && !skipped(node.parentElement) ? translate(rec.th) : rec.th;
      textRec.set(node, rec);
      if (node.data !== rec.en) node.data = rec.en;
    } else {
      textRec.set(node, rec);
      if (node.data !== rec.th) node.data = rec.th;
    }
  }

  function doAttrs(el) {
    let recs = attrRec.get(el);
    for (const a of ATTRS) {
      if (!el.hasAttribute(a)) continue;
      const v = el.getAttribute(a);
      let rec = recs && recs.get(a);
      if (!rec || (v !== rec.en && v !== rec.th)) {
        if (!THAI.test(v)) continue;
        rec = { th: v, en: null };
        if (!recs) { recs = new Map(); attrRec.set(el, recs); }
        recs.set(a, rec);
      }
      const want = lang === 'en' ? (rec.en ??= translate(rec.th)) : rec.th;
      if (v !== want) el.setAttribute(a, want);
    }
  }

  function walk(root) {
    if (!root) return;
    if (root.nodeType === 3) { doText(root); return; }
    if (root.nodeType !== 1 && root.nodeType !== 9 && root.nodeType !== 11) return;
    if (root.nodeType === 1) { if (skipped(root)) return; doAttrs(root); }
    const tw = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, {
      // FILTER_REJECT skips the whole subtree
      acceptNode: n => n.nodeType === 1 && (SKIP_TAGS.has(n.tagName) || n.hasAttribute('data-no-i18n') || n.isContentEditable)
        ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT,
    });
    for (let n = tw.nextNode(); n; n = tw.nextNode()) {
      if (n.nodeType === 3) {
        if (THAI.test(n.data) || textRec.has(n)) doText(n);
      } else {
        doAttrs(n);
      }
    }
  }

  let titleTh = null;
  function doTitle() {
    if (titleTh === null || (document.title !== translate(titleTh) && document.title !== titleTh)) titleTh = document.title;
    document.title = lang === 'en' ? translate(titleTh) : titleTh;
  }

  const observer = new MutationObserver(muts => {
    if (lang !== 'en') return;
    for (const m of muts) {
      if (m.type === 'characterData') doText(m.target);
      else if (m.type === 'attributes') { if (!skipped(m.target)) doAttrs(m.target); }
      else m.addedNodes.forEach(walk);
    }
  });

  // ---------- canvas, dialogs ----------
  const C2D = globalThis.CanvasRenderingContext2D && CanvasRenderingContext2D.prototype;
  if (C2D) {
    for (const fn of ['fillText', 'strokeText', 'measureText']) {
      const orig = C2D[fn];
      C2D[fn] = function (text, ...rest) {
        return orig.call(this, lang === 'en' ? translate(String(text)) : text, ...rest);
      };
    }
  }
  for (const fn of ['alert', 'confirm', 'prompt']) {
    const orig = globalThis[fn];
    if (typeof orig === 'function') globalThis[fn] = function (msg, ...rest) {
      return orig.call(this, lang === 'en' ? translate(String(msg ?? '')) : msg, ...rest);
    };
  }

  function redrawCharts() {
    const Chart = globalThis.Chart;
    if (Chart && Chart.instances) Object.values(Chart.instances).forEach(c => { try { c.update('none'); } catch (e) { /* ignore */ } });
    window.dispatchEvent(new Event('resize'));
  }

  // ---------- toggle ----------
  function renderToggles() {
    document.querySelectorAll('[data-lang-toggle]').forEach(host => {
      host.setAttribute('data-no-i18n', '');
      if (!host.firstElementChild) {
        // One switch: a click (or Space/Enter) anywhere on it flips TH <-> EN.
        host.innerHTML = `<button type="button" role="switch" aria-label="Language / ภาษา: English"
          class="lhs-lang-toggle inline-flex items-center bg-white border border-gray-200 rounded-xl p-0.5 shadow-2xs text-xs font-bold cursor-pointer hover:border-gray-300 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#266BFF]">
          <span data-lang="th" class="px-2.5 py-1 rounded-lg transition-colors" aria-hidden="true">TH</span>
          <span data-lang="en" class="px-2.5 py-1 rounded-lg transition-colors" aria-hidden="true">EN</span></button>`;
        host.querySelector('.lhs-lang-toggle').addEventListener('click', () => setLang(lang === 'en' ? 'th' : 'en'));
      }
      const sw = host.querySelector('.lhs-lang-toggle');
      sw.setAttribute('aria-checked', String(lang === 'en'));
      sw.title = lang === 'en' ? 'เปลี่ยนเป็นภาษาไทย' : 'Switch to English';
      host.querySelectorAll('span[data-lang]').forEach(s => {
        const on = s.dataset.lang === lang;
        s.classList.toggle('bg-[#0F3575]', on);
        s.classList.toggle('text-white', on);
        s.classList.toggle('text-gray-500', !on);
      });
    });
  }

  function setLang(next) {
    next = next === 'en' ? 'en' : 'th';
    if (next === lang) { renderToggles(); return; }
    lang = next;
    try { localStorage.setItem(STORE_KEY, lang); } catch (e) { /* storage blocked */ }
    document.documentElement.lang = lang;
    walk(document.body);
    doTitle();
    renderToggles();
    redrawCharts();
    window.dispatchEvent(new CustomEvent('lhs:language', { detail: { lang } }));
  }

  function start() {
    renderToggles();
    observer.observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTRS });
    if (lang === 'en') {
      document.documentElement.lang = 'en';
      walk(document.body);
      doTitle();
      redrawCharts();
    }
  }

  globalThis.LhsI18n = Object.freeze({ t: s => (lang === 'en' ? translate(s) : s), get lang() { return lang; }, setLang });
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start, { once: true });
  else start();
})();
