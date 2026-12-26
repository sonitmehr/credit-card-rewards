/* The main page: check a statement, or look up what a merchant or MCC earns. */

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const LIMIT_MB = 16;

const engravings = { hero: new Engraving($('heroEngraving')), result: new Engraving($('resultEngraving')), lookup: new Engraving($('lookupEngraving')) };

let statement = null;      // what the server read from the PDF
let rows = [];             // one per transaction: { txn, mode, person, ...its elements }
let people = ['User'];
let merchantModes = [];    // [name in lower case, mode], longest name first
let merchantMccs = [];     // [name in lower case, list of MCCs], longest name first
let mccs = {};             // code: [what it covers, search words]
const excludedFor = Object.fromEntries(CARD.excluded.flatMap(group => group.codes.map(code => [code, group.category])));

const rupees = amount => (amount < 0 ? '−₹' : '₹') + Math.abs(amount).toLocaleString('en-IN');
const mccLines = codes => codes.map(code => mccLine(code, mccs[code]?.[0]));
const lettersIn = text => (text.match(/[\p{L}\p{N}]/gu) || []).length;

const longestFirst = (a, b) => b[0].length - a[0].length;

/** The longest entry wins, so a specific merchant beats a shorter, more general one.
 *  If two names differ only in spaces, the one without extra spaces wins.
 *  Names with fewer than 3 letters or digits (such as "-") would match almost anything, so skip them.
 *  Keep in step with resolve_mode_from_csv in helpers/utils.py. */
function byLength(map) {
    return Object.entries(map).sort(([a], [b]) => a.length - b.length).map(([name, value]) => [tidy(name), value])
        .filter(([name]) => lettersIn(name) >= 3).sort(longestFirst);
}
function findMerchant(name, entries) {
    const printed = tidy(name);
    return entries.find(([entry]) => printed.includes(entry))?.[1] ?? null;
}

const loaded = Promise.all([
    fetch(BASE + '/get-merchants-map').then(reply => reply.json()).then(data => {
        merchantModes = byLength(data.merchants_map);
        merchantMccs = byLength(data.mcc_map);
    }),
    fetch(MCC_CODES_URL).then(reply => reply.json()).then(data => { mccs = data; }),
]).catch(error => console.error('Could not load the merchant list:', error));

/* ---------- Moving between views ---------- */

async function showView(view, change = () => {}) {
    const swap = () => {
        change();
        document.body.dataset.view = view;
        for (const name of ['start', 'results', 'lookup']) $(name + 'View').hidden = name !== view;
        document.querySelectorAll('[data-tab]').forEach(link => link.setAttribute('aria-current', (link.dataset.tab === 'lookup') === (view === 'lookup') ? 'page' : 'false'));
        scrollTo(0, 0);
    };
    // Animate the change, except while the page is still loading
    if (!document.startViewTransition || document.readyState === 'loading' || document.body.dataset.view === view) return swap();
    const transition = document.startViewTransition(swap);
    transition.ready.catch(() => {});  // the browser may skip the animation, such as when the window is resized
    await transition.updateCallbackDone;
}

function followLink() {
    const [tab, query] = location.hash.slice(1).split('/');
    if (tab !== 'lookup') return showView(statement ? 'results' : 'start');
    if (query !== undefined) $('searchInput').value = decodeURIComponent(query);
    showView('lookup');
    loadDirectory();
}
addEventListener('hashchange', followLink);

/* ---------- Opening a statement ---------- */

const emptyDrop = { title: $('dropTitle').textContent, hint: $('dropHint').textContent };
if (matchMedia('(pointer: coarse)').matches) Object.assign(emptyDrop, { title: 'Choose your statement PDF', hint: `Up to ${LIMIT_MB} MB` });
let chosenFile = null;
showChosenFile();

function uploadProblem(message) {
    $('uploadError').textContent = message;
    $('uploadError').hidden = !message;
}

function showChosenFile() {
    $('dropTitle').textContent = chosenFile?.name ?? emptyDrop.title;
    $('dropHint').textContent = chosenFile ? 'Ready. Choose a different file' : emptyDrop.hint;
    $('dropIcon').setAttribute('href', chosenFile ? '#icon-check' : '#icon-file');
}

