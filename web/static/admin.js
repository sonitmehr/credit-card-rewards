/* The admin page: approve or reject the merchants and changes that people suggested. */

const BATCH = 20;  // changes sent at a time, so a long list never runs past the server's time limit
const KINDS = { all: 'All', new: 'New', update: 'Changes' };
const RATE_FROM = { bank: 'paid by the bank', list: 'same as the one it\'s like', you: 'picked by the sender' };
const engraving = new Engraving($('countEngraving'));

let waiting = APPROVALS;
let kind = 'all', page = 0, busy = false;
const selected = new Set();

const date = iso => iso ? new Date(iso).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' }) : '';
const rate = (item, mode) => mode in CARDS[item.card].rates ? rateLabel(mode, CARDS[item.card]) : mode;
const wordsIn = item => tidy([item.name, item.like, item.mcc, item.covers, item.by, CARDS[item.card].short, CARDS[item.card].rates[item.mode]?.name].join(' '));

/** The rows on this page, and everything that matches the search and filter. */
function visible() {
    const query = tidy($('searchInput').value);
    const found = waiting.filter(item => wordsIn(item).includes(query));
    const matches = found.filter(item => kind === 'all' || item.kind === kind);
    const size = Number($('pageSize').value) || matches.length || 1;  // "All" isn't a number
    page = Math.max(0, Math.min(page, Math.ceil(matches.length / size) - 1));
    return { found, matches, size, rows: matches.slice(page * size, (page + 1) * size) };
}

function render() {
    const { found, matches, size, rows } = visible();
    engraving.show(String(waiting.length));
    $('title').textContent = waiting.length ? `${plural(waiting.length, 'change')} to review` : 'Nothing to review';
    $('answer').textContent = waiting.length ? 'Approved changes go live for everyone straight away.' : 'Suggestions from visitors and the daily sheet sync show up here.';
    $('searchBox').hidden = $('list').hidden = !waiting.length;

    const counts = { all: found.length, new: 0, update: 0 };
    for (const item of found) counts[item.kind]++;
    $('kindFilters').replaceChildren(...filterChips(KINDS, counts, kind, key => { kind = key; page = 0; render(); }));

    $('approvalsBody').replaceChildren(...rows.length ? rows.map(buildRow) : [h('tr', {}, h('td', { colspan: 5, class: 'empty' }, 'Nothing matches.'))]);
    $('pager').hidden = matches.length <= size;
    $('pageRange').textContent = `${page * size + 1}–${page * size + rows.length} of ${matches.length}`;
    $('previousPage').disabled = busy || page === 0;
    $('nextPage').disabled = busy || (page + 1) * size >= matches.length;
    renderSelection();
}

function buildRow(item) {
    const select = h('input', { type: 'checkbox', checked: selected.has(item.id), disabled: busy, 'aria-label': `Select ${item.name}`, onchange: () => toggle([item], select.checked) });
    return h('tr', {},
        h('td', {}, select),
        h('td', {}, h('span', { class: 'name' }, item.name), item.like && h('span', { class: 'note' }, `Like ${item.like}`), item.mcc && mccLine(item.mcc, item.covers)),
        h('td', {}, item.current && item.current !== item.mode && [rate(item, item.current), ' → '], rate(item, item.mode), item.rate_from && ` ${RATE_FROM[item.rate_from]}`,
            h('span', { class: 'note' }, `${CARDS[item.card].short}${item.kind === 'new' ? ', new' : ''}`)),
        h('td', { class: 'date' }, date(item.at), h('span', { class: 'note' }, `${item.by}${item.times > 1 ? `, ${item.times} times` : ''}`)),
        h('td', {}, h('div', { class: 'actions' },
            h('button', { class: 'button button--quiet button--small', type: 'button', disabled: busy, 'aria-label': `Reject ${item.name}`, onclick: () => decideOne(item, 'reject') }, 'Reject'),
            h('button', { class: 'button button--small', type: 'button', disabled: busy, 'aria-label': `Approve ${item.name}`, onclick: () => decideOne(item, 'approve') }, 'Approve'))));
}

/* ---------- Selecting ---------- */

function toggle(items, on) {
    for (const item of items) on ? selected.add(item.id) : selected.delete(item.id);
    renderSelection();
}

function renderSelection(progress = '') {
    const { rows } = visible(), chosen = rows.filter(item => selected.has(item.id)).length;
    $('selectPage').checked = rows.length > 0 && chosen === rows.length;
    $('selectPage').indeterminate = chosen > 0 && chosen < rows.length;
    $('selectPage').disabled = busy;
    $('bulkBar').hidden = !selected.size;
    $('selectedCount').textContent = progress || `${selected.size} selected`;
    $('clearSelection').hidden = busy;
    document.querySelectorAll('[data-bulk]').forEach(button => { button.disabled = busy; });
}

$('selectPage').addEventListener('change', event => {
    toggle(visible().rows, event.target.checked);
    render();
});
$('clearSelection').addEventListener('click', () => {
    selected.clear();
    render();
});

/* ---------- Approving and rejecting ---------- */

async function decide(ids, action) {
    const done = [], failed = [], doing = action === 'approve' ? 'Approving' : 'Rejecting';
    let problem = '';
    busy = true;
    render();
    try {
        for (let start = 0; start < ids.length; start += BATCH) {
            const batch = ids.slice(start, start + BATCH);
            if (ids.length > 1) renderSelection(`${doing} ${start + batch.length} of ${ids.length}…`);
            const reply = await post('/admin/bulk-action', { ids: batch, action });
            failed.push(...reply.failed);
            done.push(...batch.filter(id => !reply.failed.includes(id)));
        }
    } catch (error) {
        problem = error.message;
    }
    busy = false;
    waiting = waiting.filter(item => !done.includes(item.id));
    done.forEach(id => selected.delete(id));
    render();
    if (failed.length) problem = `${plural(failed.length, 'change')} could not be saved. Try again.`;
    const success = done.length ? `${action === 'approve' ? 'Approved' : 'Rejected'} ${plural(done.length, 'change')}.` : '';
    toast(`${success} ${problem}`.trim(), !!problem);
}

async function decideOne(item, action) {
    const position = visible().rows.indexOf(item);
    await decide([item.id], action);
    // Carry on from the row that took its place
    const body = $('approvalsBody');
    (body.rows[position] ?? body.rows[body.rows.length - 1])?.querySelector(`button[aria-label^="${action === 'approve' ? 'Approve' : 'Reject'}"]`)?.focus();
}

let confirmed = null;
document.querySelectorAll('[data-bulk]').forEach(button => button.addEventListener('click', () => {
    const ids = [...selected], approving = button.dataset.bulk === 'approve';
    $('confirmTitle').textContent = `${approving ? 'Approve' : 'Reject'} ${plural(ids.length, 'change')}?`;
    $('confirmText').textContent = approving ? 'They go live for everyone straight away.' : 'They leave this list, and the daily sheet sync won\'t suggest them again.';
    $('confirmYes').textContent = `${approving ? 'Approve' : 'Reject'} ${ids.length}`;
    confirmed = () => decide(ids, button.dataset.bulk);
    $('confirmDialog').showModal();
}));
$('confirmYes').addEventListener('click', () => {
    $('confirmDialog').close();
    confirmed();
});

/* ---------- Searching and paging ---------- */

$('searchInput').addEventListener('input', () => { page = 0; render(); });
$('pageSize').addEventListener('change', () => { page = 0; render(); });
$('previousPage').addEventListener('click', () => { page--; render(); scrollTo(0, 0); });
$('nextPage').addEventListener('click', () => { page++; render(); scrollTo(0, 0); });

render();
