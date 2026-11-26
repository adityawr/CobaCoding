(() => {
    'use strict';

    if (document.getElementById('cacm-ai-extension')) return;

    const host = document.createElement('div');
    host.id = 'cacm-ai-extension';
    host.style.cssText =
        'position:fixed;right:18px;bottom:18px;z-index:10000';

    const root = host.attachShadow({ mode: 'open' });

    root.innerHTML = `
<style>
  :host {
    font: 14px system-ui, sans-serif;
    color: #20304b;
  }

  * {
    box-sizing: border-box;
  }

  button,
  input,
  select,
  textarea {
    font: inherit;
  }

  button {
    cursor: pointer;
    border: 1px solid #b6c7df;
    border-radius: 7px;
    padding: 9px 12px;
    background: white;
    color: #20304b;
  }

  button:disabled {
    opacity: .5;
    cursor: wait;
  }

  #toggle,
  .primary {
    background: #d20f0f;
    color: white;
    border-color: #f4f5f7;
  }

  #toggle {
    box-shadow: 0 3px 15px #0003;
  }

  #panel {
    position: fixed;
    inset: 16px 18px 68px auto;
    width: min(420px, calc(100vw - 36px));
    display: flex;
    flex-direction: column;
    overflow: hidden;
    background: white;
    border: 1px solid #b6c7df;
    border-radius: 12px;
    box-shadow: 0 10px 40px #0003;
  }

  #panel[hidden],
  [hidden] {
    display: none;
  }

  .panel-header, .toolbar, .composer, #settings-view { padding: 12px 16px; }
  .panel-header, .header-actions { display: flex; align-items: center; gap: 6px; }
  .panel-header { justify-content: space-between; border-bottom: 1px solid #e1e7ef; }
  .header-actions button { padding: 6px 8px; }
  #chat-view { display: flex; flex: 1; flex-direction: column; min-height: 0; }
  #chat-view[hidden] { display: none; }
  #settings-view { overflow: auto; }
  .toolbar { max-height: 35%; overflow: auto; }
  .toolbar:has(#scenarioParameters:not([hidden])) { border-bottom: 1px solid #e1e7ef; }
  #details { flex: 1; min-height: 0; overflow: auto; padding: 8px 16px; }
  .composer { border-top: 1px solid #e1e7ef; flex: 0 0 auto; }
  .composer textarea { min-height: 56px; max-height: 110px; }
  .composer .row { margin-top: 6px; }
  .composer .notice { margin-top: 8px; overflow-wrap: anywhere; }
  .chat-turn { margin: 0 0 12px; padding: 10px 12px; border-radius: 10px; background: #f3f6fa; overflow-wrap: anywhere; }
  .chat-turn.user { margin-left: 28px; background: #eaf1fd; }
  .chat-turn.user p { white-space: pre-wrap; }
  .chat-turn.clarification { border-left: 3px solid #ad6916; background: #fff8eb; }
  .chat-turn h3:first-child { margin-top: 0; }
  .response-text h4 { font-size: 13px; margin: 12px 0 4px; }
  .response-text p { white-space: pre-line; }
  .response-text ul, .response-text ol { padding-inline-start: 22px; }
  .response-text li + li { margin-top: 4px; }
  .response-text pre { overflow: auto; }
  .clarification-example { border-top: 1px solid #ead7b8; margin-top: 10px; padding-top: 2px; }

  h2 {
    font-size: 18px;
    margin: 0;
  }

  h3 {
    font-size: 14px;
    margin: 14px 0 6px;
  }

  p {
    font-size: 13px;
    line-height: 1.5;
    margin: 8px 0;
    color: #526783;
  }

  label {
    display: block;
    font-weight: 600;
    font-size: 13px;
    margin: 12px 0 5px;
  }

  select,
  input,
  textarea {
    width: 100%;
    padding: 9px;
    border: 1px solid #c4d0e0;
    border-radius: 6px;
  }

  textarea {
    min-height: 95px;
    resize: vertical;
  }

  .row {
    display: flex;
    gap: 8px;
    margin-top: 12px;
  }

  .notice {
    padding: 10px;
    background: #edf4ff;
    border-radius: 6px;
    font-size: 13px;
    white-space: pre-wrap;
    line-height: 1.5;
  }

  .error {
    background: #fff0f0;
    color: #9d2525;
  }

  .ok {
    background: #eaf6ef;
    color: #175e37;
  }

  ul {
    font-size: 13px;
    line-height: 1.6;
    padding-left: 20px;
  }

  pre {
    max-height: 220px;
    overflow: auto;
    font: 12px/1.5 monospace;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    background: #f3f5f9;
    padding: 10px;
  }

  summary {
    font-size: 13px;
    cursor: pointer;
    margin-top: 12px;
  }

  .tag {
    font-size: 11px;
    letter-spacing: .03em;
    color: #6b7990;
  }

  .divider {
    border-top: 1px solid #e1e7ef;
    margin-top: 12px;
    padding-top: 8px;
  }

  .table-wrap {
    max-height: 240px;
    overflow: auto;
    border: 1px solid #d8e0eb;
    border-radius: 6px;
  }

  table {
    border-collapse: collapse;
    width: 100%;
    font-size: 11px;
  }

  th,
  td {
    border-bottom: 1px solid #e5eaf1;
    padding: 6px;
    text-align: left;
    white-space: nowrap;
  }

  th {
    position: sticky;
    top: 0;
    background: #eef3f9;
  }

  td {
    max-width: 220px;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .security {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 6px;
    font-size: 12px;
  }

  .security span {
    background: #f3f5f9;
    padding: 7px;
    border-radius: 5px;
  }
</style>

<button id="toggle" type="button" aria-controls="panel" aria-expanded="false">
  ✦ CACM SQL Assistant
</button>

<section
  id="panel"
  hidden
  aria-label="Panel CACM SQL Assistant"
>
  <header class="panel-header">
    <h2>CACM Assistant</h2>
    <div class="header-actions">
      <button id="new-chat" type="button">Chat baru</button>
      <button id="settings" type="button" aria-label="Pengaturan" title="Pengaturan" aria-controls="settings-view" aria-expanded="false">⚙</button>
      <button id="close" type="button" aria-label="Sembunyikan" title="Sembunyikan">−</button>
    </div>
  </header>

  <div id="settings-view" hidden>
  <h3>Pengaturan koneksi</h3>

  <label for="gateway">Gateway API</label>
  <input id="gateway" value="/cacm-api" readonly>

  <div class="row">
    <button id="load" type="button">
      Muat skenario dan koneksi
    </button>
  </div>

  <label for="connection">Koneksi SQLite</label>
  <select id="connection">
    <option value="">
      Muat koneksi setelah login SQLPad
    </option>
  </select>
  <p id="settings-status" role="status"></p>
  </div>

  <div id="chat-view">
  <div class="toolbar">
  <label for="samples">Pilih skenario (opsional)</label>
  <select id="samples">
    <option value="">
      Muat daftar skenario terlebih dahulu
    </option>
  </select>

<div
  id="scenarioParameters"
  hidden
>
  <p>
    Parameter skenario
  </p>

  <div id="parameterFields"></div>
</div>
  <p id="autorun-note" hidden>Skenario ini dapat berjalan otomatis setelah editor siap.</p>
  </div>

  <div id="details" role="log" aria-label="Riwayat percakapan"></div>
  <div class="composer">
  <label id="prompt-label" for="prompt">Pesan</label>
  <textarea
    id="prompt"
    placeholder="Tulis pertanyaan analisis…"
  ></textarea>

  <div class="row">
    <button
      id="send"
      class="primary"
      type="button"
      disabled
    >
      Kirim
    </button>

  </div>

  <div
    id="status"
    class="notice"
    role="status"
    aria-live="polite"
  >
    Pilih skenario atau tulis pertanyaan analisis.
  </div>
  </div>
  </div>
</section>`;

    document.body.append(host);

    const $ = id => root.getElementById(id);
    //const LAST = 'cacm-ai-last-v3';
    const LAST = 'cacm-ai-last-v4';
    const LEGACY_LAST = 'cacm-ai-last-v3';

    let scenarios = [];
    let busy = false;
    let changed = false;
    const CHAT = 'cacm-ai-chat-v1';
    let chatSessionId = null;
    let history = [];
    let needsClarification = false;
    let sessionExpired = false;
    let preferredConnectionId = '';

    function persistChat() {
        try {
            sessionStorage.setItem(CHAT, JSON.stringify({
                chatSessionId, history, sessionExpired, preferredConnectionId
            }));
        } catch {
            // Chat tetap bisa dipakai ketika penyimpanan tab tidak tersedia.
        }
    }

    try {
    sessionStorage.removeItem(LEGACY_LAST);
    } catch {}

    function message(text, kind = '') {
        $('status').textContent = text;
        $('status').className = 'notice ' + kind;
    }

    function gateway() {
        const localHosts = new Set([
            '127.0.0.1',
            'localhost'
        ]);

        return localHosts.has(location.hostname)
            ? 'http://127.0.0.1:8000'
            : '/cacm-api';
    }

    $('gateway').value = gateway();

    function sleep(milliseconds) {
        return new Promise(resolve =>
            setTimeout(resolve, milliseconds)
        );
    }

    function scenarioSummary(scenario) {
        const defaults = Object.entries(
            scenario.parameters || {}
        )
            .map(([name, definition]) =>
                name +
                '=' +
                String(
                    definition.default ??
                    'wajib diisi'
                )
            )
            .join(', ');

        return [
            'Skenario approved: ' +
                scenario.scenario_id +
                ' v' +
                scenario.scenario_version,
            scenario.scenario_name,
            defaults
                ? 'Parameter default: ' + defaults
                : ''
        ]
            .filter(Boolean)
            .join('\n');
    }

    function clearScenarioParameters() {
    $('parameterFields').replaceChildren();
    $('scenarioParameters').hidden = true;
}

function parameterElementId(name) {
    return (
        'scenario-param-' +
        String(name).replace(
            /[^a-zA-Z0-9_-]/g,
            '-'
        )
    );
}

function renderScenarioParameters(
    scenario,
    suppliedValues = {}
) {
    clearScenarioParameters();

    const definitions =
        scenario?.parameters || {};

    const entries =
        Object.entries(definitions);

    if (!entries.length) {
        return;
    }

    for (
        const [name, definition]
        of entries
    ) {
        const fieldId =
            parameterElementId(name);

        const wrapper =
            document.createElement('div');

        wrapper.className =
            'scenario-parameter-field';

        const label =
            document.createElement('label');

        label.htmlFor = fieldId;

        label.textContent =
            definition.label ||
            name;

        if (definition.required === true) {
            label.textContent += ' *';
        }

        wrapper.append(label);

        let control;

        if (definition.type === 'enum') {
            control =
                document.createElement(
                    'select'
                );

            const emptyOption =
                document.createElement(
                    'option'
                );

            emptyOption.value = '';
            emptyOption.textContent =
                definition.placeholder ||
                'Pilih nilai';

            control.append(emptyOption);

            const labels =
                definition.value_labels || {};

            for (
                const value
                of definition.allowed_values || []
            ) {
                const item =
                    document.createElement(
                        'option'
                    );

                item.value = value;
                item.textContent =
                    labels[value] || value;

                control.append(item);
            }
        } else {
            control =
                document.createElement(
                    'input'
                );

            control.type = 'text';
            control.placeholder =
                definition.placeholder || '';
        }

        control.id = fieldId;
        control.dataset.parameterName =
            name;

        control.dataset.required =
            definition.required === true
                ? 'true'
                : 'false';

        const supplied =
            suppliedValues[name];

        const initialValue =
            supplied ??
            definition.default ??
            '';

        control.value =
            String(initialValue);

        control.onchange = () => {
            changed = true;
        };

        control.oninput = () => {
            changed = true;
        };

        wrapper.append(control);
        $('parameterFields').append(wrapper);
    }

    $('scenarioParameters').hidden = false;
}

function collectScenarioParameters() {
    const parameters = {};

    const controls =
        $('parameterFields').querySelectorAll(
            '[data-parameter-name]'
        );

    for (const control of controls) {
        const name =
            control.dataset.parameterName;

        const value =
            String(control.value || '').trim();

        const required =
            control.dataset.required ===
            'true';

        if (required && !value) {
            control.focus();

            throw new Error(
                'Parameter "' +
                name +
                '" wajib diisi.'
            );
        }

        if (value) {
            parameters[name] = value;
        }
    }

    return parameters;
}

    

    function clearTransientRequest() {
    try {
        sessionStorage.removeItem(LAST);
    } catch {}
    }

    function resetAnalysisForm() {
    const invalidatePendingRequest = busy;

    $('samples').value = '';
    $('prompt').value = '';
    $('prompt').readOnly = false;
    $('autorun-note').hidden = true;
    $('details').replaceChildren();
    setClarification(false);

    clearScenarioParameters();

    changed = invalidatePendingRequest;

    if (
        scenarios.length &&
        $('connection').value
    ) {
        $('send').disabled = false;

        message(
            'Siap. Pilih skenario approved atau tulis prompt bebas.',
            'ok'
        );
    } else {
        $('send').disabled = true;

        message(
            'Skenario dan koneksi akan dimuat saat panel dibuka.'
        );
    }
    }

    async function fetchJSON(url, options = {}) {
        const controller = new AbortController();

        const timer = setTimeout(
            () => controller.abort(),
            90000
        );

        try {
            const response = await fetch(url, {
                ...options,
                signal: controller.signal
            });

            const responseText = await response.text();

            let data;

            try {
                data = JSON.parse(responseText);
            } catch {
                throw new Error(
                    'Server tidak mengembalikan JSON; ' +
                    'periksa alamat dan login.'
                );
            }

            if (!response.ok) {
                const error = new Error(
                    'HTTP ' +
                    response.status +
                    ': ' +
                    JSON.stringify(
                        data.detail ||
                        data.title ||
                        data
                    )
                );
                error.code = data.detail?.code;
                throw error;
            }

            return data;
        } finally {
            clearTimeout(timer);
        }
    }

    async function sendChatTurn(prompt) {
        const url = gateway() + '/api/chat/sessions';
        if (!chatSessionId) {
            const session = await fetchJSON(url, { method: 'POST' });
            if (changed) throw new Error('Input berubah. Kirim ulang.');
            if (typeof session.session_id !== 'string' || !session.session_id) {
                throw new Error('Gateway tidak mengembalikan ID sesi chat.');
            }
            chatSessionId = session.session_id;
            persistChat();
        }
        const turn = await fetchJSON(url + '/' + encodeURIComponent(chatSessionId) + '/messages', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ message: prompt })
        });
        if (turn.gateway_result?.source !== 'copilot_chat') {
            throw new Error('Respons sesi chat tidak sesuai.');
        }
        return turn.gateway_result;
    }

    function setClarification(required) {
        needsClarification = required;
        const scenarioSelected = Boolean($('samples').value);
        $('prompt-label').textContent = required && !scenarioSelected
            ? 'Jawaban klarifikasi' : 'Pesan';
        $('prompt').placeholder = required
            ? 'Tulis jawaban untuk pertanyaan di atas…' : 'Tulis pertanyaan analisis…';
        $('send').textContent = scenarioSelected ? 'Siapkan query'
            : (required ? 'Kirim jawaban' : 'Kirim');
    }

    function rememberTurn(turn) {
        history.push(turn);
        if (history.length > 24) history.shift();
        persistChat();
        renderTurn(turn);
        if ($('details').children.length > 24) $('details').firstElementChild.remove();
    }

    function renderTurn(turn) {
        const details = $('details');
        const card = document.createElement('article');
        card.className = 'chat-turn ' + (turn.data ? 'assistant' : 'user');
        details.append(card);
        if (turn.data) {
            showResponse(turn.data, card);
        } else {
            const body = document.createElement('p');
            body.textContent = turn.text;
            card.append(body);
        }
        if (turn.data?.agent_response?.status === 'PERLU_KLARIFIKASI') {
            details.scrollTop += card.getBoundingClientRect().top - details.getBoundingClientRect().top;
        } else {
            details.scrollTop = details.scrollHeight;
        }
    }

    function appendResponseInline(parent, text) {
        const parts = /\*\*([^*\n]+)\*\*|`([^`\n]+)`/g;
        let end = 0;
        for (const match of text.matchAll(parts)) {
            parent.append(text.slice(end, match.index));
            const element = document.createElement(match[1] === undefined ? 'code' : 'strong');
            element.textContent = match[1] ?? match[2];
            parent.append(element);
            end = match.index + match[0].length;
        }
        parent.append(text.slice(end));
    }

    function responseBlocks(text) {
        const blocks = [];
        const lines = text.replace(/\r\n?/g, '\n').split('\n');
        let paragraph = null;
        let list = null;
        let code = null;

        for (const line of lines) {
            const trimmed = line.trim();
            if (code) {
                if (/^`{3,}\s*$/.test(trimmed)) code = null;
                else code.append(line + '\n');
                continue;
            }
            const heading = /^#{1,6}\s+(.+)$/.exec(trimmed);
            const item = /^([-*+]|\d+\.)\s+(.+)$/.exec(trimmed);
            if (!trimmed || heading || item || trimmed.startsWith('```')) {
                paragraph = null;
            }
            if (!item && trimmed) list = null;

            if (trimmed.startsWith('```')) {
                code = document.createElement('pre');
                blocks.push(code);
            } else if (heading) {
                const title = document.createElement('h4');
                appendResponseInline(title, heading[1]);
                blocks.push(title);
            } else if (item) {
                const tag = /\d/.test(item[1]) ? 'OL' : 'UL';
                if (list?.tagName !== tag) {
                    list = document.createElement(tag);
                    if (tag === 'OL') list.start = Number.parseInt(item[1], 10);
                    blocks.push(list);
                }
                const entry = document.createElement('li');
                appendResponseInline(entry, item[2]);
                list.append(entry);
            } else if (trimmed) {
                if (!paragraph) {
                    paragraph = document.createElement('p');
                    blocks.push(paragraph);
                } else {
                    paragraph.append('\n');
                }
                appendResponseInline(paragraph, trimmed);
            }
        }
        return blocks;
    }

    function renderInterpretation(card, text, clarification) {
        const response = document.createElement('div');
        response.className = 'response-text';
        card.append(response);
        const blocks = responseBlocks(text);
        const parameters = clarification ? blocks.findIndex(block =>
            block.tagName === 'H4' && /^parameter\s*\/\s*filter:?$/i.test(block.textContent.trim())
        ) : -1;
        const nextHeading = blocks.findIndex((block, index) => index > parameters && block.tagName === 'H4');
        const end = nextHeading === -1 ? blocks.length : nextHeading;
        const choices = parameters === -1 ? [] : blocks.slice(parameters + 1, end);
        const explicitQuestion = choices.some(block =>
            block.textContent.includes('?') || /(?:^|\n)apakah\b[^\n]*:\s*$/im.test(block.textContent)
        );
        if (!explicitQuestion) {
            response.append(...blocks);
            return false;
        }
        blocks[parameters].textContent = 'Pilihan klarifikasi';
        const example = blocks.findIndex(block =>
            block.tagName === 'P' && /^silakan jawab,? misalnya:/i.test(block.textContent.trim())
        );
        const exampleBlocks = example === -1 ? [] : [blocks[example]];
        if (
            example !== -1 &&
            /^silakan jawab,? misalnya:$/i.test(blocks[example].textContent.trim()) &&
            blocks[example + 1]?.tagName === 'P'
        ) {
            exampleBlocks.push(blocks[example + 1]);
        }
        const highlighted = [blocks[parameters], ...choices.filter(block => !exampleBlocks.includes(block))];
        response.append(...highlighted);
        if (exampleBlocks.length) {
            const exampleBox = document.createElement('div');
            exampleBox.className = 'clarification-example';
            exampleBox.append(...exampleBlocks);
            response.append(exampleBox);
        }
        const remainder = blocks.filter(block => !highlighted.includes(block) && !exampleBlocks.includes(block));
        if (remainder.length) {
            const details = document.createElement('details');
            const summary = document.createElement('summary');
            summary.textContent = 'Lihat konteks analisis';
            details.append(summary, ...remainder);
            response.append(details);
        }
        return true;
    }

    function showResponse(data, card) {

        const agentResponse = data.agent_response || {
            interpretation:
                'Tidak ada interpretasi dari middleware.',
            questions: []
        };

        const interpretationTitle =
            document.createElement('h3');

        const clarification = agentResponse.status === 'PERLU_KLARIFIKASI';
        card.classList.toggle('clarification', clarification);
        interpretationTitle.textContent = clarification ? 'Lengkapi informasi untuk menyiapkan query'
            : (data.ready_for_editor ? 'Draf SQL siap' : 'Jawaban CACM Assistant');

        card.append(interpretationTitle);
        const hasClarificationChoices = renderInterpretation(card, agentResponse.interpretation || '', clarification);
        const gatewayQuestions = Array.isArray(agentResponse.questions) ? agentResponse.questions : [];
        const questions = hasClarificationChoices
            ? gatewayQuestions.filter(question => question !== 'Agent membutuhkan informasi bisnis tambahan sebelum membuat SQL.')
            : gatewayQuestions;
        if (questions.length) {
            const questionTitle =
                document.createElement('h3');

            questionTitle.textContent =
                'Pertanyaan klarifikasi';

            const questionList =
                document.createElement('ul');

            for (const question of questions) {
                const listItem =
                    document.createElement('li');

                appendResponseInline(listItem, question);
                questionList.append(listItem);
            }

            card.append(
                questionTitle,
                questionList
            );
        }

        if (data.sql_validation === 'passed') {
            const securityTitle =
                document.createElement('h3');

            securityTitle.textContent =
                'Kontrol middleware';

            const securityGrid =
                document.createElement('div');

            securityGrid.className = 'security';

            const checks = [
                ['AST', 'Lolos'],
                [
                    'Eksekusi middleware',
                    data.execution_status
                ],
                [
                    'Limit',
                    String(data.row_limit) + ' baris'
                ],
                [
                    'Autorun SQLPad',
                    data.autorun_allowed === true
                        ? 'diizinkan'
                        : 'tidak'
                ],
                [
                    'Masking',
                    (data.masked_columns || []).length
                        ? data.masked_columns.join(', ')
                        : 'tidak terdeteksi'
                ]
            ];

            for (const pair of checks) {
                const check =
                    document.createElement('span');

                check.textContent =
                    pair[0] + ': ' + pair[1];

                securityGrid.append(check);
            }

            card.append(
                securityTitle,
                securityGrid
            );

            const references =
                document.createElement('p');

            references.textContent =
                'Tabel: ' +
                (data.referenced_tables || [])
                    .join(', ');

            card.append(references);
        }

        const resolved = data.resolved_parameters || agentResponse.scenario_parameters;
        if (resolved && Object.keys(resolved).length) {
            const parameters =
                document.createElement('p');

            parameters.textContent =
                'Parameter: ' +
                Object.entries(
                    resolved
                )
                    .map(([name, value]) =>
                        name + '=' + value
                    )
                    .join(', ');

            card.append(parameters);
        }

        if (
            data.preview &&
            Array.isArray(data.preview.rows)
        ) {
            const previewTitle =
                document.createElement('h3');

            previewTitle.textContent =
                'Preview aman (' +
                data.preview.row_count +
                ' baris, ' +
                data.preview.duration_ms +
                ' ms)';

            const tableWrapper =
                document.createElement('div');

            tableWrapper.className = 'table-wrap';

            const table =
                document.createElement('table');

            const tableHead =
                document.createElement('thead');

            const headingRow =
                document.createElement('tr');

            for (const column of data.preview.columns) {
                const heading =
                    document.createElement('th');

                heading.textContent = column;
                headingRow.append(heading);
            }

            tableHead.append(headingRow);
            table.append(tableHead);

            const tableBody =
                document.createElement('tbody');

            for (
                const row of
                data.preview.rows.slice(0, 20)
            ) {
                const tableRow =
                    document.createElement('tr');

                for (
                    const column of
                    data.preview.columns
                ) {
                    const tableData =
                        document.createElement('td');

                    tableData.textContent =
                        row[column] === null
                            ? 'NULL'
                            : String(row[column]);

                    tableRow.append(tableData);
                }

                tableBody.append(tableRow);
            }

            table.append(tableBody);
            tableWrapper.append(table);

            card.append(
                previewTitle,
                tableWrapper
            );

            if (data.preview.rows.length > 20) {
                const note =
                    document.createElement('p');

                note.textContent =
                    'Panel menampilkan 20 baris pertama; ' +
                    'respons middleware tetap mengikuti batas ' +
                    data.row_limit +
                    ' baris.';

                card.append(note);
            }
        }

        if (
            data.expected_rows !== null &&
            data.expected_rows !== undefined
        ) {
            const expectedRows =
                document.createElement('p');

            expectedRows.textContent =
                'Hasil acuan fixture pada dataset v2.0: ' +
                data.expected_rows +
                ' baris. Preview dapat terpotong oleh ' +
                'batas middleware.';

            card.append(expectedRows);
        }

        const jsonDetails = document.createElement('details');
        const summary = document.createElement('summary');
        const pre = document.createElement('pre');
        summary.textContent = 'Lihat JSON respons';
        pre.textContent = JSON.stringify(data, null, 2);
        jsonDetails.append(summary, pre);
        card.append(jsonDetails);
    }

    function option(select, value, text) {
        const element =
            document.createElement('option');

        element.value = value;
        element.textContent = text;

        select.append(element);
    }

    async function load() {
        if ($('load').disabled) return;
        $('load').disabled = true;
        $('settings-status').textContent = 'Memuat skenario dan koneksi…';
        const previousConnection = $('connection').value || preferredConnectionId;

        try {
            const [scenarioResponse, connectionResponse] =
                await Promise.all([
                    fetchJSON(
                        gateway() + '/api/scenarios'
                    ),
                    fetchJSON(
                        '/api/connections',
                        {
                            credentials: 'same-origin'
                        }
                    )
                ]);

            if (
                !Array.isArray(scenarioResponse) ||
                !Array.isArray(connectionResponse)
            ) {
                throw new Error(
                    'Format daftar skenario atau ' +
                    'koneksi SQLPad tidak sesuai.'
                );
            }

            scenarios = scenarioResponse;

            $('samples').replaceChildren();

            option(
                $('samples'),
                '',
                'Tanpa skenario · chat bebas'
            );

            for (const scenario of scenarios) {
                option(
                    $('samples'),
                    scenario.scenario_id,
                    scenario.scenario_id +
                    ' · ' +
                    scenario.scenario_name +
                    ' · Autorun'
                );
            }

            const sqliteConnections =
                connectionResponse.filter(
                    connection =>
                        connection.driver === 'sqlite'
                );

            $('connection').replaceChildren();

            for (
                const connection of
                sqliteConnections
            ) {
                option(
                    $('connection'),
                    connection.id,
                    connection.name
                );
            }

            if (!sqliteConnections.length) {
                throw new Error(
                    'Tidak ada koneksi SQLite yang ' +
                    'bisa diakses akun ini.'
                );
            }

            if (sqliteConnections.some(connection => connection.id === previousConnection)) {
                $('connection').value = previousConnection;
            } else if (
                sqliteConnections.some(
                    connection =>
                        connection.id === 'dummy'
                )
            ) {
                $('connection').value = 'dummy';
            }

            $('send').disabled = busy || sessionExpired;
            $('settings-status').textContent = 'Skenario dan koneksi siap.';
            clearScenarioParameters();
            $('autorun-note').hidden = true;
            $('prompt').readOnly = false;
            setClarification(needsClarification);
            if (!history.length) message('Pilih skenario atau tulis pertanyaan analisis.');
        } catch (error) {
            $('send').disabled = true;

            $('settings-status').textContent = error.message;
            message('Koneksi belum siap. Buka Pengaturan ⚙ dan muat ulang.', 'error');
        } finally {
            $('load').disabled = false;
        }
    }

    function setPanelOpen(open) {
        $('panel').hidden = !open;
        $('toggle').setAttribute('aria-expanded', String(open));
    }

    $('toggle').onclick = async () => {
        const opening = $('panel').hidden;
        setPanelOpen(opening);

        if (opening && (!scenarios.length || !$('connection').value)) {
            await load();
        }
    };

    $('close').onclick = () => {
        setPanelOpen(false);
        $('toggle').focus();
    };

    $('settings').onclick = () => {
        const opening = $('settings-view').hidden;
        $('settings-view').hidden = !opening;
        $('chat-view').hidden = opening;
        $('settings').setAttribute('aria-expanded', String(opening));
    };

    $('new-chat').onclick = async () => {
        if (busy) return;
        const previous = chatSessionId;
        chatSessionId = null;
        sessionExpired = false;
        history = [];
        persistChat();
        resetAnalysisForm();
        if (previous) {
            try {
                await fetchJSON(gateway() + '/api/chat/sessions/' + encodeURIComponent(previous), {
                    method: 'DELETE'
                });
            } catch {
                // Sesi lokal sudah baru. Gateway membersihkan sesi lama saat kedaluwarsa.
            }
        }
    };

    $('load').onclick = load;

    $('samples').onchange = () => {
        const scenario = scenarios.find(
            item =>
                item.scenario_id ===
                $('samples').value
        );

        if (scenario) {
            $('prompt').value =
                scenarioSummary(scenario);

            $('prompt').readOnly = true;

            renderScenarioParameters(
                scenario
            );
            message(
                'Skenario approved dipilih. ' +
                'Canonical SQL akan divalidasi ' +
                'dan dijalankan otomatis.',
                'ok'
            );
        } else {
            clearScenarioParameters();
            $('prompt').value = '';
            $('prompt').readOnly = false;

            message(
                'Mode prompt bebas. Draf Copilot ' +
                'akan dibuka di editor tanpa autorun.'
            );
        }

        $('autorun-note').hidden = !scenario;
        setClarification(needsClarification);
        changed = true;
    };

    $('prompt').oninput = () => {
        changed = true;
    };

    $('connection').onchange = () => {
        preferredConnectionId = $('connection').value;
        persistChat();
        changed = true;
    };

    $('gateway').oninput = () => {
        changed = true;
        $('send').disabled = true;
    };

    $('send').onclick = async () => {
        if (busy || sessionExpired) return;

        const prompt =
            $('prompt').value.trim();

        const connectionId =
            $('connection').value;

        const scenarioId =
            $('samples').value;

        const scenario = scenarios.find(
            item =>
                item.scenario_id === scenarioId
        );

        if (!connectionId) {
            message(
                'Pilih koneksi SQLite.',
                'error'
            );

            return;
        }

        if (!scenario && !prompt) {
            message(
                'Pilih skenario approved atau ' +
                'isi prompt bebas.',
                'error'
            );

            return;
        }

        let scenarioParameters = {};

        if (scenario) {
            try {
                scenarioParameters =
                    collectScenarioParameters();
            } catch (error) {
                message(
                    error.message,
                    'error'
                );

                return;
            }
        }

        busy = true;
        changed = false;
        $('send').disabled = true;
        $('new-chat').disabled = true;
        $('load').disabled = true;

        message(
            scenario
                ? 'Menyiapkan canonical SQL skenario…'
                : 'Copilot memproses prompt…'
        );

        rememberTurn({ text: scenario ? scenario.scenario_name : prompt });

        try {
            const data = scenario
                ? await fetchJSON(
                    gateway() +
                    '/api/scenarios/' +
                    encodeURIComponent(
                        scenario.scenario_id
                    ) +
                    '/prepare',
                    {
                        method: 'POST',
                        headers: {
                            'Content-Type':
                                'application/json'
                        },
                        body: JSON.stringify({
                            parameters:
                                scenarioParameters,
                            autorun_requested: true
                        })
                    }
                )
                : await sendChatTurn(prompt);

            if (changed) {
                throw new Error(
                    'Input berubah selama permintaan. ' +
                    'Kirim ulang agar draf sesuai ' +
                    'input terbaru.'
                );
            }

            if (
                ![
                    'mock_fixture',
                    'copilot_chat',
                    'approved_scenario_registry'
                ].includes(data.source) ||
                data.contract_validation !== 'passed' ||
                typeof data.sqlpad_query_text !==
                    'string'
            ) {
                throw new Error(
                    'Kontrak secure gateway tidak sesuai.'
                );
            }

            if (
                data.ready_for_editor &&
                data.sql_validation !== 'passed'
            ) {
                throw new Error(
                    'Query belum lolos validasi ' +
                    'keamanan middleware.'
                );
            }

            rememberTurn({ data });
            setClarification(!scenario && data.agent_response?.status === 'PERLU_KLARIFIKASI');
            if (!scenario) $('prompt').value = '';

            if (data.ready_for_editor !== true) {
                if (needsClarification) {
                    message('Jawab pertanyaan di atas untuk melanjutkan.');
                    $('prompt').focus({ preventScroll: true });
                } else {
                    message(data.display_message || 'Belum ada draf untuk dibuka.');
                }
                return;
            }

            const approvedAutorun = Boolean(
                scenario &&
                data.source ===
                    'approved_scenario_registry' &&
                data.approval_status ===
                    'APPROVED_PILOT' &&
                data.sql_validation === 'passed' &&
                data.ready_for_editor === true &&
                data.autorun_requested === true &&
                data.autorun_allowed === true
            );

            const queryLabel = scenario
                ? scenario.scenario_id +
                    ' ' +
                    scenario.scenario_name
                : prompt;

            const queryPrefix =
                approvedAutorun
                    ? '[APPROVED PILOT] '
                    : '[AI DRAFT] ';

            const tags = approvedAutorun
                ? [
                    'cacm-approved-pilot',
                    scenario.scenario_id
                        .toLowerCase()
                ]
                : ['cacm-ai-draft'];

            const savedQuery =
                await fetchJSON(
                    '/api/queries',
                    {
                        method: 'POST',
                        credentials: 'same-origin',
                        headers: {
                            'Content-Type':
                                'application/json'
                        },
                        body: JSON.stringify({
                            name:
                                queryPrefix +
                                queryLabel.slice(
                                    0,
                                    100
                                ),
                            connectionId,
                            queryText:
                                data.sqlpad_query_text,
                            tags
                        })
                    }
                );

            if (!savedQuery.id) {
                throw new Error(
                    'SQLPad tidak mengembalikan ' +
                    'ID query tersimpan.'
                );
            }

            try {
                sessionStorage.setItem(
                    LAST,
                    JSON.stringify({
                        requestLabel: queryLabel,
                        data,
                        queryId: savedQuery.id,
                        autorunPending:
                            approvedAutorun,
                        autorunTriggered: false
                    })
                );
            } catch {
                // Penyimpanan status browser bersifat opsional.
            }

            message(
                approvedAutorun
                    ? (
                        'Canonical SQL valid. ' +
                        'Membuka editor dan ' +
                        'menyiapkan autorun…'
                    )
                    : 'Draf valid. Membuka editor untuk Run manual…',
                'ok'
            );

            location.assign(
                '/queries/' +
                encodeURIComponent(
                    savedQuery.id
                )
            );
        } catch (error) {
            if (error.code === 'CHAT_SESSION_NOT_FOUND') {
                chatSessionId = null;
                sessionExpired = true;
                persistChat();
                message('Sesi chat sudah berakhir. Salin jawaban bila perlu, lalu klik Chat baru.', 'error');
                return;
            }
            message(
                'Tidak membuka editor: ' +
                error.message,
                'error'
            );
        } finally {
            busy = false;
            $('send').disabled = sessionExpired || !$('connection').value;
            $('new-chat').disabled = false;
            $('load').disabled = false;
        }
    };

    async function triggerAutorun(last) {
        const expectedSql = String(
            last.data.sqlpad_query_text || ''
        ).trim();

        for (
            let attempt = 0;
            attempt < 40;
            attempt += 1
        ) {
            let editorSql = '';

            try {
                if (
                    window.ace &&
                    document.getElementById(
                        'query-ace-editor'
                    )
                ) {
                    editorSql = window.ace
                        .edit('query-ace-editor')
                        .getValue()
                        .trim();
                }
            } catch {
                // Editor mungkin belum selesai dimuat.
            }

            const runButton =
                Array.from(
                    document.querySelectorAll(
                        'button'
                    )
                ).find(
                    button =>
                        button.textContent.trim() ===
                            'Run' &&
                        !button.disabled
                );

            if (
                runButton &&
                editorSql &&
                editorSql === expectedSql
            ) {
                last.autorunPending = false;
                last.autorunTriggered = true;

                clearTransientRequest();

                message(
                  'Skenario SQL siap. Menjalankan query melalui tombol Run SQLPad…',
                  'ok'
                );

                runButton.click();
                return;
            }

            await sleep(500);
        }

        last.autorunPending = false;

        clearTransientRequest();

        message(
          'Autorun tidak dijalankan karena editor belum siap. ' +
          'Query tetap aman di editor; klik Run secara manual.',
          'error'
        );
    }

    try {
        const chat = JSON.parse(sessionStorage.getItem(CHAT) || 'null');
        if (chat) {
            chatSessionId = typeof chat.chatSessionId === 'string' ? chat.chatSessionId : null;
            history = Array.isArray(chat.history) ? chat.history.slice(-24) : [];
            sessionExpired = chat.sessionExpired === true;
            preferredConnectionId = typeof chat.preferredConnectionId === 'string'
                ? chat.preferredConnectionId : '';
            history.forEach(renderTurn);
            const lastResponse = history.filter(turn => turn.data).at(-1)?.data;
            setClarification(lastResponse?.agent_response?.status === 'PERLU_KLARIFIKASI');
            if (sessionExpired) {
                message('Sesi chat sudah berakhir. Klik Chat baru.', 'error');
            }
        }
    } catch {
        // Mulai tanpa riwayat jika data tab tidak dapat dibaca.
    }

    try {
        const last = JSON.parse(
            sessionStorage.getItem(LAST) ||
            'null'
        );

        if (
            last &&
            location.pathname ===
                '/queries/' +
                encodeURIComponent(last.queryId)
        ) {
            setPanelOpen(true);
            $('prompt').value = '';
            $('prompt').readOnly = false;
            if (!history.some(turn => turn.data?.request_id === last.data.request_id)) {
                rememberTurn({ data: last.data });
            }
            void load();

            if (
                last.autorunPending && !last.autorunTriggered
            ) {
                message(
                    'Menunggu editor SQLPad siap ' +
                    'untuk autorun…'
                );

                triggerAutorun(last);
            } else {
                clearTransientRequest();
                message(
                    last.data.ready_for_editor
                        ? (
                            last.autorunTriggered
                                ? (
                                    'Skenario approved ' +
                                    'telah dikirim ke ' +
                                    'Run SQLPad.'
                                )
                                : (
                                    'Draf berada di editor. ' +
                                    'Tinjau lalu klik Run ' +
                                    'secara manual.'
                                )
                        )
                        : (
                            'Klarifikasi berada di ' +
                            'editor sebagai komentar.'
                        ),
                    last.data.ready_for_editor
                        ? 'ok'
                        : ''
                );
            }
        }
    } catch {
        // Abaikan session browser yang tidak valid.
    }
})();
