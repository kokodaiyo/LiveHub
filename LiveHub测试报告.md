# LiveHub 功能验证记录（2026-11-29）

## 第 1–6 步

| 范围 | 实际链路与结果 |
| --- | --- |
| 容器与知识 | `docker compose up -d --build redis chromadb livehub` 成功；应用、Redis、ChromaDB 最终均 healthy。容器内连续两次执行 `scripts/sync_livehub_knowledge.py`，每次均返回 3 篇、3 片段，独立 `livehub_knowledge` 集合计数仍为 3。宿主机未安装 ChromaDB。 |
| Agent 与 Skills | 容器内实际 HTTP `POST /chat` 验证通用、故障、账单三个 Agent；四份 Skills 在对应路由生效。收费规则、普通报修、困人、电梯停运、查单、实际账单争议、假设问法及混合请求均获预期路由。 |
| 出处 | 收费、报修电话、停电公告引用的 `source_file` 均存在；返回的 `content_preview` 均逐字出现在原稿。收费与报修服务 `effective_date=null`；2026-04-09 至 2026-04-10 停电公告标为历史，未说成当前停电。停用 ChromaDB 后实际 `/chat` 返回检索失败，`citations=[]`、`grounded_claims=[]`。 |
| 风险 | 实际 `/chat` 与规则测试验证：困人 P0/PERSON_TRAPPED、漏水接近配电箱 P0/WATER_NEAR_ELECTRICITY、电梯停运 P1/ELEVATOR_STOPPED、一般滴漏 P2/ACTIVE_LEAK。否定、假设与问法不误判困人；模型不可用时后端规则兜底。 |
| 前端 | `npm run build` 通过；文案将风险分级与真实提交状态分开，不把追问或建议人工处理称为已建单。 |

## 第 7–10 步

真实 HTTP 验证普通报修、紧急报修和收费争议分别创建正式报修或人工处理单；同一 `submission_id` 重试返回同一工单号，内容冲突返回 409。未授权查询返回 403，非法状态跳转返回 422，合法 `open → in_progress` 返回 200。使用 SQLite 实际写锁时，`/chat` 返回 `queued` 且 `ticket_id=null`，释放后 Redis 后台补写为 `created`。同时停用 Redis 并持有 SQLite 写锁时返回 `failed`、`ticket_id=null`、`failure_code=STORAGE_UNAVAILABLE`，回复明确未建单。停用的服务均已恢复。

容器内完整单元测试最终 **69 项通过**；真实 `/chat` 固定物业回归 **11/11 通过**，报告在 `LiveHubBackend/data/eval/livehub-report.json`。SQLite 在线备份经 `PRAGMA integrity_check`，复制到临时目录后可读取报修和人工处理单。`/health`、`/knowledge/stats`、`/monitor`、`/search`、`/metrics` 返回 200。

首轮旧 SaaS 评测测试因导入旧 `IntentCategory`、缺失 SaaS 固定数据而失败；已用 LiveHub 数据集与测试替换，复测通过。宿主机 HTTP 访问本地端口受沙箱限制，实际 HTTP 测试改在容器内部执行。一次双存储故障实验因写锁未稳定取得而返回 `created`，改为明确持有写事务后复测得到预期 `failed`。

## 仍有限制

`livehub-demo-v1` 分级规则需要物业确认。当前原稿只有收费、报修服务和历史停电公告，尚无设备说明书；不能凭空补充。首版没有值班通知、送达确认、自动派工或住户自助查单。管理员密钥是首版工作人员访问控制，正式上线还需接入可审计的人员身份系统。评测会创建标记为 `livehub-eval` 的测试工单，应在隔离环境运行；生产备份和灾难恢复须持续演练。

## 困人问句修复（2026-11-29）

用户实测“电梯停运了，我被困在电梯上怎么办？”首次被判为咨询，原因是旧规则把“怎么办”统一视为一般问法。修复后，明确的第一人称现场困人描述优先于问句形式；真实 `/chat` 首次即返回 `fault_report`、`P0 / PERSON_TRAPPED` 和正式报修单。条件句“如果我被困……”仍为咨询且不建单；“我没有被困……”仍为咨询，也不再追问是否被困。困人回复改为提示使用电梯紧急呼叫装置与公示的 24 小时客服，明确工单不表示已通知或已派工。容器内完整测试 **73 项通过**。用户原工单 `RP-2FFD6717665F` 仍为 `open / P0`，未因修复或测试修改；本次新建的回归测试工单已清理。
