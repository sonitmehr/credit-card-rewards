/*
 * Finds the merchant's name, and which card it's for, in the text of a bank's OTP page.
 * Works on text only, so tests can run it without a browser. Banks lay these pages out differently, so it looks for the words that usually stand next to the name.
 */

const LONGEST_PAGE = 6000;  // characters. OTP pages are short. Shops and articles that mention OTPs usually aren't
const ASKS_FOR_OTP = /\botp\b|\bone[\s-]?time[\s-]?(?:password|passcode|pin|code)\b|\bpasscode\b|\b(?:verification|security|secure) ?code\b|\bauthenticat|\b3-?d[\s-]?secure\b/i;

const isOtpPage = text => text.length <= LONGEST_PAGE && ASKS_FOR_OTP.test(text);

/** Whether an OTP page is for paying by card, and not for signing in. Only matters if it has no merchant name.
 *  Its address can tell too: "3ds" is 3-D Secure, the card networks' name for this check, and "acs" is the bank's side of it. */
const isForPaying = (text, host) => /(?:^|[.-])(?:3-?ds|3-?d-?secure|acs(?![a-z]))/i.test(host)
    || (/\b(?:card|payment|transaction|txn|purchase)\b|₹|\brs\.? ?\d|\binr\b/i.test(text) && !/\b(?:log(?:ging)?|sign(?:ing)?)[ -]?(?:in|up)\b|\bregister\b/i.test(text));
const linesOf = text => text.split(/[\n\t]+/).map(line => line.replace(/\s+/g, ' ').trim()).filter(line => /[\p{L}\p{N}*•]/u.test(line));  // the cells of a table have tabs between them

/* ---------- The words on these pages ---------- */

const MERCHANT = "merchant(?:['’]?s)?(?:[ _]?name)?|name of (?:the )?merchant|(?:shop|store|payee|vendor|biller)(?:['’]?s)? name|payee|paying to|pay to|payment to";
const PAYMENT = '(?:(?:transaction|txn|order|purchase|payment|bill|total|net) )*';
const label = words => new RegExp(`^(?:${words}) ?[:–-]?$`, 'i');

/** Labels, each with a test for what its value looks like. The merchant's comes first. */
const LABELS = [
    [label(MERCHANT), isName],
    [label(`${PAYMENT}(?:amount|value|charges?|total)(?: ?\\(?(?:payable|due|inr|rs\\.?|₹)\\)?)?`), value => /\d/.test(value)],
    [label(`${PAYMENT}(?:date|time)(?: ?(?:&|and|/) ?time)?`), value => /\d/.test(value)],
    [label('(?:(?:your|credit|debit) )*card(?: ?(?:number|no\\.?|ending(?: (?:with|in))?))?'), value => /\d|x{2}|\*{2}|•{2}/i.test(value)],
    [label(`(?:merchant )?${PAYMENT}(?:id|ref(?:erence)?(?: ?(?:id|no\\.?|number))?|description|website|url|currency|country|city|location|category)`), () => true],
    [label("(?:registered )?(?:mobile|phone)(?: ?(?:no\\.?|number))?|personal (?:assurance )?message|name on card|card ?holder(?:['’]?s)?(?: name)?|bank(?: name)?"), () => true],
];

/** "Merchant: AMAZON", or "Merchant Name AMAZON" */
const SAME_LINE = new RegExp(`^(?:(?:${MERCHANT})(?: ?: ?| [–-] )|merchant(?:['’]?s)? name (?!(?:is|will|has|may|should|as|and|or|on|in)\\b))(\\S.*)$`, 'i');
const NEXT_LABEL = / (?:(?:transaction|txn|order|purchase|total) )*(?:amount|date|time|total|currency|card(?: number| no\.?)?) ?(?::|- |₹|rs\b|inr\b|\d|xx).*$/i;

