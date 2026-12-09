"""Build a deterministic KOReader plugin ZIP from the source tree."""

import argparse
import re
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "lexiread.koplugin"


def package(destination: Path) -> Path:
    output = destination / "lexiread.koplugin.zip"
    destination.mkdir(parents=True, exist_ok=True)
    entries = [(p.relative_to(ROOT).as_posix(), p) for p in sorted(PLUGIN.rglob("*.lua"))]
    entries.append((f"{PLUGIN.name}/LICENSE", ROOT / "LICENSE"))
    # The bundled gloss and label databases are binary. Package byte-for-byte.
    entries.append((f"{PLUGIN.name}/lexiread-hints.db", PLUGIN / "lexiread-hints.db"))
    entries.append((f"{PLUGIN.name}/lexiread-word-labels.db", PLUGIN / "lexiread-word-labels.db"))
    entries.append((f"{PLUGIN.name}/HINTS-LICENSE.md", PLUGIN / "HINTS-LICENSE.md"))
    entries.extend((p.relative_to(ROOT).as_posix(), p)
                   for p in sorted((PLUGIN / "lexiread/reference-licenses").glob("*")))
    with ZipFile(output, "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
        for name, path in entries:
            data = path.read_bytes()
            if path.suffix in {".lua", ".md", ".txt"} or path.name == "LICENSE":
                # The release is built on Linux but maintained on Windows.
                # Normalize text bytes so both produce the same archive.
                data = data.replace(b"\r\n", b"\n")
            info = ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data, compress_type=ZIP_DEFLATED, compresslevel=9)
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=ROOT / "dist")
    parser.add_argument("--tag", help="require the release tag to match _meta.lua")
    args = parser.parse_args()
    if args.tag:
        source = (PLUGIN / "_meta.lua").read_text(encoding="utf-8")
        version = re.search(r'version\s*=\s*"([0-9]+\.[0-9]+\.[0-9]+)"', source)
        if not version or args.tag != f"v{version.group(1)}":
            parser.error("release tag does not match lexiread.koplugin/_meta.lua")
    print(package(args.directory))


if __name__ == "__main__":
    main()
