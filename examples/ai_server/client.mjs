/** Run with @db3.ai/app 0.2.0 installed in the calling project. */
import { createRequire } from 'node:module';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const require = createRequire(resolve('package.json'));
const { Ai } = await import(pathToFileURL(require.resolve('@db3.ai/app/ai')));
const apiKey = process.env.DB3_AI_KEY;
const port = Number(process.env.DB3_AI_PORT ?? '8011');
if (!apiKey || !Number.isInteger(port)) throw new Error('Set DB3_AI_KEY and a valid local port.');
const baseUrl = `http://127.0.0.1:${port}/v1`;
const response = await fetch(`${baseUrl}/models`, {
	headers: { authorization: `Bearer ${apiKey}` },
	redirect: 'error',
});
if (!response.ok) throw new Error('Cannot discover local model');
const { data: [model] } = await response.json();
const client = new Ai({ apiKey, baseUrl, rateLimiter: false });
const result = await client.generateEmbedding('Loft conversion prices', model.id, { saveAiResponse: false });
if (result.vector.length !== 384 || !result.vector.every(Number.isFinite)) throw new Error('Invalid vector');
console.log(result.model, result.vector.length, 'dimensions');
