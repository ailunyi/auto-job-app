// capture_review.js
//
// Pass this ENTIRE function (from "() =>" to the final "}") as the `function` argument
// of your browser tool's evaluate-script call (chrome-devtools MCP: evaluate_script) on
// the final page of the application: the Review step on Workday, or the filled form on
// Greenhouse / Lever / Oracle / SuccessFactors.
//
// It inserts a block at the top of the page listing every form control as
// "LABEL: VALUE", between __REVIEW_DUMP_BEGIN__ and __REVIEW_DUMP_END__ markers. Then
// save a page snapshot to <run_id>_review.txt (chrome-devtools: take_snapshot with
// filePath). The BROWSER writes that file, so the validator sees the page's real values,
// not what the agent believes it typed.
//
// Safe to run repeatedly. It never changes any field.
() => {
  const q = (s, r = document) => Array.from(r.querySelectorAll(s));
  const txt = e => (e && (e.innerText || e.textContent) || '').replace(/\s+/g, ' ').trim();
  const labelFor = el => {
    const tries = [];
    try {
      if (el.id) { const l = document.querySelector('label[for="' + CSS.escape(el.id) + '"]'); if (l) tries.push(txt(l)); }
      const lb = el.getAttribute('aria-labelledby');
      if (lb) tries.push(lb.split(/\s+/).map(i => txt(document.getElementById(i))).filter(Boolean).join(' '));
      if (el.getAttribute('aria-label')) tries.push(el.getAttribute('aria-label'));
      const anc = el.closest('label'); if (anc) tries.push(txt(anc).replace(txt(el), '').trim());
      const wrap = el.closest('fieldset,[data-automation-id],[data-testid],.field,.form-group,.application-question,li,div');
      if (wrap) { const lg = wrap.querySelector('legend,label,[data-automation-id*="abel"],[id$="-label"],[class*="label"]'); if (lg) tries.push(txt(lg)); }
      if (el.placeholder) tries.push(el.placeholder);
      if (el.getAttribute('data-automation-id')) tries.push(el.getAttribute('data-automation-id'));
    } catch (e) {}
    tries.push(el.name || el.id || el.tagName.toLowerCase());
    return (tries.find(t => t && t.length > 0) || '?').slice(0, 120);
  };
  const lines = ['__REVIEW_DUMP_BEGIN__', 'URL: ' + location.href, 'TITLE: ' + document.title,
                 'CAPTURED_AT: ' + new Date().toISOString()];
  const seen = new Set();
  const sel = 'input,select,textarea,[role="combobox"],[role="listbox"],[role="radio"],[role="checkbox"],[role="switch"],[role="spinbutton"]';
  for (const el of q(sel)) {
    try {
      if (seen.has(el)) continue; seen.add(el);
      const tag = el.tagName.toLowerCase();
      const type = (el.type || el.getAttribute('role') || tag).toLowerCase();
      if (type === 'hidden' || type === 'password' || type === 'submit' || type === 'button') continue;
      let val = '';
      if (tag === 'select') val = Array.from(el.selectedOptions || []).map(o => txt(o)).join(' | ');
      else if (type === 'file') val = Array.from(el.files || []).map(f => f.name).join(' | ');
      else if (type === 'checkbox' || type === 'radio' || type === 'switch') {
        const on = el.checked || el.getAttribute('aria-checked') === 'true';
        if (!on) continue;
        val = '[checked] ' + (txt(el.closest('label')) || el.value || '');
      }
      else if (tag === 'input' || tag === 'textarea') val = el.value;
      else val = el.getAttribute('aria-valuetext') || el.value || txt(el);
      const inv = el.getAttribute('aria-invalid') === 'true' ? ' [aria-invalid]' : '';
      let lab = labelFor(el);
      const req = (el.required || el.getAttribute('aria-required') === 'true') && !/\*\s*$/.test(lab) ? ' *' : '';
      if (type === 'file') lab += ' [file]';
      if (type === 'checkbox' || type === 'radio' || type === 'switch') {
        const grp = el.closest('fieldset,[role="radiogroup"],[role="group"]');
        const lg = grp && (grp.querySelector('legend,[id$="-label"],[data-automation-id*="abel"]') || null);
        const glab = lg ? txt(lg) : (grp && (grp.getAttribute('aria-label') || '')) || '';
        if (glab) lab = glab.slice(0, 120);
      }
      lines.push(lab + req + ': ' + String(val == null ? '' : val).replace(/\s+/g, ' ').trim() + inv);
    } catch (e) { lines.push('?: (capture error ' + e.message + ')'); }
  }
  lines.push('__REVIEW_DUMP_END__');
  let box = document.getElementById('__review_dump');
  if (box) box.remove();
  box = document.createElement('div'); box.id = '__review_dump';
  box.setAttribute('style', 'font:12px monospace;background:#ffffe0;border:2px solid #c90;padding:6px;');
  for (const l of lines) { const p = document.createElement('p'); p.textContent = l; p.style.margin = '0'; box.appendChild(p); }
  document.body.insertBefore(box, document.body.firstChild);
  return lines.length + ' lines captured; now save a page snapshot to <run_id>_review.txt';
}
