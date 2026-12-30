"""Pack the platform into one zip for a server without Docker. Prints the zip's SHA-256.

The agent test cases run first. If any fails, no zip is made.

python deploy/bundle.py safeotc.zip
"""

import hashlib
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Named folders only, so a database, key file or .env can never end up in the zip.
FOLDERS = (
    "agents", "evals", "safeotc", "src", "data/brand", "data/catalog", "data/safety",
    "data/supplements",
    "frontend/build", "deploy",
)  # fmt: skip
SKIP = {"__pycache__"}
TOO_BIG = "labels."  # the full NIH label store is built where it is needed


def main(target: Path) -> None:
    gate = [sys.executable, "-m", "evals", "run"]
    if subprocess.run(gate, cwd=ROOT, stdout=subprocess.DEVNULL).returncode:
        sys.exit("Not packed: the agent evaluation failed. Run python -m evals run to see why.")
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for folder in FOLDERS:
            for path in sorted((ROOT / folder).rglob("*")):
                keep = not SKIP & set(path.parts) and not path.name.startswith(TOO_BIG)
                if path.is_file() and keep:
                    z.write(path, path.relative_to(ROOT).as_posix())
    print(hashlib.sha256(target.read_bytes()).hexdigest())


if __name__ == "__main__":
    main(Path(sys.argv[1]))