function chooseFile(file) {
    if (!file) return;
    if (file.type !== 'application/pdf' && !/\.pdf$/i.test(file.name)) return uploadProblem('That isn\'t a PDF. Choose the statement PDF that SBI Card emails you.');
    if (file.size > LIMIT_MB * 1024 * 1024) return uploadProblem(`That file is over ${LIMIT_MB} MB, which is too big for a statement.`);
    chosenFile = file;
    uploadProblem('');
    showChosenFile();
    $('passwordInput').focus();
}

$('fileInput').addEventListener('change', event => chooseFile(event.target.files[0]));

// Drop anywhere on the page, so a near miss doesn't make the browser leave to open the PDF
addEventListener('dragover', event => {
    event.preventDefault();
    $('uploadArea').classList.add('is-over');
});
addEventListener('dragleave', event => { if (!event.relatedTarget) $('uploadArea').classList.remove('is-over'); });
addEventListener('drop', event => {
    event.preventDefault();
    $('uploadArea').classList.remove('is-over');
    if (document.body.dataset.view === 'start') chooseFile(event.dataTransfer.files[0]);
});

$('showPassword').addEventListener('click', event => {
    const show = $('passwordInput').type === 'password';
    $('passwordInput').type = show ? 'text' : 'password';
    event.target.textContent = show ? 'Hide' : 'Show';
    event.target.setAttribute('aria-pressed', show);
});

$('uploadForm').addEventListener('submit', async event => {
    event.preventDefault();
    if (!chosenFile) return uploadProblem('Choose your statement PDF first.');
    const form = new FormData(), button = $('parseBtn');
    form.append('file', chosenFile);
    form.append('password', $('passwordInput').value);
    uploadProblem('');
    button.disabled = true;
    button.textContent = 'Reading your statement…';
    engravings.hero.setBusy(true);
    try {
        const response = await fetch(BASE + '/upload', { method: 'POST', body: form });
        const result = await response.json();
        if (!result.success) throw new Error(result.error || 'Could not read that PDF.');
        await loaded;
        await openStatement(result.data);
    } catch (error) {
        uploadProblem(error instanceof TypeError || error instanceof SyntaxError ? 'Could not reach the server. Check your connection and try again.' : error.message);
        if (/password/i.test(error.message)) $('passwordInput').select();
    } finally {
        button.disabled = false;
        button.textContent = 'Check my cashback';
        engravings.hero.setBusy(false);
    }
});

$('openSaved').addEventListener('click', () => $('jsonFileInput').click());
$('jsonFileInput').addEventListener('change', async event => {
    const file = event.target.files[0];
    event.target.value = '';
    if (!file) return;
    try {
        const { _savedSelections: selections, _doneByOptions: names, ...data } = JSON.parse(await file.text());
        if (!Array.isArray(data['Transactions Details'])) throw new Error('no transactions');
        await loaded;
        await openStatement(data, selections || [], names?.length ? names : ['User']);
    } catch {
        uploadProblem('That file isn\'t a check saved from this page.');
    }
});

/* ---------- The statement ---------- */

/** "05 Jan 27" as "2027-01-05", so dates can be compared as text. */
function isoDate(text = '') {
    const [day, month, year] = text.split(' ');
    return `20${(year || '').slice(-2)}-${String(MONTHS.indexOf(month) + 1).padStart(2, '0')}-${day}`;
}

const paise = txn => Math.round(Math.abs(parseFloat(txn.Amount)) * 100);
const isTooSmall = txn => paise(txn) < CARD.minimum * 100;

/** Same rule as the Excel file: nothing under the minimum, and each transaction rounds down. Refunds count against you. */
function cashbackOn({ txn, mode }) {
    if (!mode || isTooSmall(txn)) return 0;
    return Math.floor(paise(txn) * CARD.rates[mode] / 10000) * (txn.Type === 'C' ? -1 : 1) || 0;
}

