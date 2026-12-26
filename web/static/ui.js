/* Small helpers shared by every page. */

const $ = id => document.getElementById(id);

// "name" is what the server and saved files call each mode
const MODES = {
    ON: { name: 'Online', style: 'rate--on', where: 'online' },
    OFF: { name: 'Offline', style: 'rate--off', where: 'offline' },
    NO: { name: 'Not Eligible', style: 'rate--no', where: '' },
};

/** Creates an element. Text is always added as text, so merchant names can't inject HTML. */
function h(tag, attributes = {}, ...children) {
    const node = document.createElement(tag);
    for (const [name, value] of Object.entries(attributes)) {
        if (name.startsWith('on')) node.addEventListener(name.slice(2), value);
        else if (value === true) node.setAttribute(name, '');
        else if (value !== false && value != null) node.setAttribute(name, value);
    }
    node.append(...children.flat().filter(child => child != null && child !== false));
    return node;
}

/** Lower case with single spaces, for comparing names. Names copied from bank records can have extra spaces that statements don't. */
const tidy = text => text.trim().toLowerCase().replace(/\s+/g, ' ');

const plural = (count, word) => `${count.toLocaleString('en-IN')} ${word}${count === 1 ? '' : 's'}`;
const rateLabel = mode => h('span', { class: `rate ${MODES[mode].style}` }, `${CARD.rates[mode]}%`);
const mccLine = (code, covers = '') => h('span', { class: 'note' }, h('b', {}, code), ` ${covers}`);

/** Buttons that narrow a list, each with its count. Choices nothing matches are left out. */
function filterChips(labels, counts, active, choose) {
    return Object.entries(labels).filter(([key]) => counts[key] || key === active)
        .map(([key, label]) => h('button', { type: 'button', 'aria-pressed': String(key === active), onclick: () => choose(key) }, label, h('span', {}, String(counts[key]))));
}

/** A short message at the bottom of the page. A new one replaces the last. */
function toast(message, isError = false) {
    const note = h('p', { class: isError ? 'toast toast--error' : 'toast' }, message);
    $('toasts').replaceChildren(note);
    setTimeout(() => note.remove(), isError ? 9000 : 6000);
}

/** Sends JSON and returns the reply. Throws with the server's own message if it refuses. */
async function post(path, body) {
    let response;
    try {
        response = await fetch(BASE + path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body ?? {}) });
    } catch {
        throw new Error('Could not reach the server. Check your connection and try again.');
    }
    const reply = await response.json().catch(() => ({}));
    if (!response.ok || !reply.success) throw new Error(reply.error || 'Something went wrong on the server. Try again in a minute.');
    return reply;
}

// Dialogs close when you click outside them, or on a button marked data-close
document.querySelectorAll('dialog').forEach(dialog => dialog.addEventListener('click', event => {
    if (event.target === dialog || event.target.matches('[data-close]')) dialog.close();
}));
