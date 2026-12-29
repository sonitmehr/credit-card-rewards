/*
 * The Contribute page: finds the merchants on a statement that its card's list doesn't have, and sends the ones people pick.
 * The statement is read right here in the browser. After the page has loaded, only send() talks to the server.
 */

const NOT_LOADED = 'Part of this page didn\'t load. Check your connection, then reload the page.';
const GROUPS = {
    spelling: ['New spellings of merchants we know'],
    new: ['New merchants'],
    changed: ['Paid differently from the list'],
    personal: ['Could be personal', 'We can\'t tell if these are companies. A local shop, a doctor or a person\'s name can say something about you, so they only go if you tick them.'],
};
const engravings = { hero: new Engraving($('heroEngraving')), result: new Engraving($('resultEngraving')) };
const lists = {};  // what each card's list has, by card
let card = null;   // the one the open statement is for
let rows = [];     // the names worth sharing, from sortMerchants(), and whether each is ticked: isOn

// Everything it takes to read a statement, so that works without a connection too
const ready = Promise.all([
    loadPdfReader(PDF_READER),
    ...Object.keys(CARDS).map(async id => { lists[id] = prepareList(await (await fetch(`${BASE}/get-merchants-map?card=${id}`)).json()); }),
]).catch(() => { throw new Error(NOT_LOADED); });
ready.then(() => 'Ready. You can turn off your internet now, and it still works.', error => error.message).then(text => { $('readiness').textContent = text; });

/* ---------- Opening a statement ---------- */

onStatement(async (file, password) => {
    await ready;
    const { rows: purchases, cards, isSure } = readStatement(await textOfPdf(file, password), Object.values(CARDS));
    const chosen = isSure ? cards[0] : await askForCard(cards);
    if (!chosen) throw new Error(`These are the only cards here so far: ${Object.values(CARDS).map(({ short }) => short).join(', ')}.`);
    clearForm();  // the statement and its password aren't needed any more
    await showView('results', () => {
        wear(chosen);
        showNames(sortMerchants(purchases, chosen, lists));
    });
    $('title').focus({ preventScroll: true });
}, engravings.hero);

/** Asks which card a statement is for. Gives nothing if it's another one. */
function askForCard(cards) {
    const dialog = $('cardDialog');
    $('cardChoices').replaceChildren(...cards.map(({ id, name }) => h('button', { class: 'button button--quiet', type: 'button', onclick: () => dialog.close(id) }, name)));
    dialog.returnValue = '';
    dialog.showModal();
    return new Promise(resolve => dialog.addEventListener('close', () => resolve(CARDS[dialog.returnValue]), { once: true }));
}

/** Gives the page the colour of the card whose statement is open. If none is, that's the first card's. */
function wear(chosen) {
    card = chosen;
    const { id, color } = card ?? Object.values(CARDS)[0];
    document.body.dataset.card = id;
    document.body.style.setProperty('--card', color);
    document.querySelector('.cards [aria-current]')?.removeAttribute('aria-current');
    if (!card) return;
    const link = document.querySelector(`.cards [data-card="${id}"]`);
    link.setAttribute('aria-current', 'page');
    $('cardName').textContent = card.short;
    $('listLink').textContent = `See the ${card.short} list`;
    $('listLink').href = `${link.href}#lookup`;
}

$('startOver').addEventListener('click', () => showView('start', () => {
    rows = [];
    $('findsBody').replaceChildren();
    wear(null);
}));

/* ---------- Picking names ---------- */

function showNames({ rows: found, listed }) {
    rows = found.map(row => ({ ...row, isOn: row.group !== 'personal' }));
    const added = rows.filter(row => row.group !== 'changed').length;
    const others = listed ? `The other ${listed === 1 ? 'merchant on it is' : `${listed} merchants on it are`} already on the list.` : '';
    say(rows.length, rows.length === 1 ? 'New name' : 'New names', added ? `We found ${plural(added, 'new name')}` : rows.length ? `We found ${plural(rows.length, 'different rate')}` : 'Nothing new on this statement',
        rows.length ? `Nothing has been sent. Tick the names you want to share, and check what each one earned. ${others}`
        : listed ? `The ${card.short} list already has every merchant on it, so there's nothing to send.` : 'It only has fees and charges on it, so there\'s nothing to send.');
    $('listedCount').textContent = listed;
    $('findsBody').replaceChildren(...Object.entries(GROUPS).flatMap(([group, [title, why]]) => {
        const members = rows.filter(row => row.group === group);
        return members.length ? [h('tr', { class: 'group' }, h('th', { colspan: 3, scope: 'rowgroup' }, title, why && h('span', { class: 'note' }, why))), ...members.map(buildRow)] : [];
    }));
    update();
}

