/*
 * What the bar on a page and the window behind the icon both use: the answer for a merchant, a field to type a merchant's name, and which card is yours.
 * The field is the extension's own. Nothing here looks at the page or at its fields.
 */

function make(tag, className = '', ...children) {
    const node = Object.assign(document.createElement(tag), { className });
    node.append(...children);
    return node;
}

function makeButton(className, text, onClick) {
    const button = Object.assign(make('button', className, text), { type: 'button' });
    button.addEventListener('click', onClick);
    return button;
}

/** "SAMPLE SHOES will fetch 5% cashback", and below it when that was last tested. */
function answerParts({ name, says, rate, paysBack, tested, detail }) {
    const line = make('p', 'line', make('span', '', make('b', '', name), ` ${says} `), make('strong', paysBack ? 'rate back' : 'rate', rate));
    line.setAttribute('role', 'status');
    return [line, make('p', 'detail', make('b', '', tested), ` ${detail}`)];
}

/* ---------- Your card ---------- */

/** The last four digits of cards you said are your CASHBACK SBI Card, and of others. They stay in this browser. */
const knownCards = () => chrome.storage.local.get({ mine: [], others: [] });

async function rememberCard(digits, isMine) {
    const { mine, others } = await knownCards(), without = list => list.filter(known => known !== digits);
    await chrome.storage.local.set(isMine ? { mine: [...without(mine), digits], others: without(others) } : { mine: without(mine), others: [...without(others), digits] });
}

/** Whether a page is for the CASHBACK SBI Card, or null if we have to ask. Once we know your card, every other one is somebody else's or another bank's. */
function isMyCard(digits, { mine, others }) {
    if (!digits) return null;
    return mine.includes(digits) || (mine.length || others.includes(digits) ? false : null);
}

/** Asks if the page is for the CASHBACK SBI Card, because the rates only hold for that one. The answer is remembered if the page shows the card's last digits. */
function cardQuestion(digits, { mine }, onYes, onNo) {
    const answer = (isMine, then) => async () => {
        if (digits) await rememberCard(digits, isMine);
        then();
    };
    const title = make('p', 'title', digits ? `Is the card ending ${digits} your CASHBACK SBI Card?` : `Paying with your ${mine.length ? `card ending ${mine.join(' or ')}` : 'CASHBACK SBI Card'}?`);
    title.setAttribute('role', 'status');
    return [title, make('p', 'detail', digits ? 'Cashback check only works for that card. It remembers your answer in this browser.' : "This page doesn't say which card it's for."),
        make('div', 'choices', makeButton('choice yes', 'Yes', answer(true, onYes)), makeButton('choice', 'No', answer(false, onNo)))];
}

/* ---------- Typing a name ---------- */

/** A field that lists matching merchants while you type. onPick gets the answer for the one you choose. */
function nameField(onPick) {
    const field = Object.assign(make('input'), { type: 'text', placeholder: 'Merchant name', maxLength: 100, autocomplete: 'off', spellcheck: false });
    const matches = make('div', 'matches'), form = make('form', 'ask', field, matches);
    let first = null;
    field.setAttribute('aria-label', 'Merchant name');
    matches.setAttribute('aria-live', 'polite');

    const row = answer => {
        const button = makeButton('', '', () => onPick(answer));
        button.replaceChildren(make('span', '', answer.name), make('b', `tag tag${parseInt(answer.short) || ''}`, answer.short), make('small', '', answer.day));
        return button;
    };

    field.addEventListener('input', async () => {
        const typed = field.value.trim();
        first = null;
        if (/^\d[\d\s-]*$/.test(typed)) {  // probably the OTP
            if (typed.length > 3) field.value = '';
            return matches.replaceChildren(make('p', '', "Type the merchant's name here, not your OTP."));
        }
        const found = typed.length > 2 ? await chrome.runtime.sendMessage({ typed }).catch(() => null) : { answers: [] };
        if (typed !== field.value.trim()) return;  // you typed on while this was looked up
        if (!found) return matches.replaceChildren(make('p', '', 'The extension was updated, so it only works on pages opened after that.'));
        first = found.answers[0];
        const note = found.more ? `${found.more} more. Keep typing to narrow it down.` : typed.length > 2 && !first ? 'Nobody has reported this name yet.' : '';
        matches.replaceChildren(...found.answers.map(row), ...note ? [make('p', '', note)] : []);
    });
    form.addEventListener('submit', event => {
        event.preventDefault();
        if (first) onPick(first);
    });
    return form;
}
