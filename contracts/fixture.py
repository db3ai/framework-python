"""Run a command with a private loopback Redis database. Never use an existing server."""

import os
import secrets
import socket
import subprocess
import sys
import tempfile


def main() -> int:
	"""Start Redis without persistence, wait for its readiness message and clean up on exit."""
	with tempfile.TemporaryDirectory(prefix="db3-python-") as folder:
		with socket.socket() as sock:
			sock.bind(("127.0.0.1", 0))
			port = sock.getsockname()[1]
		args = [os.getenv("REDIS_SERVER", "redis-server"), "--bind", "127.0.0.1", "--port", str(port),
			"--dir", folder, "--save", "", "--appendonly", "no", "--daemonize", "no"]
		server = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
		try:
			for line in server.stdout:
				if "Ready to accept connections" in line:
					break
			else:
				raise RuntimeError("Disposable Redis did not start")
			url = f"redis://127.0.0.1:{port}/0"
			env = dict(os.environ, DB3_TEST_REDIS_URL=url, QUEUE_REDIS_URL=url,
				QUEUE_REDIS_PREFIX="db3_queue_test_" + secrets.token_hex(12))
			return subprocess.run(sys.argv[1:], env=env, check=False).returncode
		finally:
			server.terminate()
			try:
				server.wait(timeout=5)
			except subprocess.TimeoutExpired:
				server.kill()
				server.wait()
			server.stdout.close()


if __name__ == "__main__":
	sys.exit(main())
