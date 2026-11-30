"""校验或同步 LiveHub 知识原稿到独立的 Chroma 集合。"""

import argparse
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mcp.auto_knowledge_sources import discover_sources
from mcp.knowledge_sources import load_knowledge_sources


def main() -> int:
    parser = argparse.ArgumentParser(description="同步 LiveHub 知识原稿")
    parser.add_argument("--source-dir", type=pathlib.Path, default=ROOT / "knowledge_sources")
    parser.add_argument("--manifest", type=pathlib.Path, help="旧版清单导入方式，仅用于迁移")
    parser.add_argument("--dry-run", action="store_true", help="只验证原稿和元数据，不连接 ChromaDB")
    args = parser.parse_args()
    if args.manifest:
        docs = load_knowledge_sources(args.manifest)
        errors = {}
    else:
        docs, errors, _ = discover_sources(args.source_dir, os.getenv("LIVEHUB_COMMUNITY_NAME", "阳光花园"))
    for file, error in errors.items():
        print(f"未导入 {file}: {error}", file=sys.stderr)
    if args.dry_run:
        print(f"验证完成：{len(docs)} 篇可导入文档，{len(errors)} 个错误")
        for doc in docs:
            print(f"  {doc['source_id']} {doc['version']} {doc['title']}")
        return int(bool(errors))

    from mcp.knowledge_base import KnowledgeBase

    kb = KnowledgeBase(
        chroma_host=os.getenv("CHROMA_HOST", "chromadb"),
        chroma_port=int(os.getenv("CHROMA_PORT", "8000")),
        chroma_path=os.getenv("CHROMA_PERSIST_DIRECTORY", str(ROOT / "data" / "chroma")),
        collection_name="livehub_knowledge",
        load_defaults=False,
        require_validity=True,
        allow_local_fallback=False,
    )
    chunks = kb.sync_managed_documents(docs)
    print(f"同步完成：{len(docs)} 篇文档，{chunks} 个片段")
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
