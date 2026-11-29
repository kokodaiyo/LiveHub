# LiveHub 项目简历素材

## 项目背景

面向单小区物业服务，将收费规则咨询、现场报修与人工处理纳入可追溯的 Agent 工作流。系统重点解决资料出处不可靠、紧急风险误判、模型回复虚称操作完成和工单写入失败时状态不清的问题。

## 技术栈

Python、FastAPI、Vue、Redis、独立 ChromaDB 服务、SQLite、Prometheus、Docker Compose、Anthropic / OpenAI 兼容模型接口。

## 工程重点

- 三 Agent 路由：通用接待、故障处理、账单规则答疑；四份版本化 Markdown Skills 管理流程边界。
- 知识治理：本小区原稿由 manifest 管理，独立集合幂等同步；引用逐字核对原稿和有效期，历史公告不冒充当前事件。
- 风险与工单：后端扫描当前原文决定 P0/P1/P2；报修和人工处理分别建 SQLite 表，`submission_id` 幂等，线性状态流转。
- 可靠性：SQLite 短暂重试后转入 Redis 备用队列；补写成功、等待补写和两处失败都有准确结构化结果。
- 安全与观测：工单管理接口用工作人员密钥保护；`trace_id` 贯穿请求，Prometheus 记录阶段与提交结果。
- 验证：容器内 73 项单元测试通过；真实 `/chat` 场景覆盖三个 Agent、出处、P0/P1/P2、账单争议和混合诉求。详见《LiveHub测试报告.md》。

## 可用于简历的描述

构建 LiveHub 小区物业服务 Agent：基于 FastAPI、Vue、Redis、ChromaDB 和 SQLite 实现三 Agent 路由、带原稿出处的 RAG、后端风险分级与两类工单。设计 `submission_id` 幂等、Redis 备用队列及补写机制，使“已创建／等待补写／提交失败”与真实持久化结果一致；通过固定场景回归、`trace_id` 和 Prometheus 验证与观察关键链路。部署采用 Docker Compose 独立服务与持久化卷。

## 边界

当前分级规则是待物业确认的演示规则。首版没有值班通知、送达确认、自动派工、住户自助查单或某户实际账单查询；工作人员访问控制仍需在正式上线前升级为可审计的身份系统。
