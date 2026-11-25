/* Menyembunyikan panel saat login, termasuk sesudah logout via SPA.
   Ini kontrol tampilan; otorisasi API tetap wajib dilakukan backend. */
(() => {
    'use strict';
    if (window.__cacmAIVisibility) return;
    window.__cacmAIVisibility = true;
    const cfg = window.CACM_LOGIN_CONFIG || {};
    const selectors = cfg.aiPanelSelectors || ['#cacm-ai-extension', '#cacm-ai-panel'];
    const style = document.createElement('style');
    style.id = 'cacm-ai-visibility-style';
    style.textContent = selectors.map(s => `html.cacm-auth-page ${s}`).join(',') + '{display:none!important;visibility:hidden!important;pointer-events:none!important;}';
    document.head.appendChild(style);

    function refresh() {
        const isAuth = /^\/(signin|signup|password-reset|forgot-password|reset-password)(\/|$)/.test(location.pathname) ||
            Boolean(document.querySelector('form input[type=password]'));
        document.documentElement.classList.toggle('cacm-auth-page', isAuth);
    }
    let scheduled = false;

    function schedule() {
        if (scheduled) return;
        scheduled = true;
        requestAnimationFrame(() => {
            scheduled = false;
            refresh();
        });
    }
    new MutationObserver(schedule).observe(document.documentElement, { childList: true, subtree: true });
    for (const name of['pushState', 'replaceState']) {
        const original = history[name];
        history[name] = function(...args) {
            const result = original.apply(this, args);
            refresh();
            return result;
        };
    }
    window.addEventListener('popstate', refresh);
    refresh();
})();