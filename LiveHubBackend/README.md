# LiveHub 后端

本目录是阳光花园 LiveHub 物业服务助手的 FastAPI 实现。三类 Agent 分别负责通用咨询、现场故障和物业收费规则答疑；四份 LiveHub Skills 位于 `skills/`。本小区原稿位于 `knowledge_sources/`，由独立 Docker Compose ChromaDB 服务保存检索片段。

## 启动

复制 `.env.example` 到 `.env`，配置 `LLM_API_*`、`REDIS_PASSWORD` 和 `LIVEHUB_ADMIN_TOKEN`，再运行：

```sh
docker compose up -d --build
```

模型不可用时，请求识别与 P0/P1/P2 风险分级使用后端规则兜底。运行中新增、修改或删除 `knowledge_sources/` 内的文件会自动同步，不需要重启。公告的发布时间与事件时间分开判断；预计恢复不等于实际恢复。

## 接口

| 路径 | 用途 |
| --- | --- |
| `POST /chat` | 必填每条消息的 UUID `submission_id`；返回知识出处、分级和 `ticket_submission` |
| `GET /ticket-submissions/{submission_id}` | 工作人员查询提交是否补写成功 |
| `GET /repair-tickets/{ticket_id}`、`PATCH /repair-tickets/{ticket_id}/status` | 工作人员查报修单、按 `open → in_progress → resolved → closed` 流转 |
| `GET /handoffs`、`GET /handoffs/{ticket_id}`、`PATCH /handoffs/{ticket_id}` | 工作人员查人工处理单、修改状态 |
| `GET /knowledge/stats`、`POST /search` | 已发布、待发布文档数，导入错误与检索 |
| `GET /monitor`、`GET /metrics` | 运行统计与 Prometheus 指标 |

工作人员接口必须带 `X-LiveHub-Admin-Key: <LIVEHUB_ADMIN_TOKEN>`，且未配置令牌时拒绝访问。不要把管理员令牌放在浏览器前端。聊天中的查单问题不绕过此鉴权。

从本目录查询一张正式报修单（替换工单号；命令在容器内读取管理密钥，不会打印密钥）：

```sh
docker compose exec -T livehub python - <<'PY'
import json, os, urllib.request
ticket_id = 'RP-2FFD6717665F'
req = urllib.request.Request(
    f'http://127.0.0.1:8000/repair-tickets/{ticket_id}',
    headers={'X-LiveHub-Admin-Key': os.environ['LIVEHUB_ADMIN_TOKEN']},
)
with urllib.request.urlopen(req) as response:
    print(json.dumps(json.load(response), ensure_ascii=False, indent=2))
PY
```

SQLite 文件在宿主机 `data/handoffs/livehub.db`，容器内为 `/app/data/handoffs/livehub.db`；报修记录位于 `repair_tickets` 表。`open` 仅表示正式工单已写入数据库，不表示工作人员已接收通知、派工或到场。

## 工单可靠性

正式数据位于挂载目录 `data/handoffs/livehub.db`，报修与人工处理分别建表。SQLite 写入短暂重试后若仍失败，提交写入持久化 Redis 备用队列，后台约每 10 秒补写；两处均失败时明确返回 `failed`，且没有正式工单号。`submission_id` 保证重复请求不产生重复工单，内容不一致返回 409。

服务约每 6 小时用 SQLite 在线备份 API 生成 `data/handoffs/backups/livehub-*.db`；可手动运行 `docker compose exec livehub python scripts/backup_livehub_tickets.py`。恢复时停服务后将通过完整性检查的备份复制为 `livehub.db`，再启动服务并核对 `/repair-tickets/{ticket_id}`。恢复演练需在正式部署环境定期执行。

## 验证

```sh
docker compose exec livehub python scripts/sync_livehub_knowledge.py --dry-run
docker compose exec livehub python -m unittest discover -s tests -p 'test_*.py' -q
docker compose exec livehub python evaluation/run_fixed_regression.py --strict
```

前端使用 `npm run build` 验证。上述知识脚本只用于人工检查；日常热更新由应用自动完成。优先级规则 `livehub-demo-v1` 待物业确认，首版没有值班通知、送达确认、自动派工或住户自助查询工单详情。
