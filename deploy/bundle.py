"""Pack the platform into one zip for a server without Docker. Prints the zip's SHA-256.

python deploy/bundle.py safeotc.zip
"""

import hashlib
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Named folders only, so a database, key file or .env can never end up in the zip.
FOLDERS = ("agents", "safeotc", "src", "data/catalog", "data/safety", "frontend/build", "deploy")
SKIP = {"__pycache__"}


def main(target: Path) -> None:
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for folder in FOLDERS:
            for path in sorted((ROOT / folder).rglob("*")):
                if path.is_file() and not SKIP & set(path.parts):
                    z.write(path, path.relative_to(ROOT).as_posix())
    print(hashlib.sha256(target.read_bytes()).hexdigest())


if __name__ == "__main__":
    main(Path(sys.argv[1]))
