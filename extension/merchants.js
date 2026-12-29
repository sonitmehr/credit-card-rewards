/*
 * Merchant names. Banks print one merchant in many ways, such as "RAZ*GOIBIBO MUMBAI IN" and "GOIBIBO GURUGRAM IN".
 * Uses tidy() and h() from ui.js. Only printedName() touches the page, so tests can run the rest on its own.
 */

const lettersIn = text => (text.match(/[\p{L}\p{N}]/gu) || []).length;
const bare = text => text.toLowerCase().replace(/\s+/g, '');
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

/* ---------- Where a merchant is ---------- */

const CITIES = `agra ahmedabad ajmer aligarh allahabad ambala amravati amritsar anand asansol aurangabad bangalore bareilly baroda belagavi belgaum
    bengaluru bhavnagar bhilai bhopal bhubaneswar bhubaneshwar bikaner bilaspur calicut chandigarh chennai cochin coimbatore cuttack darjeeling dehradun
    delhi dhanbad dharwad durgapur dwarka ernakulam erode faridabad gandhinagar ghaziabad goa gorakhpur guntur gurgaon gurugram guwahati gwalior haridwar
    hisar hosur howrah hubballi hubli hyderabad indore jabalpur jaipur jalandhar jalgaon jammu jamnagar jamshedpur jhansi jodhpur kakinada kannur kanpur karnal katra
    kochi kolhapur kolkata kollam kota kottayam kozhikode kurnool lucknow ludhiana madurai mangalore mangaluru margao mathura meerut mohali moradabad
    mumbai mysore mysuru nagercoil nagpur nashik nasik nellore noida palakkad panaji panchkula panipat patiala patna pimpri pondicherry prayagraj
    puducherry pune raipur rajahmundry rajkot ranchi rishikesh rohtak roorkee rourkela salem sangli secunderabad shillong shimla shirdi siliguri solapur
    sonipat srinagar surat thane thanjavur thiruvananthapuram thrissur tirunelveli tirupati tiruchirappalli tiruppur trichur trichy trivandrum udaipur
    udupi ujjain vadodara varanasi vellore vijayawada visakhapatnam vizag warangal zirakpur`.split(/\s+/);
const SIDES = 'new|navi|greater|central|north|south|east|west';
const GLUED_CITY = new RegExp(`^(.*\\S)(www\\..*|https?:.*|(?:(?:${SIDES}) )?(?:${CITIES.filter(city => city.length > 3).join('|')}))$`, 'i');
const STATES = new Set('ap apo ar as br cg ch chh dl del ga gj guj ha hp hr har jh jk ka kar kl ker la mah meg mh mp mz nl od or ori pb pun rj raj sk tg tn tam tr ts tel u uk uka ukd up urb utt wb wes'.split(' '));  // "Bengaluru Urb" is Bengaluru Urban

/** A merchant's name as printed. HDFC Bank puts the city right behind it, so that gets a lighter colour. */
function printedName(name) {
    const [, shop = name, city] = name.match(GLUED_CITY) ?? [];
    return h('span', { class: 'name' }, shop, city && h('span', { class: 'city' }, city));
}

/** How many letters to add, drop or change to turn one word into another. Infinity if it takes more than "most". */
function distance(a, b, most) {
    if (Math.abs(a.length - b.length) > most) return Infinity;
    let row = Array.from({ length: b.length + 1 }, (_, i) => i);
    for (let i = 1; i <= a.length; i++) {
        const next = [i];
        for (let j = 1; j <= b.length; j++) next.push(Math.min(row[j] + 1, next[j - 1] + 1, row[j - 1] + (a[i - 1] !== b[j - 1])));
        row = next;
    }
    return row.at(-1) > most ? Infinity : row.at(-1);
}

/** Banks misspell cities: "Banglore", "BNGALURU", "Gugaon". */
const isCity = word => CITIES.includes(word) || (word.length > 5 && CITIES.some(city => distance(city, word, word.length > 7 ? 2 : 1) < 3));

