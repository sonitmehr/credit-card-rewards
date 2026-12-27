/* The main page: check a statement, or look up what a merchant or MCC earns. */

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const LIMIT_MB = 16;

const engravings = { hero: new Engraving($('heroEngraving')), result: new Engraving($('resultEngraving')), lookup: new Engraving($('lookupEngraving')) };

let statement = null;      // what the server read from the PDF
let rows = [];             // one per transaction: { txn, mode, person, ...its elements }
let people = ['User'];
let merchantModes = [];    // [name in lower case, mode], longest name first. The mode is '' if the bank doesn't always pay the same.
let merchantMccs = [];     // [name in lower case, list of MCCs], longest name first
let mccs = {};             // code: [what it covers, search words]
const excludedFor = Object.fromEntries((CARD.excluded ?? []).flatMap(group => group.codes.map(code => [code, group.category])));
const selectedFor = {};     // code: the groups it's in, on cards that pay their "ON" rate only for certain codes
for (const group of CARD.selected ?? []) for (const code of group.codes) (selectedFor[code] ??= []).push(group);

// Lists are filtered by percent, because a card can pay the same for different things, such as 5% on Swiggy and on other sites
const percentOf = mode => `${CARD.rates[mode].percent}%`;
const PERCENTS = [...new Set(Object.keys(CARD.rates).map(percentOf))].sort((a, b) => parseFloat(b) - parseFloat(a));
const percentLabels = Object.fromEntries(PERCENTS.map(percent => [percent, percent]));

const rupees = amount => (amount < 0 ? '−₹' : '₹') + Math.abs(amount).toLocaleString('en-IN', { minimumFractionDigits: Number.isInteger(amount) ? 0 : 2, maximumFractionDigits: 2 });
const mccLines = codes => codes.map(code => mccLine(code, mccs[code]?.[0]));
const lettersIn = text => (text.match(/[\p{L}\p{N}]/gu) || []).length;
const bare = text => text.toLowerCase().replace(/\s+/g, '');

