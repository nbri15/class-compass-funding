document.addEventListener('click', function (e) {
  const btn = e.target.closest('.js-copy');
  if (btn) {
    const el = document.getElementById(btn.dataset.target);
    if (!el) return;
    navigator.clipboard.writeText(el.value || el.textContent).then(function () {
      const old = btn.textContent; btn.textContent = 'Copied'; setTimeout(function () { btn.textContent = old; }, 1500);
    }, function () { el.select(); document.execCommand('copy'); });
  }
  const confirmBtn = e.target.closest('[data-confirm]');
  if (confirmBtn && !window.confirm(confirmBtn.dataset.confirm)) { e.preventDefault(); }
});
document.addEventListener('click', function (e) {
  const add = e.target.closest('.js-add-row');
  if (!add) return;
  const tpl = document.getElementById(add.dataset.template);
  const tbody = document.getElementById(add.dataset.target);
  if (tpl && tbody) { tbody.insertAdjacentHTML('beforeend', tpl.innerHTML.replaceAll('__IDX__', tbody.children.length)); }
});
document.addEventListener('change', function (e) {
  if (!e.target.matches('.js-tick-all')) return;
  document.querySelectorAll('.js-tick').forEach(function (b) { b.checked = e.target.checked; });
});
