/*
 * Reads the purchases on a statement inside the browser, and works out what purchases earn.
 * Nothing in this file sends anything: the PDF, its password and its text stay on this page.
 * Keep the readers in step with helpers/utils.py and helpers/hdfc.py. The tests compare them, by running this file without a page.
 */

/* ---------- From PDF to text ---------- */

let pdfReader = null;

/** Loads Mozilla's PDF reader. Once it's here, a statement can be read without an internet connection. */
async function loadPdfReader({ main, worker }) {
    const { getDocument, GlobalWorkerOptions, PDFWorker, VerbosityLevel } = await import(main);
    GlobalWorkerOptions.workerSrc = worker;
    const background = new PDFWorker();
    await background.promise;
    pdfReader = { open: options => getDocument({ ...options, worker: background, verbosity: VerbosityLevel.ERRORS }) };
}

async function textOfPdf(file, password) {
    const opening = pdfReader.open({ data: new Uint8Array(await file.arrayBuffer()), password });
    try {
        const pdf = await opening.promise, lines = [];
        for (let number = 1; number <= pdf.numPages; number++) lines.push(...linesOf((await (await pdf.getPage(number)).getTextContent()).items));
        return lines.join('\n');
    } catch (error) {
        if (error.name === 'PasswordException') throw new Error(password ? 'That password didn\'t open this PDF. Check it and try again.' : 'This PDF is locked. Enter its password and try again.');
        throw new Error('This PDF can\'t be read. Download it again from your bank\'s email, then try once more.');
    } finally {
        opening.destroy();
    }
}

/** Puts the pieces of text on a page back into lines, by where they are. A gap of over 3 points is a space. */
function linesOf(items) {
    const pieces = items.filter(item => item.str?.trim()).map(({ str, width, transform: [, , , , x, y] }) => ({ str, x, y, end: x + width })).sort((a, b) => b.y - a.y);
    const lines = [];
    for (const piece of pieces) {
        const line = lines.at(-1);
        if (line && line.at(-1).y - piece.y <= 3) line.push(piece);
        else lines.push([piece]);
    }
    return lines.map(line => line.sort((a, b) => a.x - b.x).map(({ str, x }, i) => (i && x - line[i - 1].end > 3 ? ' ' : '') + str).join('').replace(/\s+/g, ' ').trim());
}

/* ---------- From text to purchases ---------- */

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/** "05 Jan 27" as "2027-01-05", so dates can be compared as text. */
function isoDate(text = '') {
    const [day, month, year] = text.split(' ');
    return `20${(year || '').slice(-2)}-${String(MONTHS.indexOf(month) + 1).padStart(2, '0')}-${day}`;
}
const dayNumber = text => Date.parse(isoDate(text)) / 864e5;
const paise = txn => Math.round(Math.abs(parseFloat(txn.Amount)) * 100);

function readSbi(text) {
    const rows = [];
    for (let [, date, name, amount, type] of text.matchAll(/(\d{2}\s\w{3}\s\d{2})\s+(.+?)\s+([\d,]+\.\d{2})\s+([CD])/g)) {
        // A date just before the row (such as the statement date) gets matched first, which leaves the real one at the start of the name
        for (let own; (own = name.match(/^(\d{2}\s\w{3}\s\d{2})\s+(.+)/));) [, date, name] = own;
        name = name.replace(/\s*\(?\s*Pay\s+in\s+EMI[s]?\s*\)?/gi, '').replace(/\s*\(?\s*EMI\s*\)?/gi, '').trim();
        if (!/PAYMENT RECEIVED/i.test(name)) rows.push({ 'Transaction date': date, 'Transaction Name': name, Amount: amount.replace(/,/g, ''), Type: type });
    }
    return rows;
}

// See helpers/hdfc.py for what a row looks like. The C is HDFC's rupee sign, and the l is a coloured dot.
const HDFC_ROW = /^(\d\d)\/(\d\d)\/\d\d(\d\d)(?:\| ?\d\d:\d\d)? (?:EMI )?(.+?) (\+ )?(?:C ?)?(-?[\d,]+\.\d\d) ?(Cr)?(?: l)?$/gm;
const HDFC_CASHBACK = /^(?:ADJ_)?(\d+)% .*(?:cash ?back|\bCB\b)/i;
const PAID_DAILY_SINCE = dayNumber('19 Apr 26');  // before that, cashback came once a month, on the next statement
const PAID_AFTER = [2, 5];  // days between a purchase and its cashback
const LEAST = 100;  // rupees. Smaller purchases never earn anything.
const MOST_COMBINATIONS = 20_000;