/** A merchant's name as printed. HDFC Bank puts the city right behind it, so that gets a lighter colour. */
const CITY = /^(.*\S)(www\..*|https?:.*|(?:navi )?mumbai|(?:new )?delhi|bangalore|bengaluru|gurgaon|gurugram|noida|hyderabad|chennai|pune|kolkata|ahmedabad|jaipur|thane)$/i;
function printedName(name) {
    const [, shop = name, city] = name.match(CITY) ?? [];
    return h('span', { class: 'name' }, shop, city && h('span', { class: 'city' }, city));
}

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
    fetch(`${BASE}/get-merchants-map?card=${CARD.id}`).then(reply => reply.json()).then(data => {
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

/* ---------- Choosing a card ---------- */

const cardLinks = [...document.querySelectorAll('.cards [data-card]')];
for (const link of cardLinks) {
    if (link.href) link.addEventListener('click', () => { link.hash = location.hash; });  // carry a search over
    else link.scrollIntoView({ block: 'nearest', inline: 'center' });  // the chosen card, where they don't all fit
}

/** Opens a statement, on its own card's page if that isn't this one. */
async function openOn(cardId, ...opened) {
    if (cardId === CARD.id) return openStatement(...opened);
    const { href, textContent: name } = cardLinks.find(link => link.dataset.card === cardId);
    try {
        sessionStorage.setItem('statement', JSON.stringify(opened));
        location.href = href;
    } catch {  // the browser blocks storage
        uploadProblem(`This is for the ${name.trim()} card. Choose that card at the top of the page, then open the file there.`);
    }
}

/** The statement another card's page sent here, if any. */
function sentHere() {
    try {
        const opened = JSON.parse(sessionStorage.getItem('statement'));
        sessionStorage.removeItem('statement');
        return opened;
    } catch {
        return null;  // the browser blocks storage
    }
}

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
    if (file.type !== 'application/pdf' && !/\.pdf$/i.test(file.name)) return uploadProblem(`That isn't a PDF. Choose the statement PDF that ${CARD.bank} emails you.`);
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
    form.append('card', CARD.id);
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
        await openOn(result.card, result.data);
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
        // Files saved before there was a choice of cards don't name theirs. They are all for the first one.
        const { _card: cardId = cardLinks[0].dataset.card, _savedSelections: selections, _doneByOptions: names, ...data } = JSON.parse(await file.text());
        if (!Array.isArray(data['Transactions Details'])) throw new Error('no transactions');
        await loaded;
        await openOn(cardId, data, selections || [], names?.length ? names : ['User']);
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

/** A card's rule on a day. If a rule has changed, the card's file says from which day each value counts. */
function onDay(rule, day) {
    return typeof rule === 'object' ? Object.entries(rule).sort().reverse().find(([since]) => since <= day)?.[1] : rule;
}

const paise = txn => Math.round(Math.abs(parseFloat(txn.Amount)) * 100);
const minimumFor = ({ txn, mode }) => onDay(CARD.rates[mode]?.minimum, isoDate(txn['Transaction date']));
const isTooSmall = row => paise(row.txn) < minimumFor(row) * 100;

/** In paise. Same rule as the Excel file: nothing under the minimum, and each transaction is rounded. Refunds count against you. */
function cashbackOn(row) {
    if (!row.mode || isTooSmall(row)) return 0;
    const cashback = paise(row.txn) * CARD.rates[row.mode].percent / 100;
    return (CARD.whole_rupees ? Math.floor(cashback / 100) * 100 : Math.round(cashback)) * (row.txn.Type === 'C' ? -1 : 1) || 0;
}

async function openStatement(data, selections = [], names = ['User']) {
    statement = data;
    people = [...names];
    const codeOf = Object.fromEntries(Object.entries(CARD.rates).map(([code, rate]) => [rate.name, code]));
    // HDFC Bank's statements show what some purchases were paid, which tells us about merchants that aren't on the list yet
    const codePaying = percent => Object.keys(CARD.rates).findLast(code => CARD.rates[code].percent === percent);
    rows = data['Transactions Details'].map((txn, i) => ({
        txn,
        mode: codeOf[selections[i]?.mode] || findMerchant(txn['Transaction Name'], merchantModes) || codePaying(txn['Cashback percent']) || '',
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
        Object.entries(CARD.rates).map(([code, rate]) => h('option', { value: code }, rate.percent ? `${rate.percent}% ${rate.where}` : 'Nothing')));
    row.modeSelect.value = row.mode;
    row.personSelect = h('select', { 'aria-label': `Who paid ${name}`, onchange: () => { row.person = row.personSelect.value; } });
    row.cashback = h('td', { class: 'number cashback' });
    row.node = h('tr', {},
        h('td', { class: 'date' }, txn['Transaction date'].replace(/ \d+$/, '')),
        h('td', {}, printedName(name), mccLines(findMerchant(name, merchantMccs) || [])),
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

const filterFor = row => row.mode ? percentOf(row.mode) : 'missing';
const sum = (items, amount) => items.reduce((total, item) => total + amount(item), 0);

/** What to add under a purchase's cashback, if anything. */
function noteOn(row) {
    const { txn, mode } = row, paidOn = txn['Cashback date']?.replace(/ \d+$/, '');
    if (paidOn) return `${txn.Type === 'C' ? 'taken back' : 'paid'} ${txn['Cashback percent'] === CARD.rates[mode]?.percent ? '' : `${txn['Cashback percent']}% on `}${paidOn}`;
    if (CARD.rates[mode]?.percent && isTooSmall(row)) return `under ${rupees(minimumFor(row))}`;
    return txn.Waiting && cashbackOn(row) ? 'on next statement' : '';
}

/** Recalculates everything that depends on what each purchase earns. Amounts are in paise, so they add up exactly. */
function update() {
    const count = { all: rows.length, missing: 0, ...Object.fromEntries(PERCENTS.map(percent => [percent, 0])) };
    for (const row of rows) {
        const cashback = cashbackOn(row), note = noteOn(row);
        count[filterFor(row)]++;
        row.cashback.replaceChildren(row.mode ? rupees(cashback / 100) : '', ...note ? [h('span', { class: 'note' }, note)] : []);
        row.cashback.classList.toggle('none', !cashback);
        row.node.classList.toggle('is-missing', !row.mode);
    }

    // SBI Card prints one total. HDFC Bank prints every payment, and those for a statement's last purchases come on the next one.
    const payments = statement['Cashback credits'] ?? [], early = payments.filter(payment => payment.Earlier);
    const amountOf = payment => paise(payment) * (payment.Type === 'C' ? 1 : -1);
    const lastDay = rows.map(row => isoDate(row.txn['Transaction date'])).sort().at(-1);
    const limits = CARD.limits.map(({ name, rates, most }) => {
        const percents = rates.map(mode => CARD.rates[mode].percent), limit = (onDay(most, lastDay) ?? Infinity) * 100;
        const mine = rows.filter(row => rates.includes(row.mode)), before = sum(early.filter(payment => percents.includes(payment.Percent)), amountOf);
        const now = sum(mine.filter(row => !row.txn.Waiting), cashbackOn), later = sum(mine.filter(row => row.txn.Waiting), cashbackOn);
        return { label: `${name[0].toUpperCase()}${name.slice(1)}, ${percents[0]}%`, limit, used: before + now, now: Math.min(limit - before, now), later: Math.min(limit, later) };
    });
    const totals = { expected: sum(limits, limit => limit.now), coming: sum(limits, limit => limit.later), earlier: sum(early, amountOf) };
    const received = /\d/.test(statement['Cashback amount'] ?? '') ? Math.round(Number(String(statement['Cashback amount']).replace(/,/g, '')) * 100) : null;

    engravings.result.show(rupees((received ?? totals.expected) / 100));
    $('cardLabel').textContent = received === null ? 'Cashback expected' : 'Cashback received';
    const varies = rows.some(row => !row.mode && findMerchant(row.txn['Transaction Name'], merchantModes) === '');
    const [title, detail] = verdict({ ...totals, received, missing: count.missing, varies });
    $('verdict').textContent = title;
    $('verdictDetail').textContent = detail;
    $('meters').replaceChildren(...limits.map(({ label, limit, used }) => h('div', { class: 'meter' },
        h('p', {}, h('strong', {}, label),
            h('span', {}, limit === Infinity ? rupees(used / 100) : used > limit ? `${rupees(limit / 100)} limit reached` : `${rupees(used / 100)} of ${rupees(limit / 100)}`)),
        limit < Infinity && h('div', { class: 'meter__track', 'aria-hidden': 'true' }, h('div', { class: 'meter__fill', style: `width: ${Math.max(0, Math.min(100, used / limit * 100))}%` })))));

    const active = $('rowFilters').dataset.active || 'all';
    $('rowFilters').replaceChildren(...filterChips({ all: 'All', missing: 'To pick', ...percentLabels }, count, active, filterRows));

    const changes = merchantChanges();
    $('shareBar').hidden = !changes.length;
    $('shareCount').textContent = `${plural(changes.length, 'merchant')} to share.`;
}

/** The headline above the transactions, and the sentences under it. */
function verdict({ expected, received, earlier, coming, missing, varies }) {
    const money = amount => rupees(amount / 100), listsPayments = !!statement['Cashback credits'], got = received - earlier, gap = expected - got;
    const soFar = listsPayments ? ' so far' : '', shows = `You should have earned ${money(expected)}${soFar}. Your statement shows ${money(got)}.`;
    const more = [
        earlier && `The other ${money(earlier)} on it was for your last statement's purchases.`,
        coming && `${money(coming)} more should come on your next statement.`,
        statement.Complete === false && 'Some rows in this PDF couldn\'t be read, so this may be off.',
    ].filter(Boolean);
    const say = (title, ...sentences) => [title, [...sentences, ...more].join(' ')];

    if (missing) {
        const why = varies ? `${CARD.bank} doesn't always pay the same for ${missing === 1 ? 'that merchant' : 'some of those merchants'}.`
            : `${missing === 1 ? 'That merchant isn\'t' : 'Those merchants aren\'t'} on the list yet.`;
        return [`Pick what ${plural(missing, 'purchase')} earned`, `${why} Everything else should have earned ${money(expected + coming)}.`];
    }
    if (received === null) return [`You should get ${money(expected)}`, 'This statement doesn\'t show a cashback amount to compare with.'];
    if (gap === 0 && rows.every(row => row.txn.Waiting)) {
        const when = statement['Paid monthly'] ? `Until April 2026, ${CARD.bank} paid cashback one statement later.` : `${CARD.bank} pays a few days after each purchase.`;
        return [`${money(coming)} should come on your next statement`, `${when}${earlier ? ` The ${money(earlier)} on this one was for the purchases before it.` : ''}`];
    }
    if (gap === 0) return say('Your cashback adds up', `You should have earned ${money(expected)}${soFar}, and that's what your statement shows.`);
    if (Math.abs(gap) < 100) return say('Your cashback adds up', shows);  // banks can round by a few paise
    if (gap < 0) return say(`${money(-gap)} more than expected`, shows);
    return say(`${money(gap)} less than expected`, shows, listsPayments ? 'Purchases below with no payment date can explain a gap.' : 'Purchases on EMI earn nothing, which can explain a gap.');
}

/** Rows stay put while you edit them. They are only filtered again when you pick a filter. */
function filterRows(key) {
    $('rowFilters').dataset.active = key;
    for (const row of rows) row.node.hidden = key !== 'all' && filterFor(row) !== key;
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
    const selections = rows.map(row => ({ mode: CARD.rates[row.mode]?.name || '', done_by: row.person }));
    save(new Blob([JSON.stringify({ ...statement, _card: CARD.id, _savedSelections: selections, _doneByOptions: people }, null, 2)], { type: 'application/json' }), 'json');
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
                card: CARD.id,
                transactions: rows.map(row => ({ ...row.txn, mode: CARD.rates[row.mode].name, done_by: row.person })),
                cashback: statement['Cashback amount'] || 0,
                payments: statement['Cashback credits'],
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
        if (!mode || known === '' || lettersIn(name) < 3 || changes.has(name.toLowerCase())) continue;
        // Where the list has every way a brand is printed, one it doesn't have yet is worth sharing too
        const isNew = !known || (CARD.brands && !merchantModes.some(([entry]) => bare(entry) === bare(name)));
        if (mode !== known || isNew) changes.set(name.toLowerCase(), { merchant_name: name, mode, known: mode === known ? null : known, action_type: isNew ? 'new' : 'update' });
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
    $('shareList').replaceChildren(...changes.map(change => h('li', {}, printedName(change.merchant_name),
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
        await post('/save-merchant-changes', { card: CARD.id, changes });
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
        const data = await (await fetch(`${BASE}/api/merchants/all?card=${CARD.id}`)).json();
        if (!data.success) throw new Error(data.error);
        // Most have one mode. A brand's last entry has parts instead of a name, and stands for every other name with one of those in it.
        directory = data.merchants.map(merchant => ({ ...merchant, modes: [merchant.mode].flat() }))
            .filter(merchant => (merchant.parts || lettersIn(merchant.name) >= 3) && merchant.modes.every(mode => mode in CARD.rates));
        search();
    } catch {
        $('merchantsBody').replaceChildren(h('tr', {}, h('td', { colspan: 3, class: 'empty' }, 'Could not load the merchants. ', h('button', { class: 'link', type: 'button', onclick: loadDirectory }, 'Try again'))));
    }
}

const listOf = (names, type = 'conjunction') => new Intl.ListFormat('en-GB', { type }).format(names);  // "Ola, Uber and Zoom"
const countOf = merchants => merchants.filter(merchant => !merchant.parts).length || merchants.length;
const textOf = merchant => tidy([merchant.name, merchant.brand, ...merchant.parts ?? []].join(' '));
const modesOfCode = code => code in excludedFor ? ['NO'] : !CARD.selected || code in selectedFor ? ['ON', 'OFF'] : ['OFF'];
const rateOfCode = code => CARD.rates[modesOfCode(code)[0]].percent;
const sitesFor = code => (selectedFor[code] ?? []).flatMap(group => group.sites ?? []);
const wordsFor = code => tidy([...mccs[code], excludedFor[code], ...(selectedFor[code] ?? []).map(group => group.category), ...sitesFor(code)].join(' '));

/** "5% online or 1% offline" */
function earningsOf(code) {
    const modes = modesOfCode(code);
    if (modes.length > 1) return modes.map(mode => `${percentOf(mode)} ${CARD.rates[mode].where}`).join(' or ');
    return `${percentOf('OFF')}, or ${percentOf('ON')} on sites such as ${listOf(CARD.always.slice(0, 2))}`;
}

function search(keepPanel = false) {
    if (!directory) return;
    const query = tidy($('searchInput').value), words = query.split(' '), isCode = /^\d{3,4}$/.test(query);
    let found = directory.filter(merchant => textOf(merchant).includes(query) || merchant.mcc.includes(query)
        || (query.length > 9 && bare(merchant.name).includes(bare(query))));  // older statements have a space before the city
    const codes = !query || !CARD.excluded ? [] : Object.keys(mccs).filter(code => {
        if (/^\d+$/.test(query)) return code.startsWith(query);
        const about = wordsFor(code);
        return words.every(word => about.includes(word) || about.includes(word.replace(/y$/, 'ies')));  // "pharmacy" finds "Pharmacies"
    });
    // A name copied from a statement can be longer than the one on the list. The longest match wins, as it does for statements.
    if (!found.length && !codes.length) {
        const match = findMerchant(query, directory.flatMap(merchant => (merchant.parts ?? [merchant.name]).map(name => [tidy(name), merchant])).sort(longestFirst));
        if (match) found = [match];
    }
    if (!keepPanel && query) panel = isCode || (!found.length && codes.length) ? 'codes' : 'merchants';

    const groups = { all: found, ...Object.fromEntries(PERCENTS.map(percent => [percent, found.filter(m => m.modes.map(percentOf).includes(percent))])), review: found.filter(m => m.status === 'pending' || m.has_pending_update) };
    if (!groups[rateFilter].length) rateFilter = 'all';
    matches = groups[rateFilter];
    shownCount = PAGE;

    $('merchantCount').textContent = countOf(found).toLocaleString('en-IN');
    $('codeCount').textContent = (query ? codes.length : Object.keys(mccs).length).toLocaleString('en-IN');
    $('showMerchants').setAttribute('aria-pressed', panel === 'merchants');
    $('showCodes').setAttribute('aria-pressed', panel === 'codes');
    $('merchantsPanel').hidden = $('rateFilters').hidden = $('addMerchant').hidden = panel !== 'merchants';
    $('codesPanel').hidden = panel !== 'codes';
    const labels = { all: 'All', ...percentLabels, review: 'In review' };
    const counts = Object.fromEntries(Object.entries(groups).map(([key, group]) => [key, countOf(group)]));
    $('rateFilters').replaceChildren(...found.length ? filterChips(labels, counts, rateFilter, key => { rateFilter = key; search(true); }) : []);

    renderMerchants();
    renderCodes(query, codes);
    answer(query, found, codes);
    history.replaceState(null, '', query ? `#lookup/${encodeURIComponent(query)}` : '#lookup');
}

function answer(query, found, codes) {
    const rates = panel === 'codes' ? codes.map(rateOfCode) : found.flatMap(merchant => merchant.modes.map(mode => CARD.rates[mode].percent));
    const low = Math.min(...rates), high = Math.max(...rates), count = countOf(found);
    const all = plural(countOf(directory), CARD.brands ? 'merchant name' : 'merchant');
    let text = !CARD.excluded ? `${all} so far. Add the ones on your statements to help others.`
        : `${all} ${CARD.list ? 'so far' : 'as reported by cardholders'}, and ${CARD.bank}'s rules for ${Object.keys(mccs).length} MCCs.`;
    if (query && !rates.length) text = 'Nothing matches. Try the name as it\'s printed on your statement.';
    else if (query && panel === 'merchants') {
        text = count === 1 ? (low === high ? `The one match earns ${high ? `${high}%` : 'nothing'}.` : `The one match has earned both ${low}% and ${high}%.`)
            : low === high ? `All ${count} matches earn ${high ? `${high}%` : 'nothing'}.`
            : `${count} matches, earning from ${low}% to ${high}%. Compare the name on your statement.`;
    } else if (query) {
        const excluded = codes.filter(code => code in excludedFor).length, selected = codes.filter(code => code in selectedFor).length;
        const some = [[excluded, excluded === 1 ? 'earns nothing' : 'earn nothing'], [selected, `can earn ${percentOf('ON')}`]].filter(([count]) => count);
        text = codes.length === 1 ? (excluded ? `${codes[0]} earns nothing. ${CARD.bank} excludes it under “${excludedFor[codes[0]]}”.` : `${codes[0]} earns ${earningsOf(codes[0])}.`)
            : excluded === codes.length ? `None of the ${codes.length} matching codes earn cashback.`
            : !excluded && (!selected || selected === codes.length) ? `All ${codes.length} matching codes earn ${earningsOf(codes[0])}.`
            : `${codes.length} codes match. ${listOf(some.map(([count, earns], i) => `${count}${i ? '' : ' of them'} ${earns}`))}.`;
    }
    $('answer').textContent = text;
    engravings.lookup.show(!query ? `${CARD.best}%` : !rates.length ? '?' : low === high ? `${high}%` : `${low}–${high}%`);
}

function merchantRow(merchant) {
    const { name, parts, brand, seen_on: bank, modes } = merchant, hasNames = directory.some(other => other.brand === brand && other.name);
    return h('tr', {},
        h('td', {}, parts ? `Any ${hasNames ? 'other ' : ''}name with ${listOf(parts, 'disjunction')}` : printedName(name),
            bank && bank !== CARD.bank && h('span', { class: 'tag' }, bank), mccLines(merchant.mcc),
            merchant.status === 'pending' && h('span', { class: 'note' }, 'New, waiting for review'),
            merchant.has_pending_update && h('span', { class: 'note' }, 'A change is waiting for review')),
        h('td', {}, modes.flatMap((mode, i) => [i > 0 && ' or ', rateLabel(mode)]), modes.length === 1 && ` ${CARD.rates[modes[0]].where}`),
        h('td', {}, !parts && h('button', { class: 'link', type: 'button', 'aria-label': `Suggest a change to ${name}`, onclick: () => openSuggest(merchant) }, 'Suggest a change')));
}

function renderMerchants() {
    const list = matches.slice(0, shownCount).flatMap((merchant, i) => [
        merchant.brand !== matches[i - 1]?.brand && h('tr', { class: 'group' }, h('th', { colspan: 3, scope: 'rowgroup' }, merchant.brand ?? 'Other merchants',
            merchant.modes.length > 1 && h('span', { class: 'note' }, `${CARD.bank} has paid both ${listOf(merchant.modes.map(percentOf))}, depending on the purchase.`))),
        merchantRow(merchant)]).filter(Boolean);
    $('merchantsBody').replaceChildren(...list.length ? list : [h('tr', {}, h('td', { colspan: 3, class: 'empty' }, 'No merchant matches. ', h('button', { class: 'link', type: 'button', onclick: () => openSuggest() }, 'Add it')))]);
    $('moreMerchants').hidden = matches.length <= shownCount;
}

function renderCodes(query, codes) {
    $('codeRules').hidden = !!query;
    $('codesTable').hidden = !query;
    codes.sort((a, b) => rateOfCode(a) - rateOfCode(b) || a.localeCompare(b));
    $('codesBody').replaceChildren(...codes.length ? codes.map(code => {
        const modes = modesOfCode(code), sites = sitesFor(code), kindOf = mode => mode === 'NO' ? excludedFor[code] : modes.length > 1 ? CARD.rates[mode].where : '';
        return h('tr', {}, h('td', {}, code),
            h('td', {}, mccs[code][0], sites.length > 0 && h('span', { class: 'note' }, `${percentOf('ON')} on ${listOf(sites)}`)),
            h('td', {}, modes.flatMap(mode => [rateLabel(mode), h('span', { class: 'kind' }, ` ${kindOf(mode)}  `)])));
    }) : [h('tr', {}, h('td', { colspan: 3, class: 'empty' }, 'No MCC matches.'))]);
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
    if (merchant?.modes.length === 1) $('suggestForm').elements.mode.value = merchant.modes[0];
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
        : suggesting?.modes.every(known => known === mode) && (!mcc || suggesting.mcc.includes(mcc)) ? 'The list already says that. Change what it earns, or add an MCC.' : '';
    $('suggestError').textContent = problem;
    $('suggestError').hidden = !problem;
    if (problem) return;
    const button = form.querySelector('[type=submit]');
    button.disabled = true;
    try {
        await post('/save-merchant-changes', { card: CARD.id, changes: [{ merchant_name: name, mode, mcc, action_type: suggesting ? 'update' : 'new' }] });
        if (suggesting) suggesting.has_pending_update = true;
        else directory.unshift({ name, modes: [mode], mcc: mcc ? [mcc] : [], status: 'pending' });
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

const opened = sentHere();
if (opened) {
    loaded.then(() => openStatement(...opened)).then(() => toast(`This is a statement for the ${CARD.short} card, so it opened here.`));
} else followLink();
