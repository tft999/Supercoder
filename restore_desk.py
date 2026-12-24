"""Prepare an isolated copy from a desk backup. Never overwrite a running database."""

import argparse
import sqlite3
from pathlib import Path
from contextlib import closing


def restore(source: Path, destination: Path):
    if not source.is_file():
        raise ValueError("备份不存在")
    with closing(
        sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)
    ) as original:
        if original.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ValueError("备份校验失败")
        original.execute("SELECT id FROM kb_spaces LIMIT 1")
        destination.mkdir(parents=True, exist_ok=False)
        with closing(sqlite3.connect(destination / "platform.db")) as copy:
            original.backup(copy)
            copy.execute("UPDATE api_tokens SET revoked=1")
            copy.commit()
            if copy.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ValueError("恢复校验失败")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    restore(args.source, args.destination)
    print("已验证并恢复到独立目录，旧令牌已撤销。")
