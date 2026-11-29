# LiveHub v1 数据与接口契约

本文件落实《LiveHub改造计划》的数据约定。对应的可校验 Python 模型位于 `LiveHubBackend/core/livehub_contracts.py`。`/chat` 已接入前置识别、知识出处校验和正式工单提交；工单详情与状态修改接口采用 `X-LiveHub-Admin-Key` 工作人员密钥保护。`submission_id` 由前端按每条消息生成 UUID。

## 1. 边界与命名

- 单小区服务，不包含 `community_id`、小区归属确认或跨小区隔离字段。
- Agent 类型固定为 `general`、`fault`、`billing`。人工处理是受控工单流程，不是第四个 Agent。
- 当前路由先使用前置识别结果：现场报修进 `fault`，查工单进 `general`，收费规则进 `billing`；混合咨询由 `general` 接待，混合诉求中现场报修优先。三个 Agent 复用同一知识集合。
- 请求类型固定为 `consultation`（咨询）、`fault_report`（报告故障）、`ticket_status`（查询工单）。账单争议仍由 `billing` Agent 接待，必要时创建人工处理工单。
- 工单类型为 `repair`（报修）和 `human_handoff`（人工处理），分别持久化在 SQLite 的独立表中。
- 前置识别输出 `LiveHubIntentResult`：`request_type`、`risk_facts`、`confidence`、`needs_clarification`。每个风险事实含固定 `code`、当前消息中的逐字 `evidence` 和 `source`（规则或模型）。现有代码包括困人、漏水接近电气设施、持续漏水、一般漏水和电梯停运；优先级仍由后续后端规则计算。
- 优先级为 `P0`、`P1`、`P2`。当前后端使用待物业确认的 `livehub-demo-v1` 演示规则；模型只辅助提取事实，不直接决定最终级别。`PriorityDecision` 返回优先级、`reason_code`、文字原因、规则集和原文证据。
- 首版不查询某户真实应缴、已缴、欠缴金额，也没有值班通知、送达确认或自动派工。

## 2. 数据模型

### 知识文档与出处

一篇知识文档包含 `source_id`、`title`、`content`、`document_type`、`version`、`validity_basis`，可选 `effective_date`、`expires_at`、`applicable_scope`、`section`、`page`、`event_start`、`event_end`、`source_file`。`document_type` 允许 `notice`、`fee_rule`、`equipment_manual`、`service_guide`。`applicable_scope` 表示楼栋、设施等适用范围，不用于确认用户所属小区。`source_file` 指向项目中保留的原稿文件，供出处核对。

`validity_basis=dated` 要求填写原件的生效日期；`undated_assumed_active` 用于原件没有日期、但项目明确决定继续作为演示资料使用的情况，此时 `effective_date` 必须为空，避免编造日期。`expires_at` 为空表示不自动到期。`event_start` 和 `event_end` 表示公告所述事件的发生日期；即使公告继续可检索，也不能把已过去的事件说成当前正在发生。

`source_id` 是文档的稳定标识，`(source_id, version)` 标识一个不可变版本；同一版本切片后还需用 `chunk` 定位。更新文档应发布新版本并使旧版本失效，不应让多个有效版本同时回答同一规则。检索过滤和新旧版本切换将在知识库改造阶段实现。

聊天回复中的 `citations` 为引用列表，每条包含单次回复的 `ref_id`，以及来源、版本、片段、预览和章节或页码。`grounded_claims` 把具体业务结论的文本与一个或多个 `ref_id` 关联。模型校验引用 ID 必须存在且不重复；“引用内容确实支持结论”的核验将在出处改造阶段实现。

现场报修的过渡期 `/chat` 响应还包含 `priority_decision`。服务端在分级前重新扫描当前消息，忽略未通过核验的模型事实；咨询或单纯查工单时该字段为空。该结果不表示已经建单、通知或派工。未来报修单应同时保存优先级、规则编号、文字原因及规则集版本。

第 6 步增加 `next_action`（`answer`、`clarify`、`repair_intake`、`human_handoff`、`ticket_status`）、`missing_fields` 和可选 `handoff_reason_code`。它们是 Agent 给出的受后端规则约束的流程建议，不是建单或通知结果。故障报告可追问位置及联系方式；需要核对某户实际账单或收费争议时建议人工处理。模型生成的自由文本不作为业务结论或操作完成证明。

### 报修工单 `RepairTicket`

正式记录至少包含：`ticket_id`、`submission_id`、`trace_id`、`conv_id`、`user_id`、`fault_category`、`description`、`location`、`contact`、`priority`、`priority_reason_code`、`status`、创建与更新时间，以及相关 `citation_source_ids`。

`location` 和 `contact` 可为空：信息不足时应追问，但明确紧急情况不应只因位置尚未补全而阻止记录。是否达到普通报修的最低建单信息要求，由后续工单流程决定。`user_id` 只是客户端提供的标识，**不能单独作为读取工单的授权凭据**。

### 人工处理工单 `HumanHandoffTicket`

正式记录至少包含：`ticket_id`、`submission_id`、`trace_id`、`conv_id`、`user_id`、`reason_code`、`summary`、`priority`、`priority_reason_code`、`status`、创建与更新时间，以及相关 `citation_source_ids`。收费争议、需要核对某户实际账单等问题进入此类工单；它不表示费用已经调整。