async function openStatement(data, selections = [], names = ['User']) {
    statement = data;
    people = [...names];
    const codeOf = Object.fromEntries(Object.entries(MODES).map(([code, mode]) => [mode.name, code]));
    rows = data['Transactions Details'].map((txn, i) => ({
        txn,
        mode: codeOf[selections[i]?.mode] || findMerchant(txn['Transaction Name'], merchantModes) || '',
        person: people.includes(selections[i]?.done_by) ? selections[i].done_by : people[0],
    }));
    if (location.hash.startsWith('#lookup')) history.replaceState(null, '', '#statement');
    await showView('results', () => {
        $('transactionsBody').replaceChildren(...rows.map(buildRow));
        $('cardName').textContent = data['Customer name'] || '';
        $('cardName').parentElement.hidden = !data['Customer name'];
        $('cardDate').textContent = data['Statement Date'] || data['Statement Month'] || '';
        const facts = [['Total due', data['Total amount due']], ['Minimum due', data['Minimum amount due']], ['Pay by', data['Payment Due Date']]];
        $('statementFacts').replaceChildren(...facts.filter(([, value]) => value).map(([label, value]) => h('div', {}, h('dt', {}, label), h('dd', {}, label === 'Pay by' ? value : `₹${value}`))));
        renderPeople();
        update();
        filterRows(rows.some(row => !row.mode) ? 'missing' : 'all');
    });
    $('verdict').focus({ preventScroll: true });
}

function buildRow(row) {
    const { txn } = row, name = txn['Transaction Name'], isCredit = txn.Type === 'C';
    row.modeSelect = h('select', { 'data-mode': true, 'aria-label': `What ${name} earns`, onchange: () => setMode(row, row.modeSelect.value) },
        h('option', { value: '' }, 'Choose…'),
        Object.entries(MODES).map(([code, mode]) => h('option', { value: code }, code === 'NO' ? 'Nothing' : `${CARD.rates[code]}% ${mode.where}`)));
    row.modeSelect.value = row.mode;
    row.personSelect = h('select', { 'aria-label': `Who paid ${name}`, onchange: () => { row.person = row.personSelect.value; } });
    row.cashback = h('td', { class: 'number cashback' });
    row.node = h('tr', {},
        h('td', { class: 'date' }, txn['Transaction date'].replace(/ \d+$/, '')),
        h('td', {}, h('span', { class: 'name' }, name), mccLines(findMerchant(name, merchantMccs) || [])),
        h('td', { class: isCredit ? 'number credit' : 'number' }, `₹${parseFloat(txn.Amount).toLocaleString('en-IN', { minimumFractionDigits: 2 })}${isCredit ? ' back' : ''}`),
        h('td', {}, row.modeSelect),
        row.cashback,
        h('td', { class: 'person' }, row.personSelect));
    return row.node;
}

/** Choosing for one purchase also fills in the same merchant's other empty rows. */
function setMode(row, mode) {
    const name = row.txn['Transaction Name'];
    for (const other of rows) {
        if (other !== row && (other.mode || other.txn['Transaction Name'] !== name)) continue;
        other.mode = mode;
        other.modeSelect.value = mode;
    }
    update();
}

