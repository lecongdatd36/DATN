(() => {
  const root = document.querySelector('[data-bank-result]');
  if (!root) return;
  let busy = false;
  async function refresh() {
    if (busy || document.hidden || ['PAID', 'REVIEW'].includes(root.dataset.status)) return;
    busy = true;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 10000);
    try {
      const response = await fetch(root.dataset.stateUrl, {credentials: 'same-origin', cache: 'no-store', signal: controller.signal});
      if (!response.ok) throw new Error('Unavailable');
      const state = await response.json();
      root.dataset.status = state.status;
      root.querySelector('[data-bank-status]').textContent = state.status_label;
      const notice = root.querySelector('[data-bank-message]');
      notice.textContent = state.message;
      notice.classList.toggle('or-ok', state.paid === true);
      root.querySelector('[data-bank-qr]').hidden = state.expired || state.status !== 'PENDING';
      root.querySelector('[data-bank-network]').hidden = true;
      if (state.paid && state.return_url) {
        const target = new URL(state.return_url, location.origin);
        if (target.origin === location.origin) {
          const link = root.querySelector('[data-bank-return]');
          link.href = target.href;
          link.hidden = false;
        }
      }
    } catch (_) { root.querySelector('[data-bank-network]').hidden = false; }
    finally { clearTimeout(timer);busy = false; }
  }
  setInterval(refresh, 3000);
  document.addEventListener('visibilitychange', refresh);
  refresh();
})();
