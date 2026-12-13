// Cached pages start with just the notice link. Recheck when a tab resumes.
(() => {
  const items = document.querySelectorAll(".participation[data-expires]");
  let timer;
  function refresh() {
    clearTimeout(timer);
    const now = Date.now();
    let next = Infinity;
    for (const item of items) {
      const remaining = Date.parse(item.dataset.expires) - now;
      item.hidden = !(remaining > 0);
      if (!item.hidden) next = Math.min(next, remaining);
    }
    // Browser timeouts overflow for delays longer than about 25 days.
    if (next < Infinity) timer = setTimeout(refresh, Math.min(next, 2147483647));
  }
  window.addEventListener("pageshow", refresh);
  document.addEventListener("visibilitychange", refresh);
  refresh();
})();