/** What the page says about the open statement. */
function say(number, label, title, detail) {
    engravings.result.show(String(number));
    $('countLabel').textContent = label;
    $('title').textContent = title;
    $('detail').textContent = detail;
    $('picking').hidden = !rows.length;
    $('listLink').hidden = !!rows.length;  // it would lead away from unsent names
}

const percentAt = mode => `${card.rates[mode].percent}%`;

function buildRow(row, i) {
    const about = { spelling: `Another spelling of ${row.like}`, changed: `The list says ${row.known && percentAt(row.known)}` }[row.group] ?? (row.like && `Looks a bit like ${row.like}`);
    const id = `${row.group}${i}`;
    row.tick = h('input', { type: 'checkbox', id, checked: row.isOn, onchange: () => { row.isOn = row.tick.checked; update(); } });
    row.select = h('select', { class: 'select', 'aria-label': `What ${row.name} earned`, onchange: () => { Object.assign(row, { mode: row.select.value, from: 'you' }); update(); } },
        h('option', { value: '' }, 'Choose…'), Object.entries(card.rates).map(([mode, rate]) => h('option', { value: mode }, rate.percent ? `${rate.percent}% ${rate.where}` : 'Nothing')));
    row.select.value = row.mode;
    row.reason = h('span', { class: 'note' });
    row.node = h('tr', {}, h('td', {}, row.tick), h('td', {}, h('label', { class: 'name', for: id }, row.name), about && h('span', { class: 'note' }, about)), h('td', {}, row.select, row.reason));
    return row.node;
}

const picked = () => rows.filter(row => row.isOn && row.mode);

/** Everything that's sent, and nothing else. */
function message() {
    const changes = picked().map(({ name, mode, from, like, isUpdate }) => ({ merchant_name: name, mode, action_type: isUpdate ? 'update' : 'new', rate_from: from, ...like && { like } }));
    return { card: card.id, changes };
}

function update() {
    const reasons = { bank: `${card.bank} paid this`, list: 'As on the list' };
    for (const row of rows) {
        row.select.disabled = !row.isOn;
        row.reason.textContent = reasons[row.from] ?? '';
        row.node.classList.toggle('is-missing', row.isOn && !row.mode);
        row.node.classList.toggle('is-off', !row.isOn);
    }
    const count = picked().length, missing = rows.filter(row => row.isOn && !row.mode).length;
    $('sendCount').textContent = count ? `${plural(count, 'name')} to send.` : missing ? '' : 'Nothing ticked.';
    $('sendHint').textContent = !navigator.onLine ? 'You\'re offline. Connect again to send.' : missing ? `${count ? `${missing} more` : plural(missing, 'name')} need${missing === 1 ? 's' : ''} a rate.` : '';
    $('sendBtn').disabled = !count || !navigator.onLine;
    $('message').textContent = JSON.stringify(message(), null, 2);
}
for (const change of ['online', 'offline']) addEventListener(change, () => { if (card) update(); });

/* ---------- Sending them ---------- */

$('sendBtn').addEventListener('click', async function send() {
    const count = picked().length;
    $('sendBtn').disabled = true;
    try {
        await post('/save-merchant-changes', message());
        rows = [];
        say(count, 'Sent', `Thank you. ${plural(count, 'name')} sent`, `${count === 1 ? 'It joins' : 'They join'} the ${card.short} list once an admin has checked ${count === 1 ? 'it' : 'them'}.`);
        scrollTo(0, 0);
        $('title').focus({ preventScroll: true });
    } catch (error) {
        toast(error.message, true);
        update();
    }
});
