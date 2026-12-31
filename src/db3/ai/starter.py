"""Materialise only the reviewed reference files from the installed release."""

from importlib.resources import files
from pathlib import Path

EXAMPLES = (
	"ai_worker.py", "dispatch.go", "dispatch.rs", "dispatch.mts",
	"ai_server/README.md", "ai_server/benchmark.py", "ai_server/classify.py",
	"ai_server/client.mjs", "ai_server/pages.json", "ai_server/queue.mjs", "ai_server/search.py",
)


def initialise(target: Path) -> None:
	"""Create a new example directory without overwriting files or copying interpreter caches."""
	root = files("db3")
	examples, guides = root / "_examples", root / "_guides"
	if not examples.is_dir():
		# Source checkouts, including editable installs, keep one canonical examples tree.
		source = Path(__file__).resolve().parents[3]
		if not (source / "src/db3/ai/starter.py").is_file():
			raise RuntimeError("Missing starter data. Reinstall the release wheel.")
		examples, guides = source / "examples", source / "docs"
	contents = {"README.md": (guides / "PACKAGE.md").read_bytes(),
		"docs/EDITION.md": (guides / "EDITION.md").read_bytes()}
	for name in EXAMPLES:
		contents["examples/" + name] = examples.joinpath(*name.split("/")).read_bytes()
	try:
		target.mkdir(mode=0o700)
	except FileExistsError as error:
		raise ValueError("Choose a new directory. Existing paths are never overwritten.") from error
	for name, content in contents.items():
		path = target / name
		path.parent.mkdir(parents=True, exist_ok=True)
		with path.open("xb") as stream:
			stream.write(content)