function readHdfc(text) {
    const printed = text.match(/Statement Date (\d\d \w{3}), (\d{4})/), older = text.match(/Date:(\d\d)\/(\d\d)\/(\d{4})/);
    if (!printed && !older) return [];  // not a statement
    const rows = [], credits = [];
    for (const [, day, month, year, name, plus, amount, cr] of text.matchAll(HDFC_ROW)) {
        const row = { 'Transaction date': `${day} ${MONTHS[month - 1]} ${year}`, 'Transaction Name': name, Amount: amount.replace(/,/g, ''), Type: plus || cr ? 'C' : 'D' };
        const cashback = name.match(HDFC_CASHBACK);
        if (cashback) credits.push({ ...row, Percent: Number(cashback[1]) });
        else if (row.Type === 'D' || !name.includes('(Ref#')) rows.push(row);  // credits with a reference number are bill payments, not refunds
    }
    if (dayNumber(printed ? `${printed[1]} ${printed[2]}` : `${older[1]} ${MONTHS[older[2] - 1]} ${older[3]}`) >= PAID_DAILY_SINCE) matchCashback(rows, credits);
    return rows;
}

/** Works out which purchases each cashback row paid for, because the statement doesn't say. They get a "Cashback percent". */
function matchCashback(rows, credits) {
    const dayOf = row => dayNumber(row['Transaction date']);
    for (const credit of credits) {
        // Cashback is a credit for purchases, and a debit that takes it back for refunds
        const nearby = rows.filter(row => {
            const days = dayOf(credit) - dayOf(row);
            return row.Type !== credit.Type && !row['Cashback percent'] && paise(row) >= LEAST * 100 && days >= PAID_AFTER[0] && days <= PAID_AFTER[1];
        });
        for (const row of rowsThatEarned(nearby, credit.Percent, paise(credit)) ?? []) row['Cashback percent'] = credit.Percent;
    }
}

/** The rows whose cashback adds up to exactly target, in paise. */
function rowsThatEarned(rows, percent, target) {
    const combinations = new Map([[0, []]]);
    for (const row of rows) {
        const cashback = Math.floor((paise(row) * percent + 50) / 100);
        for (const [total, used] of [...combinations]) {
            if (total + cashback <= target && !combinations.has(total + cashback)) combinations.set(total + cashback, [...used, row]);
        }
        if (combinations.has(target) || combinations.size > MOST_COMBINATIONS) break;
    }
    return combinations.get(target);
}

/**
 * The rows on a statement, and which of the cards it's for. If it doesn't say, "isSure" is false and there can be several.
 * Throws an error people can understand if there is nothing to use.
 */
function readStatement(text, allCards) {
    const isHdfc = text.includes('HDFC Bank Credit Card'), rows = isHdfc ? readHdfc(text) : readSbi(text);
    const heading = text.match(/^(?:DUPLICATE STATEMENT )?(.+ HDFC Bank Credit Card) Statement$/m);
    let cards = allCards.filter(card => card.reader === (isHdfc ? 'hdfc' : 'sbi'));
    if (heading) {
        const name = heading[1].replace(/\d/g, '');  // duplicates have a stray digit inside the name
        cards = cards.filter(card => card.name === name);
        if (!cards.length) throw new Error(`This is a statement for the ${name}, which isn't on this site yet.`);
    }
    const isSure = !!heading || text.includes('CARD CASHBACK SUMMARY');
    if (!rows.length) throw new Error(isSure ? 'This statement has no purchases on it, so there are no merchants to share.' : `No purchases found in this PDF. Is it a statement for one of these cards: ${allCards.map(card => card.short).join(', ')}?`);
    return { rows, cards, isSure };
}

/* ---------- What purchases earn ---------- */

/** A card's rule on a day. If a rule has changed, the card's file says from which day each value counts. */
function onDay(rule, day) {
    return typeof rule === 'object' ? Object.entries(rule).sort().reverse().find(([since]) => since <= day)?.[1] : rule;
}

/** The rate that a payment was for. Two can pay the same, such as Swiggy and other selected sites, so take the more general one. */
const modePaying = (card, percent) => Object.keys(card.rates).findLast(mode => card.rates[mode].percent === percent);

const minimumFor = (card, txn, mode) => onDay(card.rates[mode]?.minimum, isoDate(txn['Transaction date']));
const isTooSmall = (card, txn, mode) => paise(txn) < minimumFor(card, txn, mode) * 100;
