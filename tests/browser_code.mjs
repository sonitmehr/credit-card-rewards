/*
 * Runs the pages' own code without a browser, for test_contribute.py.
 * Reads what to do from standard input, such as { "do": "read", "texts": […], "cards": […] }, and prints the result as JSON.
 */
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import vm from 'node:vm';

const STATIC = path.join(import.meta.dirname, '..', 'web', 'static');
globalThis.document = { getElementById: () => null, querySelectorAll: () => [] };
for (const filename of ['ui.js', 'merchants.js', 'statements.js']) {
    // As <script> does, so the files see each other's functions
    new vm.Script(fs.readFileSync(path.join(STATIC, filename), 'utf8'), { filename, importModuleDynamically: vm.constants.USE_MAIN_CONTEXT_DEFAULT_LOADER }).runInThisContext();
}
const page = name => vm.runInThisContext(name);
const orError = error => ({ error: error.message });

const tasks = {
    /** The text of each PDF. */
    async pdfs({ files }) {
        const url = name => pathToFileURL(path.join(STATIC, 'pdfjs', name)).href;
        await page('loadPdfReader')({ main: url('pdf.min.mjs'), worker: url('pdf.worker.min.mjs') });
        const texts = [];
        for (const { path: file, password } of files) texts.push(await page('textOfPdf')(new Blob([fs.readFileSync(file)]), password).catch(orError));
        return texts;
    },
    /** What each text says. */
    read: ({ texts, cards }) => texts.map(text => { try { return page('readStatement')(text, cards); } catch (error) { return orError(error); } }),
    /** What a statement's rows would add to a card's list. */
    sort({ rows, card, lists }) {
        return page('sortMerchants')(rows, card, Object.fromEntries(Object.entries(lists).map(([id, list]) => [id, page('prepareList')(list)])));
    },
    /** One function, once for each list of arguments. */
    call: ({ name, calls }) => calls.map(args => page(name)(...args)),
};

const request = JSON.parse(fs.readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify(await tasks[request.do](request)));
