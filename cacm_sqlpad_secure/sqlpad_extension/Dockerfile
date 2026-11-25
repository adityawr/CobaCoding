FROM sqlpad/sqlpad:7.4.3
USER root
COPY cacm-ai-panel.js /usr/app/public/cacm-ai-panel.js
COPY cacm-login-config.js cacm-login-theme.js cacm-ai-visibility.js /usr/app/public/
COPY assets/ /usr/app/public/cacm-assets/
COPY install-panel.cjs /tmp/install-panel.cjs
RUN node /tmp/install-panel.cjs && rm -f /tmp/install-panel.cjs
