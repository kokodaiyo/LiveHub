"""使用 SQLite 在线备份 API 为 LiveHub 工单制作一致性快照。"""
import argparse
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--database", default="/app/data/handoffs/livehub.db")
    parser.add_argument("--output-dir", default="/app/data/handoffs/backups")
    args = parser.parse_args()
    source = Path(args.database)
    if not source.exists():
        parser.error(f"数据库不存在: {source}")
    directory = Path(args.output_dir)
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"livehub-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.db"
    with sqlite3.connect(source) as src, sqlite3.connect(target) as dst:
        src.backup(dst)
        result = dst.execute("PRAGMA integrity_check").fetchone()[0]
    if result != "ok":
        target.unlink(missing_ok=True)
        raise RuntimeError(f"备份校验失败: {result}")
    print(f"备份完成：{target}")


if __name__ == "__main__":
    main()
