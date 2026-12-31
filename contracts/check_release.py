"""Check the contents of the release pair against the reviewed local tree."""

import hashlib
import sys
import tarfile
import tomllib
import zipfile
from email.parser import BytesParser
from pathlib import Path


def check(condition: bool, message: str) -> None:
	"""Reject incomplete releases even when Python assertion optimisation is enabled."""
	if not condition:
		raise SystemExit(message)


def main() -> None:
	"""Compare wheel and source members to checked-in examples, runtime files and tests."""
	folder = Path(sys.argv[1])
	metadata = tomllib.loads(Path("pyproject.toml").read_text())["project"]
	version = metadata["version"]
	stem = "db3_framework-" + version
	wheel = folder / (stem + "-py3-none-any.whl")
	source = folder / (stem + ".tar.gz")
	check(metadata["dependencies"] == [], "Core must have no mandatory dependencies")
	check(set(folder.glob("*.whl")) | set(folder.glob("*.tar.gz")) == {wheel, source}, "Unexpected release files")
	with tarfile.open(source) as archive, zipfile.ZipFile(wheel) as package:
		info = stem + ".dist-info/"
		message = BytesParser().parsebytes(package.read(info + "METADATA"))
		check(message["Name"] == metadata["name"] and message["Version"] == version, "Wrong release metadata")
		check(all("extra ==" in req for req in message.get_all("Requires-Dist", [])), "Non-optional dependency")
		check(set(message.get_all("Provides-Extra", [])) == set(metadata["optional-dependencies"]), "Wrong extras")
		check(b"db3-ai = db3.ai.cli:main" in package.read(info + "entry_points.txt"), "Missing CLI")
		check(package.read(info + "licenses/LICENSE") == Path("LICENSE").read_bytes(), "Missing licence")
		files = [Path(p) for p in ("README.md", "RELEASE.md", "pyproject.toml", "MANIFEST.in", "LICENSE")]
		for root in ("src/db3", "examples", "docs", "tests", "contracts"):
			files.extend(p for p in Path(root).rglob("*") if p.is_file() and "__pycache__" not in p.parts)
		mapping = {"src": "", "examples": "db3/_examples/", "docs": "db3/_guides/"}
		expected = set()
		for path in files:
			content = path.read_bytes()
			member = archive.extractfile(stem + "/" + str(path))
			check(member is not None and member.read() == content, f"Source mismatch for {path}")
			if path.parts[0] in mapping:
				name = mapping[path.parts[0]] + path.relative_to(path.parts[0]).as_posix()
				check(package.read(name) == content, f"Wheel mismatch for {path}")
				expected.add(name)
		check({p for p in package.namelist() if not p.startswith(info)} == expected, "Unexpected wheel files")
		for name in [*archive.getnames(), *package.namelist()]:
			check(not name.endswith((".env", ".onnx", ".sqlite3", ".pyc", ".pem")), f"Private or generated file {name}")
	for file in (wheel, source):
		print(hashlib.sha256(file.read_bytes()).hexdigest(), file.name, sep="  ")


if __name__ == "__main__":
	main()
