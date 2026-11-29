# LiveHub 小区物业服务助手

LiveHub 面向本小区的物业咨询、现场报修和收费规则答疑。Python FastAPI 提供三 Agent 路由、可核对原稿的知识引用和正式工单提交；Vue 前端显示风险分级、出处及真实提交状态。

- [改造计划](LiveHub改造计划.md) · [数据与接口契约](LiveHub数据与接口契约.md)
- [后端运行说明](LiveHubBackend/README.md) · [前端运行说明](LiveHubFrontend/README.md)

## 运行

在 `LiveHubBackend/` 配置 `.env`（参考 `.env.example`，设置模型连接、Redis 密码和 `LIVEHUB_ADMIN_TOKEN`），然后执行：

```sh
cd LiveHubBackend
docker compose up -d --build
```

Compose 使用独立 Redis 与 ChromaDB 服务，应用容器通过网络访问 ChromaDB；无需在宿主机安装 ChromaDB。物业原稿保留在 `LiveHubBackend/knowledge_sources/`，启动时同步到 `livehub_knowledge` 独立集合。

前端在 `LiveHubFrontend/` 执行 `npm install` 与 `npm run dev`，生产构建用 `npm run build`。

## 功能边界

账单 Agent 只解释公示收费规则。核对某户金额或收费争议会创建人工处理单，不读取实际应缴、已缴或欠缴金额。报修优先级由后端的 `livehub-demo-v1` 演示规则计算，待物业确认。正式工单已创建、等待 Redis 补写和提交失败是三种不同结果；首版不提供值班通知、派工或住户自助查单。
