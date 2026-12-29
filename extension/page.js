/*
 * Shows a bar on a bank's OTP page that says what the merchant will fetch with the CASHBACK SBI Card. It stays quiet for other cards.
 * If the page doesn't name the merchant, the bar says so and lets you type the name.
 * Only runs on the pages that manifest.json lists. It reads the text you can see there. It doesn't read what you type into the page, and sends nothing to any website.
 */
(() => {
    const MOST_ELEMENTS = 3000;  // OTP pages are small, so bigger pages are left alone
    const NO_NAME = '?';
    const STYLE = `
        * { box-sizing: border-box; }
        :host { all: initial; position: fixed !important; inset: 0 0 auto !important; z-index: 2147483647 !important; display: block !important; margin: 0 !important; }
        .bar { display: flex; align-items: flex-start; gap: 10px; padding: 13px 12px 14px 22px; color: #dcd3f7; font: 14px/1.45 system-ui, sans-serif;
            background: repeating-linear-gradient(-14deg, transparent 0 6px, rgb(255 255 255 / 0.055) 6px 7px), #35198a; }  /* fine slanted lines, as on the website's card */
        .box { flex: 1; min-width: 0; }
        p { margin: 0; text-wrap: pretty; }
        .line { display: flex; flex-wrap: wrap; align-items: baseline; gap: 0 9px; color: #fff; font-size: 18px; line-height: 1.35; }
        .line b { font-weight: 700; overflow-wrap: anywhere; }
        .rate { font-size: 32px; font-weight: 800; line-height: 1.2; letter-spacing: -0.015em; }
        .back { color: #ffdf1f; }  /* yellow always means money back, as on the website */
        .detail b { color: #fff; font-weight: 600; }
        .from { color: #b9abe8; }
        .link { all: unset; margin-top: 4px; color: #fff; text-decoration: underline; text-underline-offset: 3px; cursor: pointer; }
        .close { all: unset; flex: none; width: 34px; height: 34px; margin-top: -4px; border-radius: 9px; color: #fff; font-size: 24px; line-height: 32px; text-align: center; cursor: pointer; }
        .close:hover { background: rgb(255 255 255 / 0.16); }
        .link:focus-visible, .close:focus-visible, .choice:focus-visible { outline: 2px solid #ffdf1f; outline-offset: 2px; }
        .choices { display: flex; gap: 8px; margin-top: 10px; }
        .choice { all: unset; box-sizing: border-box; min-width: 72px; height: 36px; padding: 0 18px; border-radius: 9px; background: rgb(255 255 255 / 0.17); color: #fff; font-weight: 650; line-height: 36px; text-align: center; cursor: pointer; }
        .choice:hover { background: rgb(255 255 255 / 0.27); }
        .choices + .from { margin-top: 8px; }
        .yes { background: #ffdf1f; color: #1c1135; }
        .yes:hover { background: #f5cf00; }

        .title { color: #fff; font-size: 18px; font-weight: 700; line-height: 1.35; }
        .ask { position: relative; max-width: 440px; margin: 10px 0 2px; }
        .ask input { display: block; width: 100%; height: 42px; padding: 0 14px; border: 0; border-radius: 10px; background: #fff; color: #1c1135; font: 16px system-ui, sans-serif; }
        .ask input::placeholder { color: #625a78; opacity: 1; }
        .ask input:focus { outline: 3px solid #ffdf1f; outline-offset: 2px; }
        .matches { position: absolute; inset: calc(100% + 8px) 0 auto; max-height: calc(100vh - var(--below, 150px)); overflow-y: auto; border-radius: 10px; background: #fff; color: #1c1135; box-shadow: 0 8px 28px rgb(28 17 53 / 0.4); }
        .matches:empty { display: none; }
        .ask + .from { margin-top: 8px; }
        .ask:has(.matches:not(:empty)) + .from { visibility: hidden; }
        .matches button { all: unset; box-sizing: border-box; display: flex; align-items: center; gap: 10px; width: 100%; min-height: 40px; padding: 6px 14px; cursor: pointer; }
        .matches button + button { border-top: 1px solid #e0dbec; }
        .matches button:hover, .matches button:focus-visible { background: #ebe6f9; }
        .matches span { flex: 1; min-width: 0; font-weight: 600; line-height: 1.3; overflow-wrap: anywhere; }
        .matches small { flex: none; width: 88px; color: #625a78; font-size: 12px; }
        .matches p { padding: 9px 14px; color: #625a78; font-size: 13px; }
        .matches button + p { border-top: 1px solid #e0dbec; }
        .tag { flex: none; min-width: 44px; padding: 1px 7px; border-radius: 6px; box-shadow: inset 0 0 0 1px #bdb5d0; color: #625a78; text-align: center; }
        .tag5 { background: #ffdf1f; box-shadow: none; color: #1c1135; }
        .tag1 { background: #dbd2f4; box-shadow: none; color: #26106b; }
        .open { display: none; }

        @media (min-width: 760px) { .asks { display: grid; grid-template-columns: minmax(0, 1fr) minmax(300px, 420px); column-gap: 28px; align-items: center; } .asks .ask { grid-area: 1 / 2 / span 3; margin: 0; } .asks .from { margin: 0; } }
        @media (max-width: 480px) { .bar { gap: 4px; padding: 9px 6px 10px 13px; font-size: 13px; } .line, .title { font-size: 15px; } .rate { font-size: 25px; } .from { display: none; } }
        @media (max-width: 300px) { .rate { font-size: 21px; } .matches small { display: none; } }
        /* A window without room for the bar, where nobody can scroll. The bar covers its top, so it's as small as it can be. */
        :host([tight]) .bar { padding-block: 5px; } :host([tight]) .line, :host([tight]) .title { font-size: 14px; } :host([tight]) .rate { font-size: 19px; }
        :host([tight]) .from, :host([tight]:not([open])) :is(.ask, .asks .detail) { display: none; } :host([tight]:not([open])) .open { display: inline-block; margin: 0 0 3px; }
        :host([tight]) .choices { margin: 5px 0 2px; } :host([tight]) .choice { height: 28px; line-height: 28px; } :host([tight]) .title:has(~ .choices) + .detail { display: none; }`;
    let shown = '', bar = null, timer = null, oldMargin = '', hasWaited = false;

    /** The text you can see. What you type into a field isn't part of it. */
    const visibleText = () => document.body?.innerText ?? '';
    const hasField = () => [...document.querySelectorAll('input')].some(({ type }) => /^(?:text|tel|number|password)$/.test(type));

    /** The merchant's name, NO_NAME if this is a page for paying that doesn't say it, or '' on any other page. */
    function nameOn(text) {
        if (!isOtpPage(text)) return '';
        return merchantIn(text) || (hasField() && isForPaying(text, location.hostname) ? NO_NAME : '');
    }

    /* ---------- The bar ---------- */

    function hideBar() {
        if (!bar) return;
        removeEventListener('resize', onResize);
        bar.remove();
        bar = null;
        document.documentElement.style.marginTop = oldMargin;
    }

    /** Moves the page down so the bar covers nothing. If that would push the end of the page, with its button, to where nobody can scroll, the bar gets smaller, and if even that is too much, it covers the top instead. */
    function makeRoom() {
        if (!bar) return;
        const root = document.documentElement, page = document.scrollingElement ?? root;
        root.style.setProperty('margin-top', `${bar.offsetHeight}px`, 'important');
        const isCut = page.scrollHeight > innerHeight + 1, hasScrollbar = innerWidth > page.clientWidth;
        const canScroll = hasScrollbar || (self === top && ![root, document.body].some(node => /hidden|clip/.test(getComputedStyle(node).overflowY)));  // a shop can show this page in a frame that doesn't scroll
        if (!isCut || canScroll) return;
        if (!bar.hasAttribute('tight')) {
            bar.setAttribute('tight', '');
            return makeRoom();
        }
        root.style.marginTop = oldMargin;
    }
    function onResize() {
        bar.removeAttribute('tight');
        makeRoom();
    }

    function showBar(className, ...content) {
        hideBar();
        const styles = new CSSStyleSheet(), close = make('button', 'close', '×'), box = make('section', `box ${className}`, ...content);
        styles.replaceSync(STYLE);  // unlike a <style>, this also works on pages that forbid styles from others
        box.setAttribute('aria-label', 'Cashback check extension');
        close.setAttribute('aria-label', 'Close');
        close.addEventListener('click', hideBar);
        bar = make('cashback-check');
        // The page mustn't react to what happens in the bar, such as by moving what you type here into its OTP field
        for (const type of ['keydown', 'keypress', 'keyup', 'beforeinput', 'input', 'paste', 'focusin', 'focusout', 'pointerdown', 'mousedown', 'mouseup', 'click']) bar.addEventListener(type, event => event.stopPropagation());
        const root = bar.attachShadow({ mode: 'open' });
        root.adoptedStyleSheets = [styles];
        root.append(make('div', 'bar', box, close));
        oldMargin = document.documentElement.style.marginTop;
        document.documentElement.append(bar);
        requestAnimationFrame(makeRoom);  // a new frame only has its real size once it's drawn
        addEventListener('resize', onResize);
    }

    const from = () => make('p', 'from', 'Shown by the Cashback check extension, not by your bank.');

    /** Lets you type the name. If you asked for that, the field is ready to type in. Otherwise the page keeps the cursor, because you may be typing the OTP. */
    function askForName(isWanted) {
        const field = nameField(answer => showBar('', ...answerParts(answer), makeButton('link', 'Check another name', () => askForName(true))));
        const typeIn = () => { bar.setAttribute('open', ''); field.querySelector('input').focus(); };
        showBar('asks', make('p', 'title', "There's no merchant name on this page"), make('p', 'detail', "Type the one in your OTP message. Or finish paying on the bank's website, which shows it."), field, from(),
            makeButton('link open', 'Type the name', typeIn));
        field.addEventListener('focusin', () => bar.style.setProperty('--below', `${field.getBoundingClientRect().bottom + 16}px`));  // the matches get the room that's left below the field
        if (isWanted) typeIn();
    }

    /* ---------- Watching the page ---------- */

    async function check() {
        timer = null;
        if (document.getElementsByTagName('*').length > MOST_ELEMENTS) return changes.disconnect();
        const text = visibleText(), name = nameOn(text);
        if (name === shown) return;
        if (name === NO_NAME && !hasWaited) {  // some pages add the name a moment later
            hasWaited = true;
            timer = setTimeout(check, 1200);
            return;
        }
        shown = name;
        hideBar();
        if (!name) return;
        try {
            const digits = cardIn(text), cards = await knownCards(), isMine = isMyCard(digits, cards);
            const answer = name === NO_NAME ? null : await chrome.runtime.sendMessage({ name });
            if (name !== shown || isMine === false) return;
            const show = wasAsked => answer ? showBar('', ...answerParts(answer), from()) : askForName(wasAsked);
            if (isMine) show(false);
            else showBar('question', ...cardQuestion(digits, cards, () => show(true), hideBar), from());
        } catch {
            changes.disconnect();  // the extension was updated or removed while this page was open
        }
    }

    // Some pages add the name later, or only then show it
    const changes = new MutationObserver(() => { timer ??= setTimeout(check, 300); });
    changes.observe(document, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ['class', 'style', 'hidden'] });
    check();

    /** For the window behind the extension's icon: what this page says, if it asks for an OTP. Never what is in its fields. */
    chrome.runtime.onMessage.addListener((message, sender, reply) => {
        const text = visibleText();
        if (message?.ask !== 'page' || !isOtpPage(text)) return;  // another part of the tab may answer
        const fields = [...document.querySelectorAll('input:not([type="hidden"])')].map(({ type, readOnly, disabled }) => type + (readOnly || disabled ? ' (fixed)' : ''));
        reply({ name: merchantIn(text), digits: cardIn(text), address: location.origin === 'null' ? self.origin : location.origin, characters: text.length, fields, lines: detailsOf(text) });
    });
})();