/** The name without the city, state, country, web address, PIN code or phone number behind it. Those say where someone shops, and one shop can have many. */
function withoutPlace(name) {
    const words = name.replace(/\s*\([^)]*\)|\s(https?:|www\.).*/gi, '').trim().split(/\s+/);
    const drop = test => words.length > 1 && test(words.at(-1).toLowerCase()) && !!words.pop();
    const hadCountry = drop(word => /^(in|ind)$/.test(word));
    const hadNumber = drop(word => /^\+?\d{5,}$/.test(word));  // a PIN code or phone number instead of a city
    let hadPlace = words.length > 2 && STATES.has(words.at(-1).toLowerCase()) && (hadCountry || isCity(words.at(-2).toLowerCase())) && !!words.pop();
    // SBI Card has room for 22 letters, and what comes after them is the city, even if we don't know it
    const isAfterName = hadCountry && !hadNumber && /^\S? [a-z]{3,13}$/i.test(words.join(' ').slice(21));
    hadPlace = drop(word => isAfterName || isCity(word)) || hadPlace;
    while (hadPlace && drop(word => SIDES.split('|').includes(word)));
    const rest = words.join(' ').replace(/\d{5,}$/, ''), glued = rest.match(GLUED_CITY);
    return glued && lettersIn(glued[1]) >= 5 ? glued[1] : rest;
}

/* ---------- Is it a merchant we know? ---------- */

const PAYMENT_COMPANY = /^[a-z0-9 .&]{2,14}\*\s*(?=.*[a-z]{3})/i;  // "RAZ*", "Payu*"
const COMPANY_FORM = /^(p|pr|pri|priv|priva|privat|private|pv|pvt|l|lt|ltd|li|lim|limi|limit|limite|limiti|limited|llp|inc|co|com|in|india)$/;  // whole or cut short
// Many shops start with one of these, so it says nothing about which one it is
const COMMON_WORD = /^(shri|shree|sree|sri|hotel|restaurant|cafe|coffee|bakery|kitchen|food|foods|fresh|super|mega|mini|smart|new|royal|star|city|global|national|international|indian|india|bharat|hindustan|united|the|dr|sai|jai|om|krishna|ganesh|laxmi|lakshmi|balaji|maa|green|golden|gold|silver|blue|black|white|red|big|best|first|good|great|happy|home|house|world|urban|village|modern|mobile|online|www|google|paypal|payu|paytm|pay|amazon|airport|metro|auto|air|book|books|health|medical|pharmacy|central|east|west|north|south|state|bank|tata|reliance|birla|bajaj|mahindra|adani|godrej)$/;

/** The words that tell a merchant apart: no payment company, city, "Pvt Ltd" or punctuation. */
function coreOf(name) {
    const words = tidy(withoutPlace(name).replace(PAYMENT_COMPANY, '').replace(/[^\p{L}\p{N}]+/gu, ' ')).split(' ');
    if (words.length > 1 && words[0] === 'www') words.shift();
    while (words.length > 1 && COMPANY_FORM.test(words.at(-1))) words.pop();
    return words;
}

/** Prepares a list of { name, … } for closest(). */
function withCores(merchants) {
    return merchants.map(merchant => {
        const words = coreOf(merchant.name);
        return { ...merchant, words, core: words.join(''), isFull: lettersIn(withoutPlace(merchant.name)) > 17 };  // long enough to have been cut short
    });
}

/** The merchant on the list that a printed name most likely belongs to, or null. If it's surely that one, "sure" is true. */
function closest(name, merchants) {
    const [{ words, core, isFull }] = withCores([{ name }]), isCommon = COMMON_WORD.test(words[0]);
    let best = null, bestScore = 0;
    for (const merchant of merchants) {
        const short = Math.min(core.length, merchant.core.length);
        const isCut = short > 9 && (core.length < merchant.core.length ? isFull && merchant.core.startsWith(core) : merchant.isFull && core.startsWith(merchant.core));
        const sameStart = words[0] === merchant.words[0] && (isCommon ? words.length > 2 && words[1] === merchant.words[1] : words[0].length > 3);
        const score = short < 3 ? 0 : core === merchant.core ? 4 : isCut ? 3 : sameStart ? 2 : !best && short > 6 && distance(core, merchant.core, short / 7) < Infinity ? 1 : 0;
        if (score > bestScore) [best, bestScore] = [merchant, score];
    }
    return best && { merchant: best, sure: bestScore > 2 };
}

/* ---------- What a statement can add to a card's list ---------- */

