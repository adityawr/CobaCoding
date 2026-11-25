/* Tampilan login saja: tidak mengganti form, handler React, atau nilai password. */
(() => {
    'use strict';
    if (window.__cacmLoginTheme) return;
    window.__cacmLoginTheme = true;
    const cfg = window.CACM_LOGIN_CONFIG || {};
    const style = document.createElement('style');
    style.id = 'cacm-login-style';
    style.textContent = `
    body.cacm-login-active {
        margin: 0;
        min-height: 100vh;
        overflow-x: hidden;
        background: #150b25;
        color: #8d79d7;
        font-family:
            Inter,
            Poppins,
            Roboto,
            "Segoe UI",
            Arial,
            sans-serif;
    }

    body.cacm-login-active::before {
    content: "";
    position: fixed;
    inset: 0;
    z-index: 0;

    background-image:
    url("/cacm-assets/bg-2.jpg") !important;

    background-repeat: no-repeat;
    background-position: center center;
    background-size: cover;

    filter:
        brightness(1.12)
        contrast(1.08)
        saturate(1.08);

    transform: scale(1.002);
    pointer-events: none;
}

    body.cacm-login-active::after {
    content: "";
    position: fixed;
    inset: 0;
    z-index: 0;

    background:
        linear-gradient(
            180deg,
            rgba(12, 6, 24, 0.08),
            rgba(10, 7, 25, 0.18)
        );

    pointer-events: none;
    }

    body.cacm-login-active #root {
        position: relative;
        z-index: 1;
        min-height: 100vh;
    }

    body.cacm-login-active .cacm-login-form-host {
        position: relative !important;
        box-sizing: border-box !important;

        width: min(430px, calc(100% - 40px)) !important;
        margin: 0 auto !important;
        padding: clamp(70px, 13vh, 118px) 0 48px !important;

        left: auto !important;
        top: auto !important;
        transform: none !important;

        background: transparent !important;
        border: 0 !important;
        box-shadow: none !important;
        text-align: center !important;
    }

    .cacm-login-form-host .cacm-original-heading {
        display: none !important;
    }

    .cacm-login-branding {
        margin-bottom: 52px;
        text-align: center;
    }

    .cacm-login-branding img {
        display: block;
        width: 100px;
        height: 120px;
        max-height: 120px;
        margin: 0 auto 42px;
        object-fit: contain;
        filter: drop-shadow(
            0 14px 24px rgba(0, 0, 0, 0.28)
        );
    }

    .cacm-login-wordmark {
        margin: 0 auto 42px;
        color: #f2a41f;
        font-size: 42px;
        font-weight: 700;
        letter-spacing: 4px;
    }

    .cacm-login-branding h2 {
        margin: 0;
        color: #7f6ac7;
        font-size: 20px;
        font-weight: 500;
        line-height: 1.5;
        letter-spacing: 0.1px;
    }

    .cacm-login-form-host form {
        width: 100% !important;
        text-align: left;
    }

    .cacm-login-form-host
    input:not([type="hidden"]):not([type="checkbox"]) {
        box-sizing: border-box !important;
        width: 100% !important;
        height: 55px !important;

        margin: 0 0 18px !important;
        padding: 15px 20px !important;

        border: 1px solid rgba(142, 97, 220, 0.08) !important;
        border-radius: 30px !important;

        background: rgba(45, 20, 80, 0.82) !important;
        color: #eee8ff !important;

        box-shadow:
            inset 0 1px 0 rgba(255, 255, 255, 0.025),
            0 8px 22px rgba(5, 2, 13, 0.08) !important;

        font: inherit;
        font-size: 14px;
        caret-color: #bf41ff;
        transition:
            border-color 160ms ease,
            background 160ms ease,
            box-shadow 160ms ease;
    }

    .cacm-login-form-host input::placeholder {
        color: #7860bd !important;
        opacity: 1;
    }

    .cacm-login-form-host
    input:not([type="hidden"]):not([type="checkbox"]):hover {
        background: rgba(52, 23, 91, 0.9) !important;
    }

    .cacm-login-form-host
    input:not([type="hidden"]):not([type="checkbox"]):focus {
        border-color: rgba(178, 64, 255, 0.68) !important;
        outline: none !important;
        background: rgba(53, 23, 92, 0.94) !important;
        box-shadow:
            0 0 0 3px rgba(168, 44, 255, 0.12),
            0 10px 25px rgba(0, 0, 0, 0.14) !important;
    }

    .cacm-login-form-host form button[type="submit"] {
        display: block;
        min-width: 148px;
        min-height: 54px;

        margin: 40px auto 0 !important;
        padding: 13px 36px !important;

        border: 1px solid rgba(197, 75, 255, 0.76) !important;
        border-radius: 30px !important;

        background:
            linear-gradient(
                135deg,
                #8f16f4,
                #b014f4
            ) !important;

        color: #ffffff !important;
        font: inherit;
        font-size: 14px;
        font-weight: 600;

        box-shadow:
            0 10px 28px rgba(151, 20, 243, 0.31) !important;

        cursor: pointer;
        transition:
            transform 150ms ease,
            box-shadow 150ms ease,
            filter 150ms ease;
    }

    .cacm-login-form-host form button[type="submit"]:hover {
        filter: brightness(1.09);
        transform: translateY(-1px);
        box-shadow:
            0 13px 32px rgba(151, 20, 243, 0.4) !important;
    }

    .cacm-login-form-host form button[type="submit"]:active {
        transform: translateY(0);
    }

    .cacm-login-form-host form button:disabled {
        opacity: 0.6;
        cursor: wait;
        transform: none;
    }

    .cacm-login-entra {
        margin-top: 28px;
    }

    .cacm-login-entra[hidden] {
        display: none !important;
    }

    .cacm-login-entra p {
        color: #806caa;
        font-size: 12px;
        line-height: 1.6;
    }

    .cacm-login-entra button {
        padding: 13px 22px;
        border: 1px solid rgba(151, 115, 201, 0.35);
        border-radius: 30px;
        background: rgba(40, 21, 67, 0.72);
        color: #b9a7db;
        font: inherit;
        font-size: 13px;
        cursor: pointer;
    }

    body.cacm-login-active a[href="/signup"],
    body.cacm-login-active a[href="/signup/"],
    body.cacm-login-active a[href^="/signup?"] {
        display: none !important;
    }

    @media (max-width: 560px) {
        body.cacm-login-active .cacm-login-form-host {
            width: min(100% - 32px, 430px) !important;
            padding-top: 50px !important;
        }

        .cacm-login-branding {
            margin-bottom: 38px;
        }

        .cacm-login-branding img {
            width: 82px;
            height: 102px;
            margin-bottom: 30px;
        }

        .cacm-login-branding h2 {
            font-size: 17px;
        }
    }

    @media (max-height: 720px) {
        body.cacm-login-active .cacm-login-form-host {
            padding-top: 32px !important;
        }

        .cacm-login-branding {
            margin-bottom: 26px;
        }

        .cacm-login-branding img {
            width: 75px;
            height: 90px;
            margin-bottom: 22px;
        }

        .cacm-login-form-host
        input:not([type="hidden"]):not([type="checkbox"]) {
            height: 50px !important;
            margin-bottom: 13px !important;
        }

        .cacm-login-form-host form button[type="submit"] {
            margin-top: 24px !important;
        }
    }

    @media (prefers-reduced-motion: reduce) {
        .cacm-login-form-host input,
        .cacm-login-form-host button {
            transition: none !important;
        }
    }
`;
    document.head.appendChild(style);

    function localAsset(value) {
        if (!value) return '';
        try {
            const u = new URL(value, location.href);
            return u.origin === location.origin && ['http:', 'https:'].includes(u.protocol) ? u.href : '';
        } catch { return ''; }
    }
    const background = localAsset(cfg.backgroundUrl);
    if (background) {
        const image = new Image();
        image.onload = () => document.body.style.setProperty('--cacm-login-bg', `url(${JSON.stringify(background)})`);
        image.src = background;
    }
    let host = null;
    let savedTitle = null;
    const modifiedInputs = new Map();

    let modifiedSubmitButton = null;
    let originalSubmitLabel = null;


    function reset() {
        document.body.classList.remove('cacm-login-active');
        document.getElementById('cacm-login-branding')?.remove();
        document.getElementById('cacm-login-entra')?.remove();
        host?.classList.remove('cacm-login-form-host');
        host?.querySelectorAll('.cacm-original-heading').forEach(el => el.classList.remove('cacm-original-heading'));
        for (const [el, original] of modifiedInputs) {
            for (const [key, value] of Object.entries(original)) {
                if (value === null) el.removeAttribute(key);
                else el.setAttribute(key, value);
            }
        }
        modifiedInputs.clear();
        if (savedTitle !== null && document.title === (cfg.title || 'CACM | Login')) document.title = savedTitle;
        
        if (modifiedSubmitButton && originalSubmitLabel !== null) {
            modifiedSubmitButton.textContent = originalSubmitLabel;
        }
        
        modifiedSubmitButton = null;
        originalSubmitLabel = null;

        savedTitle = null;
        host = null;
    }

    function apply() {
        if (!/^\/signin\/?$/.test(location.pathname)) { if (host) reset(); return; }
        const password = document.querySelector(
            'input[name=password], input[type=password]'
        );
        const form = password?.closest(
            'form'
        );
        const email = form?.querySelector(
            'input[name=email], input[type=email], input[name=username]'
        );
        const submitButton = form?.querySelector(
            'button[type="submit"]'
        );
        if (!form || !email) { if (host) reset(); return; }
        if (host && host !== form.parentElement) reset();
        host = form.parentElement;
        if (!host) return;
        document.body.classList.add('cacm-login-active');
        host.classList.add('cacm-login-form-host');
        if (savedTitle === null) savedTitle = document.title;
        if (document.title !== (cfg.title || 'CACM | Login')) document.title = cfg.title || 'CACM | Login';
        // Sembunyikan judul langsung di dalam container form saja.
        Array.from(host.children).filter(el => /^H[1-3]$/.test(el.tagName))
            .forEach(el => el.classList.add('cacm-original-heading'));
        for (
            const [el, placeholder, autocomplete] of [[email, cfg.emailPlaceholder || 'Email organisasi', 'username'], 
            [password, cfg.passwordPlaceholder || 'Password', 'current-password']]) {
                if (!modifiedInputs.has(el)) modifiedInputs.set(el, { placeholder: el.getAttribute('placeholder'), autocomplete: el.getAttribute('autocomplete') });
                if (el.placeholder !== placeholder) el.placeholder = placeholder;
                if (el.autocomplete !== autocomplete) el.autocomplete = autocomplete;
            }
        if (submitButton) {
            if (modifiedSubmitButton !== submitButton) {
                modifiedSubmitButton = submitButton;
                originalSubmitLabel = 
                    submitButton.textContent;
            }
            submitButton.textContent =
            cfg.submitLabel || 'Masuk';
        }
        
        if (!document.getElementById('cacm-login-branding')) {
            const brand = document.createElement('section');
            brand.id = 'cacm-login-branding';
            brand.className = 'cacm-login-branding';
            const fallback = document.createElement('div');
            fallback.className = 'cacm-login-wordmark';
            fallback.textContent = cfg.product || 'CACM';
            brand.appendChild(fallback);
            const logo = localAsset(cfg.logoUrl);
            if (logo) {
                const img = document.createElement('img');
                img.alt = cfg.product || 'CACM';
                img.hidden = true;
                img.onload = () => {
                    img.hidden = false;
                    fallback.hidden = true;
                };
                img.src = logo;
                brand.prepend(img);
            }
            const title = document.createElement('h2');
            title.textContent = cfg.description || 'Continuous Audit Continuous Monitoring';
            brand.appendChild(title);
            host.insertBefore(brand, host.firstChild);
        }
        if (!document.getElementById('cacm-login-entra')) {
            const section = document.createElement('section');
            section.id = 'cacm-login-entra';
            section.className = 'cacm-login-entra';
            section.hidden =
                cfg.showEntraSection === false;
            const note = document.createElement('p');
            note.textContent = 'Akses organisasi';
            const button = document.createElement('button');
            button.type = 'button';
            const endpoint = localAsset(cfg.entraLoginPath);
            const enabled = cfg.entraEnabled === true && Boolean(endpoint);
            button.disabled = !enabled;
            button.textContent = enabled ? 'Masuk dengan Microsoft Entra ID' : 'Microsoft Entra ID · Belum aktif';
            if (enabled) button.addEventListener('click', () => location.assign(endpoint));
            section.append(note, button);
            host.appendChild(section);
        }
    }
    let scheduled = false;
    const refresh = () => {
        if (scheduled) return;
        scheduled = true;
        requestAnimationFrame(() => {
            scheduled = false;
            apply();
        });
    };
    new MutationObserver(refresh).observe(document.documentElement, { childList: true, subtree: true });
    // Mencakup navigasi SPA, termasuk pushState tanpa perubahan DOM.
    for (const name of ['pushState', 'replaceState']) {
        const original = history[name];
        history[name] = function (...args) {
            const result = original.apply(this, args);
            refresh();
            return result;
        };
    }
    window.addEventListener('popstate', refresh);
    refresh();
})();