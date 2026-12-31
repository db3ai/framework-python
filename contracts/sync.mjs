/** Check the published queue transitions and documentation structure against a db3 TypeScript checkout. */
import assert from 'node:assert/strict';
import { createHash } from "node:crypto";
import { readFile, writeFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const [checkout, flag] = process.argv.slice(2);
assert(checkout && (!flag || flag === '--write'), 'Usage: node contracts/sync.mjs CHECKOUT [--write]');
const scripts = await import(pathToFileURL(resolve(checkout, 'packages/app/src/queue/drivers/redisQueueScripts.ts')));
const names = ['claim', 'inspect', 'push', 'release', 'settle', 'touch', 'waitDeadline'];
const selected = Object.fromEntries(names.map(name => [name, scripts[name].trim() + '\n']));
const rendered = JSON.stringify(selected, null, '\t') + '\n';
const target = new URL('../src/db3/queue-scripts.json', import.meta.url);
if (flag) await writeFile(target, rendered);
assert.equal(await readFile(target, 'utf8'), rendered, 'Review upstream changes before regenerating Lua.');
console.log('Verified', names.length, 'Redis transitions');
const sections = JSON.parse(await readFile(resolve(checkout, 'contracts/sections.json'), 'utf8'));
const guide = await readFile(new URL('../docs/EDITION.md', import.meta.url), 'utf8');
assert.deepEqual([...guide.matchAll(/^## (.+)$/gm)].map(match => match[1]), Object.values(sections).map(section => section.label));
console.log('Verified', Object.keys(sections).length, 'guide sections');

// Capture changes to scenario membership or acceptance inputs without claiming a pass.
const suiteNames = ['requests', 'data', 'realtime', 'workflow', 'cloud', 'ai', 'auth'];
const baseline = {};
for (const suite of suiteNames) {
	const path = 'contracts/fixtures/' + suite + '-cases-v1.json';
	const contents = await readFile(resolve(checkout, path));
	const cases = JSON.parse(contents).cases;
	baseline[path] = {sha256: createHash('sha256').update(contents).digest('hex'), ids: cases.map(c => c.id)};
}
const ids = Object.values(baseline).flatMap(section => section.ids);
assert.equal(new Set(ids).size, ids.length, 'Duplicate contract IDs');
const inventory = new URL('./baseline.json', import.meta.url);
if (flag) await writeFile(inventory, JSON.stringify(baseline, null, '\t') + '\n');
assert.deepEqual(JSON.parse(await readFile(inventory, 'utf8')), baseline, 'Review upstream scenarios before accepting a new baseline');
console.log('Tracked', ids.length, 'shared scenarios. This inventory does not certify Python parity.');
