/* The window behind the extension's icon: the answer for the OTP page in this tab, if there is one, and a field to look up any merchant. */

const $ = id => document.getElementById(id);

/** What page.js sees in this tab, or nothing if it isn't an OTP page. A shop can show the bank's page in a frame inside its own. */
async function otpPageInTab() {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    return chrome.tabs.sendMessage(tab.id, { ask: 'page' }).catch(() => null);
}

const report = ({ address, characters, name, fields, lines }) => [
    `${chrome.runtime.getManifest().name} ${chrome.runtime.getManifest().version}`, address, `${characters} characters`,
    `Merchant: ${name || 'not found'}`, `Fields: ${fields.join(', ') || 'none'}`, ...lines.map(line => `  ${line}`),
].join('\n');

/** The answer for the page in this tab, once we know that it's for the right card. */
async function showPage(page) {
    const { name, digits } = page, cards = await knownCards(), isMine = isMyCard(digits, cards);
    const answer = async () => $('page').replaceChildren(...name ? answerParts(await chrome.runtime.sendMessage({ name }))
        : [make('p', 'title', "There's no merchant name on this page"), make('p', 'detail', "Type the one in your OTP message below. Or finish paying on the bank's website, which shows it.")]);
    const otherCard = () => $('page').replaceChildren(make('p', 'title', 'This page is for another card'), make('p', 'detail', `Cashback check only works for the CASHBACK SBI Card.${digits ? ` You're paying with the card ending ${digits}.` : ''}`),
        makeButton('link', "It's my CASHBACK SBI Card", async () => { if (digits) await rememberCard(digits, true); showCard(); answer(); }));
    if (isMine) await answer();
    else if (isMine === false) otherCard();
    else $('page').replaceChildren(...cardQuestion(digits, cards, () => { showCard(); answer(); }, otherCard));
    $('page').hidden = $('report').hidden = false;
    $('hint').hidden = true;
    $('details').value = report(page);
}

/** Which card it works for, with a way to start over, such as when the bank sends you a new one. */
async function showCard() {
    const { mine } = await knownCards();
    $('card').hidden = !mine.length;
    $('card').replaceChildren(`Works for your card ending ${mine.join(' and ')}. `, makeButton('link', 'Forget it', async () => { await chrome.storage.local.clear(); showCard(); }));
}

async function start() {
    const day = new Date(LIST_DATE).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' }), found = make('div');
    const field = nameField(answer => { field.querySelector('.matches').replaceChildren(); found.replaceChildren(...answerParts(answer)); });
    field.addEventListener('input', () => found.replaceChildren());
    $('lookup').append(field, found);
    $('about').textContent = `${LIST.length} merchants, as of ${day}. Independent, not made by SBI Card.`;
    showCard();
    const page = await otpPageInTab();
    if (page) await showPage(page);
}

$('copy').addEventListener('click', async () => {
    await navigator.clipboard.writeText($('details').value);
    $('copy').textContent = 'Copied';
});
start();
