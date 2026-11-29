# LiveHub 知识原稿

本目录保存人工审核的原文；`manifest.json` 记录稳定的 `source_id`、文档类型、版本、时间与适用范围。修改公告内容时同步提高版本号，导入器会替换旧版片段。将条目的 `status` 改为 `retired` 可停止检索，但原稿仍留在目录中。

当前三份是**同一小区的演示资料**。收费与报修服务原文没有生效日期，按本项目约定标为 `undated_assumed_active` 且无到期日；这表示演示环境持续可用，**不表示原件写有具体生效日期**。停电通知写明的停电发生在 2026 年 4 月 9—10 日，继续可供检索历史公告内容，但不能据此断言当前正在停电或停水。

导入前可运行 `python scripts/sync_livehub_knowledge.py --dry-run` 检查原稿与元数据。实际导入使用独立的 `livehub_knowledge` Chroma 集合。FastAPI 启动时会自动从本目录同步。

Docker Compose 部署时，从 `LiveHubBackend/` 执行 `docker compose up -d --build`。应用镜像内的 Python `chromadb` 包只是客户端；Compose 中的独立 ChromaDB 服务负责存储，宿主机不需要安装 `chromadb`。容器内连接地址为 `chromadb:8000`，宿主机访问端口为 `localhost:8001`。手动重同步可执行 `docker compose exec livehub python scripts/sync_livehub_knowledge.py`。

LiveHub 同步连接不上 ChromaDB 时会明确失败，不会把文档写进应用容器的另一份本地库。

新增文档时在 `manifest.json` 中增加条目。支持 UTF-8 `.md` 或 `.txt` 原稿；PDF、Word 和图片需先提取文字并校对。若是设备说明书，请保留准确的设备型号、章节和页码，不要把其他型号的说明书混用。