const CHARGE = /\b[csi]?gst\b|surcharge|\b(?:annual|membership|joining|renewal|processing|late|over ?limit|mark-?up|cash advance|redemption|finance|fin|service) (?:payment )?(?:fees?|chgs?|charges?)\b|\binterest\b|cash ?back|\breversal\b|payment received/i;
const COMPANY = /\b(?:pvt|private|ltd|limited|llp|india|technolog\w*|ecom\w*|www|com)\b|\.in\b/i;
// What people may not want to share, even if it's a company: their health, faith, family and giving, and where they stay or drink
const PRIVATE = new RegExp(`@|\\b(?:${String.raw`upi dr doctors? clinics? hospitals? nursing dental dentist diagnostics? patholog\w* labs? laborator\w* medicals? medicos
    pharma\w* chemists? health\w* wellness fertility ivf physio\w* psych\w* therap\w* counsel\w*
    temple mandir devasthan\w* sansthan ashram church masjid mosque dargah gurud?wara trust foundation mission charit\w* donations? ngo
    schools? college academy tuitions? hostel matrimon\w* shaadi dating advocates? lawyers? legal
    hotels? resorts? lodge inn bar pub brew\w* beers? wines? liquors? salon spa massage`.split(/\s+/).join('|')})\\b`, 'i');

/** Whether a name that no list has could say something about the person, such as a doctor or a shop near their home. If it isn't clearly a company, assume so. */
function couldBePersonal(name) {
    const shop = withoutPlace(name), last = tidy(shop).split(/[^a-z0-9]+/).filter(Boolean).at(-1) ?? '';
    const isCompany = COMPANY.test(shop) || (COMPANY_FORM.test(last) && (last.length > 2 || lettersIn(shop) > 17));  // "RAMESH P" is a person, a long name cut off at "P" a company
    return PRIVATE.test(shop) || !isCompany;
}

/** The name to put on a list. Spellings of a brand stay exactly as printed. Others lose their place, unless so little is left that it would match other shops too. */
function nameToShare(name, isBrand) {
    const shop = withoutPlace(name);
    return isBrand || lettersIn(shop) < 5 ? name : shop;
}

/** Whether a card's list lacks a printed name. For the brands it lists every spelling of, only the exact name counts. */
function isNewName(name, { modes, brands }) {
    return findMerchant(name, modes) === null || (findMerchant(name, brands) !== null && !modes.some(([entry]) => bare(entry) === bare(name)));
}

/** What the server knows about a card's merchants, prepared for the functions below. Brands are parts of names, such as { "INSTAMART": "Swiggy" }. */
function prepareList({ merchants_map: merchants, brand_parts: brands }) {
    const names = Object.entries(merchants).filter(([name]) => !(name in brands)).map(([name, mode]) => ({ name, mode }));
    return { modes: byLength(merchants), brands: byLength(brands), names: withCores(names) };
}

/**
 * Sorts a statement's merchants into those the card's list already has, and those worth sharing: { name, group, mode, from, like, known, isUpdate }.
 * "from" says how we know the rate: the "bank" paid it, or the "list" has it for the same merchant. It's empty if we don't.
 */
function sortMerchants(purchases, card, lists) {
    const list = lists[card.id], everyone = Object.values(lists).flatMap(({ names }) => names), listed = new Set(), found = new Map();
    for (const txn of purchases) {
        const printed = txn['Transaction Name'].trim(), known = findMerchant(printed, list.modes), paid = modePaying(card, txn['Cashback percent']);
        if (txn.Type !== 'D' || CHARGE.test(printed) || lettersIn(printed) < 3) continue;
        const paidOther = known && paid && card.rates[paid].percent !== card.rates[known].percent && !isTooSmall(card, txn, known);
        if (known === '' || !(paidOther || isNewName(printed, list))) {  // '' means that the bank doesn't always pay the same, so there is no one rate to share
            listed.add(tidy(printed));
            continue;
        }
        const brand = findMerchant(printed, list.brands), name = nameToShare(printed, brand), key = tidy(name);
        if (!found.has(key)) {
            const match = closest(printed, list.names), isSame = brand ?? match?.sure;
            const others = new Set(list.names.filter(({ core }) => core === match?.merchant.core).map(({ mode }) => mode));
            found.set(key, {
                name, known, like: brand ?? match?.merchant.name ?? '', isUpdate: list.modes.some(([entry]) => entry === key),
                group: isSame ? 'spelling' : couldBePersonal(printed) && !closest(printed, everyone)?.sure ? 'personal' : 'new',
                onList: known || (isSame && others.size === 1 && [...others][0]) || '', paid: new Set(),
            });
        }
        if (paid) found.get(key).paid.add(paid);
        if (paidOther) found.get(key).group = 'changed';
    }
    const rows = [...found.values()].map(({ paid: [first, second], onList, ...row }) => ({ ...row, mode: second ? '' : first ?? onList, from: second ? '' : first ? 'bank' : onList && 'list' }));
    return { rows: rows.sort((a, b) => a.name.localeCompare(b.name)), listed: listed.size };
}
