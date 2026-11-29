"""校验或同步 LiveHub 知识原稿到独立的 Chroma 集合。"""

import argparse
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mcp.knowledge_sources import load_knowledge_sources


def main() -> int:
    parser = argparse.ArgumentParser(description="同步 LiveHub 知识原稿")
    parser.add_argument("--manifest", type=pathlib.Path, default=ROOT / "knowledge_sources" / "manifest.json")
    parser.add_argument("--dry-run", action="store_true", help="只验证原稿和元数据，不连接 ChromaDB")
    args = parser.parse_args()
    docs = load_knowledge_sources(args.manifest)
    if args.dry_run:
        print(f"验证通过：{len(docs)} 篇可检索文档")
        for doc in docs:
            print(f"  {doc['source_id']} {doc['version']} {doc['title']}")
        return 0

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
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
