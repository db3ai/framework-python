/** Submit or inspect a single embeddings job with the released db3 queue driver. */
import { createRequire } from 'node:module';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const require = createRequire(resolve('package.json'));
const { App } = await import(pathToFileURL(require.resolve('@db3.ai/app/server')));
const { RedisQueueDriver } = await import(pathToFileURL(require.resolve('@db3.ai/app/queue')));
const knex = require('knex');
const { QUEUE_REDIS_URL: url, QUEUE_REDIS_PREFIX: keyPrefix, DB3_AI_MODEL: model } = process.env;
if (!url || !keyPrefix || !model) throw new Error('Set QUEUE_REDIS_URL, QUEUE_REDIS_PREFIX and DB3_AI_MODEL.');
const driver = new RedisQueueDriver({ url, keyPrefix });
const app = new App({
	db: knex({ client: 'mysql2', pool: { min: 0, max: 1 } }),
	dbOptions: { queryMonitor: false },
	queue: { driver, queueMonitor: false },
});
try {
	const id = process.argv[2];
	if (id) {
		const record = await driver.inspect(id);
		if (record?.status !== 'succeeded' || record.result.model !== model) throw new Error('No matching receipt');
		const vector = record.result.data[0].embedding;
		if (vector.length !== 384 || !vector.every(Number.isFinite)) throw new Error('Invalid vector');
		console.log(model, vector.length, 'dimensions');
	} else {
		console.log(await app.queue.dispatch('ai.embed', {
			input: 'Loft conversion prices', model,
		}, { queue: 'embeddings', maxTries: 2 }));
	}
} finally {
	await app.close();
	await driver.close();
}
