import { App } from '@db3.ai/app/server';
import { RedisQueueDriver } from '@db3.ai/app/queue';
import knex from 'knex';

/** Standalone sender. Applications with this driver configured can use their existing app. */
async function send() {
	const url = process.env.QUEUE_REDIS_URL;
	const keyPrefix = process.env.QUEUE_REDIS_PREFIX;
	if (!url || !keyPrefix) throw new Error('Set QUEUE_REDIS_URL and QUEUE_REDIS_PREFIX.');
	const driver = new RedisQueueDriver({ url, keyPrefix });
	const app = new App({
		db: knex({ client: 'mysql2', pool: { min: 0, max: 1 } }),
		dbOptions: { queryMonitor: false },
		queue: { driver, queueMonitor: false },
	});
	try {
		const id = await app.queue.dispatch('ai.classify', { text: 'Could we book a demo?' }, {
			queue: 'ai', maxTries: 2,
		});
		console.log(id);
	} finally {
		await app.close();
		await driver.close();
	}
}

await send();
