// Dispatch a classification to a db3 Python worker using the Go 0.2.0 adapter.
package main

import (
	"context"
	"encoding/json"
	"fmt"
	"log"
	"os"
	"time"

	"github.com/db3ai/framework-go/queue/redis"
)

// main prints the job ID after the broker accepts the enquiry.
func main() {
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	id, err := dispatch(ctx)
	if err != nil {
		log.Fatal(err)
	}
	fmt.Println(id)
}

// dispatch queues JSON only. The Python application owns the registered handler.
func dispatch(ctx context.Context) (string, error) {
	driver, err := redis.Open(ctx, redis.Options{
		URL: os.Getenv("QUEUE_REDIS_URL"), Prefix: os.Getenv("QUEUE_REDIS_PREFIX"),
	})
	if err != nil {
		return "", err
	}
	defer driver.Close()
	return driver.Push(ctx, "ai", redis.Envelope{
		Job:      "ai.classify",
		Data:     json.RawMessage(`{"text":"My password reset link is broken"}`),
		MaxTries: 2,
	}, 0, time.Time{})
}
