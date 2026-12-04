// Motion helpers: animation only, no data or layout changes.
const reduced = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

// Count a number element up/down to its new value.
const counters = new WeakMap();
export function setCount(el, value) {
  if (!el) return;
  const target = Number(value) || 0;
  const from = Number(el.textContent) || 0;
  cancelAnimationFrame(counters.get(el));
  if (reduced() || from === target) { el.textContent = target; return; }
  const start = performance.now();
  const dur = 700;
  el.classList.remove('counting');
  void el.offsetWidth;
  el.classList.add('counting');
  const step = (now) => {
    const p = Math.min((now - start) / dur, 1);
    el.textContent = Math.round(from + (target - from) * (1 - Math.pow(1 - p, 3)));
    if (p < 1) counters.set(el, requestAnimationFrame(step));
  };
  counters.set(el, requestAnimationFrame(step));
}

// Stagger the first render of a list, and flash genuinely new rows at the top later.
const seen = new Map();
export function animateRows(container, key, itemSelector, idAttr) {
  if (!container || reduced()) return;
  const rows = [...container.querySelectorAll(itemSelector)];
  if (!rows.length) return;
  const known = seen.get(key);
  if (!known) {
    rows.slice(0, 12).forEach((row, i) => { row.style.setProperty('--i', i); row.classList.add('row-enter'); });
    seen.set(key, new Set(rows.map(r => r.getAttribute(idAttr))));
    return;
  }
  rows.forEach((row, i) => {
    const id = row.getAttribute(idAttr);
    if (!known.has(id) && i < 3) row.classList.add('row-new');
    known.add(id);
  });
}
// Forget what was seen (e.g. when switching hotel) so the next render staggers in again.
export function resetRowMotion(key) { seen.delete(key); }