/** Recalculates everything that depends on what each purchase earns. */
function update() {
    const earned = { ON: 0, OFF: 0 }, count = { all: rows.length, missing: 0, ON: 0, OFF: 0, NO: 0 };
    for (const row of rows) {
        const cashback = cashbackOn(row);
        if (row.mode in earned) earned[row.mode] += cashback;
        count[row.mode || 'missing']++;
        row.cashback.replaceChildren(row.mode ? rupees(cashback) : '', ...CARD.rates[row.mode] && isTooSmall(row.txn) ? [h('span', { class: 'note' }, `under ${rupees(CARD.minimum)}`)] : []);
        row.cashback.classList.toggle('none', !cashback);
        row.node.classList.toggle('is-missing', !row.mode);
    }
    const caps = rows.map(row => isoDate(row.txn['Transaction date'])).sort().at(-1) >= CARD.caps.from ? CARD.caps : null;
    const paid = mode => caps ? Math.min(caps[mode], earned[mode]) : earned[mode];
    const expected = paid('ON') + paid('OFF');
    const received = /\d/.test(statement['Cashback amount'] ?? '') ? Number(String(statement['Cashback amount']).replace(/,/g, '')) : null;

    engravings.result.show(rupees(received ?? expected));
    $('cardLabel').textContent = received === null ? 'Cashback expected' : 'Cashback received';
    const gap = expected - received, shows = `You should have earned ${rupees(expected)}. Your statement shows ${rupees(received ?? 0)}.`;
    const [title, detail] = count.missing ? [`Pick what ${plural(count.missing, 'purchase')} earned`, `These merchants aren't on the list yet. Everything else should have earned ${rupees(expected)}.`]
        : received === null ? [`You should get ${rupees(expected)}`, 'This statement doesn\'t show a cashback amount to compare with.']
        : gap === 0 ? ['Your cashback adds up', `You should have earned ${rupees(expected)}, and that's what your statement shows.`]
        : gap > 0 ? [`${rupees(gap)} less than expected`, `${shows} Purchases on EMI earn nothing, which can explain a gap.`]
        : [`${rupees(-gap)} more than expected`, shows];
    $('verdict').textContent = title;
    $('verdictDetail').textContent = detail;
    $('meters').replaceChildren(...['ON', 'OFF'].map(mode => h('div', { class: 'meter' },
        h('p', {}, h('strong', {}, `${MODES[mode].name}, ${CARD.rates[mode]}%`),
            h('span', {}, !caps ? rupees(earned[mode]) : earned[mode] > caps[mode] ? `${rupees(caps[mode])} limit reached` : `${rupees(earned[mode])} of ${rupees(caps[mode])}`)),
        caps && h('div', { class: 'meter__track', 'aria-hidden': 'true' }, h('div', { class: 'meter__fill', style: `width: ${Math.max(0, Math.min(100, earned[mode] / caps[mode] * 100))}%` })))));

    const labels = { all: 'All', missing: 'To pick', ON: `${CARD.rates.ON}%`, OFF: `${CARD.rates.OFF}%`, NO: '0%' };
    const active = $('rowFilters').dataset.active || 'all';
    $('rowFilters').replaceChildren(...filterChips(labels, count, active, filterRows));

    const changes = merchantChanges();
    $('shareBar').hidden = !changes.length;
    $('shareCount').textContent = `${plural(changes.length, 'merchant')} to share.`;
}

/** Rows stay put while you edit them. They are only filtered again when you pick a filter. */
function filterRows(key) {
    $('rowFilters').dataset.active = key;
    for (const row of rows) row.node.hidden = key !== 'all' && (row.mode || 'missing') !== key;
    update();
}

$('startOver').addEventListener('click', () => {
    statement = chosenFile = null;
    $('uploadForm').reset();
    showChosenFile();
    showView('start');
});

/* ---------- People who share the card ---------- */

function renderPeople() {
    $('transactions').classList.toggle('has-people', people.length > 1);
    $('peopleList').replaceChildren(...people.map(name => h('li', {}, name, people.length > 1 && h('button', { type: 'button', 'aria-label': `Remove ${name}`, onclick: () => removePerson(name) },
        icon('icon-close')))));
    for (const row of rows) {
        row.personSelect.replaceChildren(...people.map(name => h('option', {}, name)));
        row.personSelect.value = row.person;
    }
}

function icon(name) {
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg'), use = document.createElementNS('http://www.w3.org/2000/svg', 'use');
    svg.setAttribute('class', 'icon');
    svg.setAttribute('aria-hidden', 'true');
    use.setAttribute('href', `#${name}`);
    svg.append(use);
    return svg;
}

function removePerson(name) {
    people = people.filter(person => person !== name);
    for (const row of rows) if (row.person === name) row.person = people[0];
    renderPeople();
}

$('personForm').addEventListener('submit', event => {
    event.preventDefault();
    const name = $('personInput').value.trim();
    if (name && !people.includes(name)) people.push(name);
    $('personInput').value = '';
    renderPeople();
});

/* ---------- Files ---------- */

function save(blob, extension) {
    const link = h('a', { href: URL.createObjectURL(blob), download: `statement-${(statement['Statement Date'] || 'check').replace(/\W+/g, '-')}.${extension}` });
    link.click();
    URL.revokeObjectURL(link.href);
}

$('saveBtn').addEventListener('click', () => {
    const selections = rows.map(row => ({ mode: MODES[row.mode]?.name || '', done_by: row.person }));
    save(new Blob([JSON.stringify({ ...statement, _savedSelections: selections, _doneByOptions: people }, null, 2)], { type: 'application/json' }), 'json');
    toast('Saved to your downloads. Open it from the first page to carry on.');
});

$('excelBtn').addEventListener('click', () => {
    const missing = rows.filter(row => !row.mode).length;
    if (missing) {
        filterRows('missing');
        rows.find(row => !row.mode).modeSelect.focus();
        return toast(`Pick what ${plural(missing, 'purchase')} earned first.`, true);
    }
    if (merchantChanges().length) openShare(true);
    else downloadExcel();
});

