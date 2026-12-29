/* Answers the other parts of the extension. The merchant list only has to be loaded here, not in every page. */

importScripts('merchants.js', 'list.js', 'lookup.js');

const ENTRIES = prepareEntries(LIST);

chrome.runtime.onMessage.addListener((message, sender, reply) => {
    if (typeof message?.name === 'string') reply(answerFor(message.name.slice(0, 100), ENTRIES));
    if (typeof message?.typed === 'string') reply(search(message.typed.slice(0, 100), ENTRIES));
});
