"""A small allowlist of pinned MiniLM exports with an explicit, offline-first cache."""

from __future__ import annotations

import hashlib
import os
import platform
import tempfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path

REPOSITORY = "sentence-transformers/all-MiniLM-L6-v2"
REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"


@dataclass(frozen=True, slots=True)
class Artifact:
	"""An immutable data file at the reviewed Hub revision."""

	path: str
	size: int
	digest: str

	def verified(self, path: Path) -> bool:
		"""Check size and contents before the tokenizer or runtime reads a file."""
		try:
			if not path.is_file() or path.stat().st_size != self.size:
				return False
			with path.open("rb") as stream:
				return hashlib.file_digest(stream, "sha256").hexdigest() == self.digest
		except FileNotFoundError:
			return False

	def prepare(self, destination: Path) -> None:
		"""Replace only a complete, verified file. Concurrent downloads never expose partial data."""
		if self.verified(destination):
			return
		url = f"https://huggingface.co/{REPOSITORY}/resolve/{REVISION}/{self.path}"
		destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
		with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as stream:
			temporary = Path(stream.name)
		try:
			with urllib.request.urlopen(url, timeout=60) as response, temporary.open("wb") as output:
				remaining = self.size
				while chunk := response.read(min(remaining + 1, 1024 * 1024)):
					remaining -= len(chunk)
					if remaining < 0:
						raise ValueError("Oversized model artifact")
					output.write(chunk)
			if not self.verified(temporary):
				raise ValueError(f"Unexpected contents for {self.path}")
			os.replace(temporary, destination)
		finally:
			temporary.unlink(missing_ok=True)


TOKENIZER = Artifact("tokenizer.json", 466247, "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037")
MODELS = {
	"arm64": Artifact("onnx/model_qint8_arm64.onnx", 23026053,
		"4278337fd0ff3c68bfb6291042cad8ab363e1d9fbc43dcb499fe91c871902474"),
	"avx2": Artifact("onnx/model_quint8_avx2.onnx", 23046789,
		"b941bf19f1f1283680f449fa6a7336bb5600bdcd5f84d10ddc5cd72218a0fd21"),
}


class ModelStore:
	"""Select a reviewed CPU profile and keep different model revisions isolated."""

	def __init__(self, root: Path | None = None, profile: str | None = None):
		"""Resolve a local cache path without reading weights or contacting the network."""
		machine = platform.machine().lower()
		self.profile = profile or {"aarch64": "arm64", "arm64": "arm64",
			"amd64": "avx2", "x86_64": "avx2"}.get(machine)
		if self.profile not in MODELS:
			raise ValueError("Expected an ARM64 or x86-64 AVX2 CPU")
		self.weights = MODELS[self.profile]
		base = root or Path(os.environ.get("DB3_MODEL_DIR", "~/.cache/db3/models")).expanduser()
		self.directory = base / REPOSITORY / REVISION
		self.tokenizer_path = self.directory / TOKENIZER.path
		self.model_path = self.directory / self.weights.path
		self.name = f"minilm-l6-v2-{self.profile}-{REVISION[:12]}-v1"

	def prepare(self) -> None:
		"""Populate the cache explicitly. An intact cache needs no network access."""
		TOKENIZER.prepare(self.tokenizer_path)
		self.weights.prepare(self.model_path)

	def verify(self) -> None:
		"""Refuse missing or altered files during offline serving."""
		if not TOKENIZER.verified(self.tokenizer_path) or not self.weights.verified(self.model_path):
			raise RuntimeError("Missing or invalid model. Run db3-ai prepare first.")