async function downloadExcel() {
    const button = $('excelBtn');
    button.disabled = true;
    button.textContent = 'Making your file…';
    try {
        const response = await fetch(BASE + '/generate-excel', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                transactions: rows.map(row => ({ ...row.txn, mode: MODES[row.mode].name, done_by: row.person })),
                cashback: statement['Cashback amount'] || 0,
                customer_name: statement['Customer name'] || '',
                total_amount_due: statement['Total amount due'] || 0,
            }),
        });
        if (!response.ok) throw new Error((await response.json()).error);
        save(await response.blob(), 'xlsx');
    } catch (error) {
        toast(`Could not make the Excel file. ${error.message}`, true);
    } finally {
        button.disabled = false;
        button.textContent = 'Download Excel';
    }
}

/* ---------- Sharing what this statement taught us ---------- */

function merchantChanges() {
    const changes = new Map();
    for (const { txn, mode } of rows) {
        const name = txn['Transaction Name'].trim(), known = findMerchant(name, merchantModes);
        if (mode && mode !== known && lettersIn(name) >= 3 && !changes.has(name.toLowerCase())) {
            changes.set(name.toLowerCase(), { merchant_name: name, mode, known, action_type: known ? 'update' : 'new' });
        }
    }
    return [...changes.values()];
}

let excelAfterSharing = false;

function openShare(withExcel) {
    const changes = merchantChanges();
    excelAfterSharing = withExcel;
    $('shareTitle').textContent = withExcel ? `Share ${plural(changes.length, 'merchant')} too?` : `Share ${plural(changes.length, 'merchant')}`;
    $('shareSend').textContent = withExcel ? 'Share and download' : 'Send for review';
    $('shareSkip').textContent = withExcel ? 'Just download' : 'Cancel';
    $('shareError').hidden = true;
    $('shareList').replaceChildren(...changes.map(change => h('li', {}, h('span', { class: 'name' }, change.merchant_name),
        h('span', {}, change.known ? [rateLabel(change.known), ' → '] : 'New ', rateLabel(change.mode)))));
    $('shareDialog').showModal();
}

$('shareBtn').addEventListener('click', () => openShare(false));
$('shareSkip').addEventListener('click', () => {
    $('shareDialog').close();
    if (excelAfterSharing) downloadExcel();
});
$('shareSend').addEventListener('click', async () => {
    const changes = merchantChanges();
    $('shareSend').disabled = true;
    try {
        await post('/save-merchant-changes', { changes });
        // Count them as known here, so this page stops asking about them
        merchantModes = [...changes.map(change => [tidy(change.merchant_name), change.mode]), ...merchantModes].sort(longestFirst);
        update();
        $('shareDialog').close();
        toast(`Sent ${plural(changes.length, 'merchant')} for review. Thank you.`);
        if (excelAfterSharing) await downloadExcel();
    } catch (error) {
        $('shareError').textContent = error.message;
        $('shareError').hidden = false;
    } finally {
        $('shareSend').disabled = false;
    }
});

/* ---------- Looking up merchants and MCCs ---------- */

const PAGE = 50;
let directory = null, matches = [], shownCount = PAGE, rateFilter = 'all', panel = 'merchants';

async function loadDirectory() {
    if (directory) return search();
    try {
        await loaded;
        const data = await (await fetch(BASE + '/api/merchants/all')).json();
        if (!data.success) throw new Error(data.error);
        directory = data.merchants.filter(merchant => lettersIn(merchant.name) >= 3 && merchant.mode in MODES);
        search();
    } catch {
        $('merchantsBody').replaceChildren(h('tr', {}, h('td', { colspan: 3, class: 'empty' }, 'Could not load the merchants. ', h('button', { class: 'link', type: 'button', onclick: loadDirectory }, 'Try again'))));
    }
}

const rateOfCode = code => code in excludedFor ? 0 : CARD.rates.ON;

