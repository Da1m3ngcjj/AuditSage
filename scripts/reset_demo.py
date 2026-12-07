from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import settings  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Delete AuditSage generated demo data.")
    parser.add_argument("--yes", action="store_true", help="confirm deletion without prompting")
    args = parser.parse_args()

    target = settings.data_dir.resolve()
    print(f"data dir: {target}")
    if not target.exists():
        print("nothing to remove")
        return 0
    if not args.yes:
        print("refusing to delete without --yes")
        return 2
    if target == Path(target.anchor) or target.parent == target:
        print("refusing to delete a filesystem root")
        return 2
    try:
        shutil.rmtree(target)
    except OSError as exc:
        print(f"delete failed: {exc}")
        print("stop uvicorn first; Windows cannot delete open SQLite files")
        return 1
    print("removed; data will be regenerated on next startup")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
