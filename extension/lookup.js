/*
 * What people earned at a merchant, by the name on the bank's OTP page or one that you type.
 * The list has names from statements, such as "RAZ*GOIBIBO MUMBAI IN". The OTP page leaves out the city, and sometimes the spaces, the "*" or the payment company in front.
 * Uses the functions in merchants.js, which is the website's own.
 */

const tidy = text => text.trim().toLowerCase().replace(/\s+/g, ' ');  // the same as in the website's ui.js
const squash = text => text.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '');

const CARD_NAME = 'CASHBACK SBI Card';
const PERCENT = { ON: '5%', OFF: '1%', NO: '0%' };
const MOST_MATCHES = 4;  // more wouldn't fit in the small windows that some shops use

/** Prepares the list for answerFor() and search(). Each entry has a name, a rate, and the date of the newest report of that rate, if there is one. */
function prepareEntries(list) {
    return list.filter(([name]) => lettersIn(name) >= 3).map(([name, mode, date]) => {
        const printed = name.replace(/^otp(?: page)? ?- ?/i, '').replace(/\s+\([^)]*$/, '');  // people added notes, such as "OTP Page - " or an open bracket
        const shop = withoutPlace(printed), ownName = shop.replace(PAYMENT_COMPANY, '');
        return { mode, date, ownName, whole: squash(shop), own: squash(ownName), core: coreOf(printed).join(''), isFull: lettersIn(shop) > 17 };  // long enough to have been cut short
    });
}

/** The entries for a printed name: those with the same name, else the same shop, else a name that was cut short. */
function entriesFor(name, entries) {
    const whole = squash(name), core = coreOf(name).join(''), isFull = lettersIn(name) > 17;
    if (whole.length < 3) return [];
    const same = entries.filter(entry => entry.whole === whole || entry.own === whole);
    if (same.length) return same;
    const shop = entries.filter(entry => entry.core === core || entry.core === whole || entry.whole === core);
    if (shop.length) return shop;
    const cut = entries.filter(entry => entry.isFull && entry.core.length > 9 && whole.startsWith(entry.core)), longest = Math.max(...cut.map(entry => entry.core.length));
    if (cut.length) return cut.filter(entry => entry.core.length === longest);
    return isFull && core.length > 9 ? entries.filter(entry => entry.core.startsWith(core)) : [];
}

const dayOf = (date, month) => new Date(date).toLocaleDateString('en-GB', { day: 'numeric', month, year: 'numeric', timeZone: 'UTC' });

/** Some rates in words, such as "5% cashback", "no cashback" or "5% cashback or nothing". */
function inWords(modes) {
    const paid = ['ON', 'OFF'].filter(mode => modes.has(mode)).map(mode => PERCENT[mode]).join(' or ');
    return !paid ? 'no cashback' : `${paid} cashback${modes.has('NO') ? ' or nothing' : ''}`;
}

/** What to show for a merchant: "<name> <says> <rate>", and below it "<tested> <detail>". The newest report counts, because both merchants and the bank's rules change. */
function answerFor(name, entries) {
    const found = entriesFor(name, entries), newest = found.map(({ date }) => date).sort().at(-1);
    if (!found.length) return { name, says: "hasn't been tested yet", rate: '', paysBack: false, tested: '', detail: `Nobody has reported what it fetches with the ${CARD_NAME}.` };
    const all = new Set(found.map(({ mode }) => mode)), latest = new Set(found.filter(({ date }) => date === newest).map(({ mode }) => mode));
    const tested = `Last tested ${newest ? dayOf(newest, 'long') : 'on an unknown date'}`, day = newest ? dayOf(newest, 'short') : 'Date unknown', [mode] = latest;
    if (latest.size > 1) return { name, says: 'may fetch', rate: inWords(all), paysBack: false, tested, detail: `with the ${CARD_NAME}. People got different rates.`, short: 'Varies', day };
    all.delete(mode);
    return { name, says: 'will fetch', rate: inWords(latest), paysBack: mode !== 'NO', tested, detail: `with the ${CARD_NAME}.${all.size ? ` Some others got ${inWords(all)}.` : ''}`, short: PERCENT[mode], day };
}

/** The merchants you may mean by what you've typed so far, the likeliest first. */
function search(typed, entries) {
    const text = squash(typed);
    if (text.length < 3) return { answers: [], more: 0 };
    const order = ({ whole, own, core }) => [whole, own, core].includes(text) ? 0 : whole.startsWith(text) || own.startsWith(text) ? 1 : whole.includes(text) ? 2 : 3;
    let found = entries.filter(entry => order(entry) < 3);
    if (!found.length) found = entriesFor(typed, entries);  // you typed more than the list has, such as "Private Limited"
    if (!found.length) found = entries.filter(({ core }) => distance(text, core, Math.floor(text.length / 5)) < Infinity);  // a typing mistake
    found.sort((a, b) => order(a) - order(b) || b.date.localeCompare(a.date));
    const names = new Map(found.map(({ core, ownName }) => [core, ownName]).reverse());  // reversed, so the likeliest of the same shop's names stays
    const shops = [...new Set(found.map(({ core }) => core))].map(core => names.get(core));
    return { answers: shops.slice(0, MOST_MATCHES).map(name => answerFor(name, entries)), more: Math.max(0, shops.length - MOST_MATCHES) };
}
