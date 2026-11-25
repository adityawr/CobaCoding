/* Konfigurasi tampilan login. Jangan menaruh credential di sini. */
window.CACM_LOGIN_CONFIG = Object.freeze({
    title: 'CACM | Login',
    product: 'CACM',
    description: 'Continuous Audit Continuous Monitoring',

    logoUrl: '/cacm-assets/logo-0.svg',
    backgroundUrl: '/cacm-assets/bg-2.jpg',

    emailPlaceholder: 'Username',
    passwordPlaceholder: 'Password',
    submitLabel: 'Masuk',

    /* Disembunyikan dahulu agar sesuai desain target. */
    showEntraSection: false,

    /* Baru diaktifkan setelah autentikasi backend Entra tersedia. */
    entraEnabled: false,
    entraLoginPath: '',

    aiPanelSelectors: [
        '#cacm-ai-extension',
        '#cacm-ai-panel'
    ],
});