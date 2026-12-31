//! Send a classification to a Python worker using db3-app with the redis-queue feature.
use db3_app::queue::redis_backend::{Envelope, RedisQueueDriver, RedisQueueOptions};
use serde_json::json;
use std::{env, time::Duration};

/// Print the accepted job ID and leave model execution to the Python process.
#[tokio::main(flavor = "current_thread")]
async fn main() -> Result<(), Box<dyn std::error::Error + Send + Sync>> {
	let url = env::var("QUEUE_REDIS_URL")?;
	let prefix = env::var("QUEUE_REDIS_PREFIX")?;
	let driver = RedisQueueDriver::connect(&url, &prefix, RedisQueueOptions::default()).await?;
	let job = Envelope::new("ai.classify", json!({"text": "Please send a pricing proposal"}), 2)?;
	let id = driver.push("ai", &job, Duration::ZERO, None).await?;
	println!("{id}");
	Ok(())
}
