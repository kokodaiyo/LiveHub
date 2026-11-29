# LiveHub 前端

Vue + Vite 界面连接 LiveHub FastAPI。对话区显示本小区知识原稿引用、演示风险分级、命中的 Skills，以及工单“已创建／等待补写／提交失败”状态；等待补写时不显示正式工单号。

在启动后端后运行：

```sh
npm install
npm run dev
```

生产构建：`npm run build`。默认开发后端为 `http://localhost:8000`，也可在界面修改 API 地址。前端为每条消息生成 `submission_id` UUID；管理接口需要工作人员密钥，前端不持有该密钥。知识资料由后端原稿清单管理，界面仅提供检索。
