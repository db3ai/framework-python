/** Exercise all producer/consumer pairs against installed db3 0.2 packages and a disposable Redis. */
import assert from 'node:assert/strict';
import { execFile } from 'node:child_process';
import { createRequire } from 'node:module';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';

const [project, go, rust, goSender, rustSender] = process.argv.slice(2);
const require = createRequire(resolve(project, 'package.json'));
const { App } = await import(require.resolve('@db3.ai/app/server'));
const { QueueWorker, RedisQueueDriver } = await import(require.resolve('@db3.ai/app/queue'));
const knex = require('knex');
const { DB3_TEST_REDIS_URL: url, QUEUE_REDIS_PREFIX: prefix, PYTHON: python } = process.env;
assert.match(url, /^redis:\/\/127\.0\.0\.1:\d+\/0$/);
assert.match(prefix, /^db3_queue_test_/);
const peer = fileURLToPath(new URL('./peer.py', import.meta.url));
const ai = fileURLToPath(new URL('../examples/ai_worker.py', import.meta.url));
const driver = new RedisQueueDriver({ url, keyPrefix: prefix });
const app = new App({
	db: knex({client: 'mysql2', pool: {min: 0, max: 1}}),
	dbOptions: {queryMonitor: false},
	queue: {driver, queueMonitor: false},
});
const worker = new QueueWorker(app.queue, 'notes');
app.queue.registerHandler('notes.preview', async job => {
	driver.retainResult(job, {worker: 'typescript', input: job.payload.data}, 60000);
});
const execute = promisify(execFile);
const peers = {go, rust, python};
const editions = ['typescript', ...Object.keys(peers)];

/** Call the existing contract peer with data to produce, or without to consume. */
async function native(language, data) {
	const args = language === 'python' ? [peer, prefix] : [prefix];
	if (data) args.push(JSON.stringify(data));
	return (await execute(peers[language], args, {timeout: 20000})).stdout.trim();
}

/** Dispatch through the edition's real package, preserving opaque JSON across Redis. */
async function push(producer) {
	const input = {producer, note: 'Résumé 🧪', tags: [], object: {}, optional: null, revision: Number.MAX_SAFE_INTEGER};
	const id = producer === 'typescript'
		? String(await app.queue.dispatch('notes.preview', input, {queue: 'notes', maxTries: 2}))
		: await native(producer, input);
	assert.match(id, /^\d+$/);
	return {id, input};
}

/** Consume one job with the named worker and return the ID it actually claimed. */
async function consume(language) {
	if (language !== 'typescript') return native(language);
	const attempt = await worker.workOnce();
	assert.equal(attempt?.status, 'succeeded');
	return String(attempt.job.id);
}

/** Verify the native receipt with TypeScript's public inspection API. */
async function check({id, input}, consumer) {
	const record = await driver.inspect(id);
	assert.equal(record?.status, 'succeeded');
	assert.deepEqual(record.payload.data, input);
	assert.deepEqual(record.result, {worker: consumer, input});
}

try {
	for (const producer of editions) for (const consumer of editions) {
		const job = await push(producer);
		assert.equal(await consume(consumer), job.id);
		await check(job, consumer);
		console.log(producer, '->', consumer, 'passed');
	}
	const jobs = await Promise.all(editions.map(push));
	const ids = await Promise.all(editions.map(consume));
	assert.equal(new Set(ids).size, editions.length);
	for (const job of jobs) await check(job, editions[ids.indexOf(job.id)]);
	assert.equal(await worker.workOnce(), null);
	console.log('Concurrent claims passed');
	const examples = [
		['typescript', await app.queue.dispatch('ai.classify', {text: 'Can we get a quote for a demo?'}, {queue: 'ai'}), 'sales'],
		['go', (await execute(goSender, [], {timeout: 15000})).stdout.trim(), 'support'],
		['rust', (await execute(rustSender, [], {timeout: 15000})).stdout.trim(), 'sales'],
		['python', (await execute(python, [ai, '--send', 'My login is broken'])).stdout.trim(), 'support'],
	];
	for (const [producer, id, label] of examples) {
		await execute(python, [ai, '--once'], {timeout: 10000});
		assert.deepEqual((await driver.inspect(id)).result, {label});
		console.log(producer, '-> Python classifier -> TypeScript inspected', label);
	}
	assert.deepEqual(await driver.failedJobs(), []);
} finally {
	await worker.stopAndDrain();
	await app.close();
	await driver.close();
}
