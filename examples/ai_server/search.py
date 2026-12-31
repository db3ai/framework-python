"""Index a single site's short passages and search them through the local AI Server."""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import sqlite3
import struct
from contextlib import closing
from pathlib import Path

VECTOR = struct.Struct("<384f")


class Client:
	"""Send short UTF-8 passages to the local endpoint without following redirects."""

	def __init__(self, port: int, key: str):
		"""Discover the serving model before touching a saved index."""
		self.port = port
		self.key = key
		self.model = self.request("GET", "models")["data"][0]["id"]

	def request(self, method: str, endpoint: str, payload: dict | None = None) -> dict:
		"""Use a loopback-only HTTP connection with a bounded wait."""
		headers = {"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"}
		with closing(http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)) as connection:
			body = json.dumps(payload).encode() if payload else None
			connection.request(method, "/v1/" + endpoint, body, headers)
			response = connection.getresponse()
			data = json.loads(response.read())
			if response.status != 200:
				raise RuntimeError(data["error"]["message"])
			return data

	def embed(self, text: str) -> list[float]:
		"""Use the same exact model for stored passages and queries."""
		response = self.request("POST", "embeddings", {"model": self.model, "input": text})
		if response["model"] != self.model:
			raise RuntimeError("Unexpected embedding model")
		return response["data"][0]["embedding"]


def rebuild(db: sqlite3.Connection, client: Client, pages: list[dict]) -> int:
	"""Skip unchanged passages and publish a complete single-site snapshot in one transaction."""
	if not pages or len({page["path"] for page in pages}) != len(pages):
		raise ValueError("Use distinct paths and at least one page")
	db.execute("CREATE TABLE IF NOT EXISTS pages (path TEXT PRIMARY KEY, model TEXT, digest TEXT, vector BLOB)")
	changed = 0
	with db:
		db.execute("BEGIN")
		db.execute("CREATE TEMP TABLE incoming (path TEXT PRIMARY KEY)")
		for page in pages:
			path = page["path"]
			db.execute("INSERT INTO incoming VALUES (?)", (path,))
			passage = page["title"] + "\n" + page["text"]
			digest = hashlib.sha256(passage.encode()).hexdigest()
			old = db.execute("SELECT model,digest FROM pages WHERE path=?", (path,)).fetchone()
			if old == (client.model, digest):
				continue
			vector = VECTOR.pack(*client.embed(passage))
			db.execute("INSERT OR REPLACE INTO pages VALUES (?,?,?,?)", (path, client.model, digest, vector))
			changed += 1
		db.execute("DELETE FROM pages WHERE path NOT IN (SELECT path FROM incoming)")
		db.execute("DROP TABLE incoming")
	return changed


def search(db: sqlite3.Connection, client: Client, query: str) -> list[tuple[float, str]]:
	"""Rank normalised vectors by dot product. Refuse an incompatible index."""
	query_vector = client.embed(query)
	results = []
	for path, model, blob in db.execute("SELECT path,model,vector FROM pages"):
		if model != client.model:
			raise ValueError("Rebuild this index with the current model")
		score = sum(a*b for a, b in zip(query_vector, VECTOR.unpack(blob), strict=True))
		results.append((score, path))
	return sorted(results, reverse=True)


def main() -> None:
	"""Index a full snapshot and show the three most relevant URLs for one query."""
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("query")
	parser.add_argument("--pages", type=Path, default=Path(__file__).with_name("pages.json"))
	parser.add_argument("--index", type=Path, default=Path("ai-server.sqlite3"))
	parser.add_argument("--port", type=int, default=8011)
	args = parser.parse_args()
	client = Client(args.port, os.environ["DB3_AI_KEY"])
	pages = json.loads(args.pages.read_text("utf-8"))
	with closing(sqlite3.connect(args.index)) as db:
		changed = rebuild(db, client, pages)
		print(f"{client.model} · {len(pages)} pages · {changed} updated")
		for score, path in search(db, client, args.query)[:3]:
			print(f"{score:.3f}  {path}")


if __name__ == "__main__":
	main()
