/*
 * Runs the extension's own code without a browser, for test_extension.py.
 * Reads { "name": a function, "calls": [its arguments, …], "list": a merchant list } from standard input, and prints the results as JSON.
 */
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';

for (const filename of ['merchants.js', 'lookup.js', 'reader.js', 'parts.js']) {
    // As the browser does, so the files see each other's functions
    new vm.Script(fs.readFileSync(path.join(import.meta.dirname, '..', 'extension', filename), 'utf8'), { filename }).runInThisContext();
}
const { name, calls, list } = JSON.parse(fs.readFileSync(0, 'utf8'));
const run = vm.runInThisContext(name), entries = list && vm.runInThisContext('prepareEntries')(list);
process.stdout.write(JSON.stringify(calls.map(args => run(...args, ...entries ? [entries] : []))));