function search(keepPanel = false) {
    if (!directory) return;
    const query = tidy($('searchInput').value), words = query.split(' '), isCode = /^\d{3,4}$/.test(query);
    const found = directory.filter(merchant => tidy(merchant.name).includes(query) || merchant.mcc.includes(query));
    const codes = !query ? [] : Object.keys(mccs).filter(code => {
        const about = `${mccs[code].join(' ')} ${excludedFor[code] || ''}`.toLowerCase();
        return /^\d+$/.test(query) ? code.startsWith(query) : words.every(word => about.includes(word));
    });
    if (!keepPanel && query) panel = isCode || (!found.length && codes.length) ? 'codes' : 'merchants';

    const groups = { all: found, ON: found.filter(m => m.mode === 'ON'), OFF: found.filter(m => m.mode === 'OFF'), NO: found.filter(m => m.mode === 'NO'), review: found.filter(m => m.status === 'pending' || m.has_pending_update) };
    if (!groups[rateFilter].length) rateFilter = 'all';
    matches = groups[rateFilter];
    shownCount = PAGE;

    $('merchantCount').textContent = found.length.toLocaleString('en-IN');
    $('codeCount').textContent = (query ? codes.length : Object.keys(mccs).length).toLocaleString('en-IN');
    $('showMerchants').setAttribute('aria-pressed', panel === 'merchants');
    $('showCodes').setAttribute('aria-pressed', panel === 'codes');
    $('merchantsPanel').hidden = $('rateFilters').hidden = $('addMerchant').hidden = panel !== 'merchants';
    $('codesPanel').hidden = panel !== 'codes';
    const labels = { all: 'All', ON: `${CARD.rates.ON}%`, OFF: `${CARD.rates.OFF}%`, NO: '0%', review: 'In review' };
    const counts = Object.fromEntries(Object.entries(groups).map(([key, group]) => [key, group.length]));
    $('rateFilters').replaceChildren(...found.length ? filterChips(labels, counts, rateFilter, key => { rateFilter = key; search(true); }) : []);

    renderMerchants();
    renderCodes(query, codes);
    answer(query, found, codes);
    history.replaceState(null, '', query ? `#lookup/${encodeURIComponent(query)}` : '#lookup');
}

function answer(query, found, codes) {
    const rates = panel === 'codes' ? codes.map(rateOfCode) : found.map(merchant => CARD.rates[merchant.mode]);
    const low = Math.min(...rates), high = Math.max(...rates);
    let text = `${plural(directory.length, 'merchant')} as reported by cardholders, and SBI Card's rules for ${Object.keys(mccs).length} MCCs.`;
    if (query && !rates.length) text = 'Nothing matches. Try the name as it\'s printed on your statement.';
    else if (query && panel === 'merchants') {
        text = rates.length === 1 ? `The one match earns ${high ? `${high}%` : 'nothing'}.`
            : low === high ? `All ${rates.length} matches earn ${high ? `${high}%` : 'nothing'}.`
            : `${rates.length} matches, earning from ${low}% to ${high}%. Compare the name on your statement.`;
    } else if (query) {
        const excluded = codes.filter(code => code in excludedFor).length;
        text = codes.length === 1 ? (excluded ? `${codes[0]} earns nothing. SBI Card excludes it under “${excludedFor[codes[0]]}”.` : `${codes[0]} earns ${CARD.rates.ON}% online or ${CARD.rates.OFF}% offline.`)
            : !excluded ? `All ${codes.length} matching codes earn ${CARD.rates.ON}% online or ${CARD.rates.OFF}% offline.`
            : excluded === codes.length ? `None of the ${codes.length} matching codes earn cashback.`
            : `${codes.length} codes match. ${excluded} of them earn nothing.`;
    }
    $('answer').textContent = text;
    engravings.lookup.show(!query ? `${CARD.rates.ON}%` : !rates.length ? '?' : low === high ? `${high}%` : `${low}–${high}%`);
}

function renderMerchants() {
    const list = matches.slice(0, shownCount).map(merchant => h('tr', {},
        h('td', {}, h('span', { class: 'name' }, merchant.name), mccLines(merchant.mcc),
            merchant.status === 'pending' && h('span', { class: 'note' }, 'New, waiting for review'),
            merchant.has_pending_update && h('span', { class: 'note' }, 'A change is waiting for review')),
        h('td', {}, rateLabel(merchant.mode), ` ${MODES[merchant.mode].where}`),
        h('td', {}, h('button', { class: 'link', type: 'button', 'aria-label': `Suggest a change to ${merchant.name}`, onclick: () => openSuggest(merchant) }, 'Suggest a change'))));
    $('merchantsBody').replaceChildren(...list.length ? list : [h('tr', {}, h('td', { colspan: 3, class: 'empty' }, 'No merchant matches. ', h('button', { class: 'link', type: 'button', onclick: () => openSuggest() }, 'Add it')))]);
    $('moreMerchants').hidden = matches.length <= shownCount;
}