const MONEY = '(?:₹|\\brs\\.?|\\binr) ?[\\d,]+(?:\\.\\d+)?';
const SENTENCES = [
    '\\byou(?:[\'’]re| are) paying (?:merchant )?(.{2,60}?),? (?:the |an )?amount\\b',  // the card networks' own example
    `${MONEY} (?:at|to|towards|with) (?:merchant )?(.{2,60}?)(?= (?:on|using|with|from|is|via|through|by|has|for|dated|against)\\b|[,;!?]|\\.(?: |$)|$)`,
    `\\b(?:transaction|txn|purchase|payment) (?:at|to|with|on) (?:merchant )?(.{2,60}?)(?: (?:for|of|worth))?(?: an amount of)? ${MONEY}`,
    `\\bpaying (?:merchant )?(.{2,60}?) ${MONEY}`,
].map(sentence => new RegExp(sentence, 'i'));

/** Whether a value could be a merchant's name, and not an amount, a date, a card number or a button. */
function isName(text) {
    return (text.match(/\p{L}/gu) ?? []).length > 1 && text.length <= 60 && !new RegExp(`^${MONEY}`, 'i').test(text) && !/^[x*•\d\s-]+$/i.test(text)
        && !/^\d{1,2}[\s/-](?:\d{1,2}|[a-z]{3,9})[\s/,-]+\d{2,4}/i.test(text) && !/\b(?:otp|password|enter|submit|cancel|resend|please|click|proceed|continue)\b/i.test(text);
}

/* ---------- Reading a page ---------- */

/** The merchant's name, or '' if the text doesn't say. */
function merchantIn(text) {
    const clean = name => name.replace(/^m\/s\.? /i, '').replace(/[\s.,;:–-]+$/, '');
    const lines = linesOf(text), labels = lines.map(line => LABELS.find(([pattern]) => pattern.test(line)));
    for (let i = 0; i < lines.length; i++) {
        const sameLine = lines[i].match(SAME_LINE)?.[1].replace(NEXT_LABEL, '');
        if (sameLine && isName(sameLine)) return clean(sameLine);
        if (labels[i] !== LABELS[0]) continue;
        // Several labels can come before their values, as in a table with a header row. The name is then as far into the values as its label is into the labels.
        let first = i, last = i;
        while (labels[first - 1]) first--;
        while (labels[last + 1]) last++;
        for (; first <= i; first++) {  // a label without a value may stand before the others, so try without it too
            const values = lines.slice(last + 1, last + 2 + last - first);
            if (values.length > last - first && values.every((value, j) => !labels[last + 1 + j] && labels[first + j][1](value))) return clean(values[i - first]);
        }
    }
    const whole = lines.join(' ');
    return clean(SENTENCES.map(sentence => whole.match(sentence)?.[1]).find(name => name && isName(name) && !/^(?:your|you|the|this|my|our)\b/i.test(name)) ?? '');
}

const CARD_NUMBER = /(?<![\dx*•])(?=[\d -]*[x*•])(?:[\dx*•]{4}[ -]?){3}(\d{4})(?![\dx*•])/gi;  // "1234 XXXX XXXX 5678". A phone number is shorter
const CARD_ENDING = /\bcard(?: (?:number|no\.?))? ?:? ?(?:(?:ending|ends) )?(?:with |in )?[x*•\s-]*(\d{4})(?![\s-]?[\dx*•])/gi;  // "card ending 5678"

/** The last four digits of the card that the page is for, or '' if it doesn't show them. */
function cardIn(text) {
    const whole = linesOf(text).join(' '), digits = [CARD_NUMBER, CARD_ENDING].map(pattern => new Set([...whole.matchAll(pattern)].map(match => match[1]))).find(({ size }) => size);
    return digits?.size === 1 ? [...digits][0] : '';
}

/** The page's text for a report about a page that isn't read correctly. Without numbers, email addresses and greetings, which often have a name in them. */
const detailsOf = text => linesOf(text).filter(line => !/^(?:dear|hi|hello|welcome)\b/i.test(line)).slice(0, 60)
    .map(line => line.replace(/\S+@\S+/g, '(email)').replace(/\p{N}/gu, '#').slice(0, 120));