两类工单均使用相同的状态名称，但分别建表与独立管理：

| 状态 | 含义 | 首版允许的下一状态 |
| --- | --- | --- |
| `open` | 正式工单已创建，等待工作人员处理 | `in_progress` |
| `in_progress` | 工作人员已开始处理 | `resolved` |
| `resolved` | 工作人员标记问题已解决 | `closed` |
| `closed` | 工单归档 | 无 |

首版采用线性流转；取消、驳回、重开等操作需要另行定义业务规则。`open` 只表示数据库中已有正式工单，**不表示已通知或已派工**。

### 提交结果 `TicketSubmission`

提交结果与工单状态分开表示，包含 `submission_id`、`kind`、`state`、`priority`、`reason_code`，按状态附带 `ticket_id`、`retry_after_seconds` 或 `failure_code`：

| `state` | 可以对用户说什么 | `ticket_id` |
| --- | --- | --- |
| `created` | 正式工单已创建 | 必须有 |
| `queued` | 已进入备用队列，等待补写正式工单 | 必须没有 |
| `failed` | 提交失败，尚无工单 | 必须没有 |

`submission_id` 是客户端为**每条用户消息**生成的 UUID，即使这条消息最终不建单也要提供。重试同一消息必须复用它；`trace_id` 是单次 HTTP 请求的追踪标识，不能代替幂等键。后端遇到相同 `submission_id` 和相同内容时返回已有结果；同一 `submission_id` 携带不同内容时返回 `409 Conflict`。首版一次消息最多触发一项建单动作；混合诉求先处理紧急报修，再引导用户继续处理其他问题。

## 3. 目标 API

下列路径现已接入；工作人员接口必须在 `.env` 配置 `LIVEHUB_ADMIN_TOKEN`，未配置时拒绝管理访问。

| 接口 | 用途 | 返回或权限约定 |
| --- | --- | --- |
| `POST /chat` | 聊天、物业咨询、报修或人工处理入口 | 返回 `LiveHubChatResponse`；有建单动作时包含 `ticket_submission`。 |
| `GET /ticket-submissions/{submission_id}` | 查询备用队列补写后的提交结果 | 只返回提交状态与正式工单号，不返回工单正文；访问保护须在接入时实现。 |
| `GET /repair-tickets/{ticket_id}` | 查询正式报修工单 | 不得仅凭可伪造的 `user_id` 开放详情；工作人员访问须鉴权。 |
| `PATCH /repair-tickets/{ticket_id}/status` | 修改报修处理状态 | 仅工作人员可用，校验状态流转。 |
| `GET /handoffs`、`GET /handoffs/{ticket_id}` | 查询正式人工处理工单 | 仅工作人员可用；保留现有路径并增加鉴权。 |
| `PATCH /handoffs/{ticket_id}` | 修改人工处理状态 | 仅工作人员可用，校验状态流转。 |
| `POST /knowledge/add` | 直接写入已禁用 | 返回 409；本小区知识只通过受控的原稿清单与容器内同步脚本更新。 |

`POST /chat` 的目标请求示例：

```json
{
  "message": "3 号楼电梯停了，没有人被困",
  "user_id": "resident-001",
  "conv_id": "conv-001",
  "submission_id": "24cd15a7-51bc-4a0c-b245-0fc163cf83cb"
}
```

目标响应示例（具体分级仅为契约示例）：

```json
{
  "trace_id": "trc-example",
  "conv_id": "conv-001",
  "response": "报修工单已创建，工单号 RP-EXAMPLE。",
  "request_type": "fault_report",
  "agent_type": "fault",
  "citations": [],
  "grounded_claims": [],
  "ticket_submission": {
    "submission_id": "24cd15a7-51bc-4a0c-b245-0fc163cf83cb",
    "kind": "repair",
    "state": "created",
    "ticket_id": "RP-EXAMPLE",
    "priority": "P1",
    "reason_code": "ELEVATOR_STOPPED",
    "retry_after_seconds": null,
    "failure_code": null
  },
  "needs_clarification": false,
  "missing_fields": []
}
```

咨询类回复没有建单动作时，`ticket_submission` 为 `null`。需要补充报修信息时，设置 `needs_clarification=true` 和 `missing_fields`，不得声称已经建单。即使建单失败，`/chat` 也应返回可解析的结构化结果，并明确说明失败；具体 HTTP 错误码由实现阶段结合客户端重试策略确定。

## 4. 与现有实现的关系

当前 `/chat` 在检索和回答前调用 LiveHub 专用 `IntentRecognizer`、后端优先级规则和三 Agent 编排器。满足受理条件时，后端提交工单并返回 `ticket_submission`。普通报修信息不足时先追问位置与联系方式，P0 紧急风险即使缺少这些信息仍记录。正式工单位于持久化挂载的 `LiveHubBackend/data/handoffs/livehub.db`，两类工单分别建表；Redis 队列每 10 秒尝试补写，服务每 6 小时制作 SQLite 在线备份。工作人员接口可查询和线性修改状态；聊天中的查单请求不会绕过鉴权。备份与容灾演练仍需在实际部署环境持续执行。