function renderCodes(query, codes) {
    $('excludedCodes').hidden = !!query;
    $('codesTable').hidden = !query;
    codes.sort((a, b) => rateOfCode(a) - rateOfCode(b) || a.localeCompare(b));
    $('codesBody').replaceChildren(...codes.length ? codes.map(code => h('tr', {}, h('td', {}, code), h('td', {}, mccs[code][0]),
        h('td', {}, code in excludedFor ? [rateLabel('NO'), h('span', { class: 'kind' }, ` ${excludedFor[code]}`)] : [rateLabel('ON'), h('span', { class: 'kind' }, ' online  '), rateLabel('OFF'), h('span', { class: 'kind' }, ' offline')])))
        : [h('tr', {}, h('td', { colspan: 3, class: 'empty' }, 'No MCC matches.'))]);
}

let typing;
$('searchInput').addEventListener('input', () => {
    clearTimeout(typing);
    typing = setTimeout(search, 160);
});
$('showMerchants').addEventListener('click', () => { panel = 'merchants'; search(true); });
$('showCodes').addEventListener('click', () => { panel = 'codes'; search(true); });
$('moreMerchants').addEventListener('click', () => { shownCount += PAGE; renderMerchants(); });
document.querySelectorAll('[data-code]').forEach(button => {
    loaded.then(() => { button.title = mccs[button.dataset.code]?.[0] ?? ''; });
    button.addEventListener('click', () => {
        $('searchInput').value = button.dataset.code;
        search();
        scrollTo({ top: 0, behavior: 'smooth' });
    });
});

/* ---------- Suggesting a merchant or a change ---------- */

let suggesting = null;

function openSuggest(merchant = null) {
    suggesting = merchant;
    $('suggestForm').reset();
    $('suggestTitle').textContent = merchant ? 'Suggest a change' : 'Add a merchant';
    $('suggestName').value = merchant?.name ?? '';
    $('suggestName').readOnly = !!merchant;
    if (merchant) $('suggestForm').elements.mode.value = merchant.mode;
    $('suggestError').hidden = true;
    describeMcc();
    $('suggestDialog').showModal();
}

function describeMcc() {
    const code = $('suggestMcc').value.trim();
    $('suggestMccHint').textContent = code.length < 4 ? 'Four digits. Some bank apps show it on each payment.' : mccs[code]?.[0] ?? 'That isn\'t a code we know.';
}
$('suggestMcc').addEventListener('input', describeMcc);
$('addMerchant').addEventListener('click', () => openSuggest());

$('suggestForm').addEventListener('submit', async event => {
    event.preventDefault();
    const form = event.target, name = $('suggestName').value.trim(), mode = form.elements.mode.value, mcc = $('suggestMcc').value.trim();
    const problem = lettersIn(name) < 3 ? 'Type the merchant name as it\'s printed on your statement.'
        : !mode ? 'Pick what the purchase earned.'
        : mcc && !(mcc in mccs) ? `${mcc} isn't an MCC we know. Leave it empty if you're not sure.`
        : suggesting?.mode === mode && (!mcc || suggesting.mcc.includes(mcc)) ? 'The list already says that. Change what it earns, or add an MCC.' : '';
    $('suggestError').textContent = problem;
    $('suggestError').hidden = !problem;
    if (problem) return;
    const button = form.querySelector('[type=submit]');
    button.disabled = true;
    try {
        await post('/save-merchant-changes', { changes: [{ merchant_name: name, mode, mcc, action_type: suggesting ? 'update' : 'new' }] });
        if (suggesting) suggesting.has_pending_update = true;
        else directory.unshift({ name, mode, mcc: mcc ? [mcc] : [], status: 'pending' });
        search(true);
        $('suggestDialog').close();
        toast('Sent for review. Thank you.');
    } catch (error) {
        $('suggestError').textContent = error.message;
        $('suggestError').hidden = false;
    } finally {
        button.disabled = false;
    }
});

followLink();
