# Prometheus 指标与查询

本文记录 LiveHub 暴露的 Prometheus 指标，以及在 Prometheus 查询页面中查看这些指标的方法。

## 访问入口

| 地址 | 用途 |
| --- | --- |
| `http://localhost:8000/metrics` | LiveHub 应用暴露的 Prometheus 原始指标文本 |
| `http://localhost:9090` | Prometheus 查询页面；输入 PromQL 查询已抓取并保存的时序数据 |

应用 `/metrics` 能返回文本，只代表应用暴露了指标；Prometheus 是否成功抓取，需要在 Prometheus 页面选择 **Status → Targets** 检查 `livehub-app` 的状态。当前配置每 10 秒抓取一次应用指标。

Prometheus 查询页面的基本操作：

1. 在顶部输入 PromQL 表达式。
2. 点击 **Execute** 执行。
3. 在 **Table** 查看当前结果，或在 **Graph** 查看所选时间范围内的变化。
4. 如果没有结果，检查查询时间范围、指标是否已产生样本，以及 **Status → Targets** 中的抓取状态。

## PromQL 基本概念

Prometheus 的查询语言叫 **PromQL**。

- 指标名用于选择一类数据，例如 `livehub_http_requests_total`。
- `{...}` 用于按标签筛选，例如 `{path="/chat",method="POST"}`。
- `sum by (标签)` 用于按某些标签分组求和。
- `rate(计数器[5m])` 计算计数器过去 5 分钟的每秒平均增长速率。
- Histogram（直方图）通常包含 `_bucket`、`_sum` 和 `_count`：`_bucket` 表示累计区间计数，`_sum` 是观测值总和，`_count` 是观测次数。
- HTTP 和客服阶段耗时的单位是秒；Agent 延迟指标 `agent_latency_ms` 的观测值单位是毫秒。

以请求计数为例：

```promql
livehub_http_requests_total
```

选择所有请求计数，并按接口路径合并：

```promql
sum by (path) (livehub_http_requests_total)
```

计数器是进程启动以来的累计值；查看一段时间内的请求速率时，使用 `rate`。

## Prometheus 抓取目标状态

检查 Prometheus 是否能抓取目标：

```promql
up
```

`1` 表示抓取成功，`0` 表示抓取失败。只查看 LiveHub 应用目标：

```promql
up{job="livehub-app"}
```

## HTTP 请求指标

### 请求累计数

按 HTTP 方法、路由和状态码查看累计请求数：

```promql
livehub_http_requests_total
```

按路由汇总：

```promql
sum by (path) (livehub_http_requests_total)
```

查看最近 5 分钟每秒请求速率：

```promql
sum by (method, path, status) (
  rate(livehub_http_requests_total[5m])
)
```

查看最近 5 分钟 5xx 请求速率：

```promql
sum by (path) (
  rate(livehub_http_requests_total{status=~"5.."}[5m])
)
```

### HTTP 请求耗时直方图

直接查看 `/chat` 的累计耗时桶：

```promql
livehub_http_request_duration_seconds_bucket{
  method="POST",
  path="/chat"
}
```

查看最近 5 分钟 `/chat` 请求耗时的平均值，单位为秒：

```promql
sum(rate(livehub_http_request_duration_seconds_sum{
  method="POST",
  path="/chat"
}[5m]))
/
sum(rate(livehub_http_request_duration_seconds_count{
  method="POST",
  path="/chat"
}[5m]))
```

估算最近 5 分钟 `/chat` 请求的 P95 耗时，单位为秒：

```promql
histogram_quantile(
  0.95,
  sum by (le) (
    rate(livehub_http_request_duration_seconds_bucket{
      method="POST",
      path="/chat"
    }[5m])
  )
)
```

`P95` 表示约 95% 的请求耗时不超过该值。直方图的 `le` 标签表示桶的上界，计算分位数时必须保留它。由于这是估算值，精度受应用配置的桶边界影响。

## 客服链路阶段指标

当前对话阶段包括 `memory_read`、`rag`、`agent`、`memory_write`。`outcome` 标签表示阶段结果，例如 `success` 或 `failure`。

按阶段和结果查看最近 5 分钟的平均耗时，单位为秒：

```promql
sum by (stage, outcome) (
  rate(livehub_chat_stage_duration_seconds_sum[5m])
)
/
sum by (stage, outcome) (
  rate(livehub_chat_stage_duration_seconds_count[5m])
)
```

查看每个阶段最近 5 分钟的 P95 耗时，单位为秒：

```promql
histogram_quantile(
  0.95,
  sum by (stage, le) (
    rate(livehub_chat_stage_duration_seconds_bucket{
      outcome="success"
    }[5m])
  )
)
```

查看各阶段失败次数的累计值：

```promql
livehub_chat_stage_failures_total
```

查看最近 5 分钟各阶段每秒新增的失败数：

```promql
sum by (stage) (
  rate(livehub_chat_stage_failures_total[5m])
)
```

如果某个阶段从未失败，失败计数可能尚未产生对应的时间序列，因此查询结果可能为空，而不是显示 `0`。

## 用户画像更新指标

查看画像更新尝试次数：

```promql
livehub_profile_update_attempts_total
```

查看画像更新失败次数：

```promql
livehub_profile_update_failures_total
```

按结果查看最近 5 分钟的更新速率：

```promql
sum by (outcome) (
  rate(livehub_profile_update_attempts_total[5m])
)
```

## Agent 与工具监控指标

应用的 `/metrics` 样例还包含以下运行监控指标：

查看各 Agent 的成功率：

```promql
agent_success_rate
```

查看各 Agent 延迟直方图原始桶：

```promql
agent_latency_ms_bucket
```

计算各 Agent 的平均延迟，单位为毫秒：

```promql
sum by (agent) (rate(agent_latency_ms_sum[5m]))
/
sum by (agent) (rate(agent_latency_ms_count[5m]))
```

查看工具成功率：

```promql
tool_success_rate
```

查看监控模块自己的请求计数器：

```promql
requests_total
```

`requests_total` 是 PerformanceMonitor 中定义的独立指标，不等同于 `livehub_http_requests_total`。如果它没有被更新，显示 `0` 并不代表 HTTP 服务没有收到请求；HTTP 请求数量请以 `livehub_http_requests_total` 为准。

注意：`agent_latency_ms` 以毫秒记录观测值，但其 Histogram 使用的桶边界需要结合运行数据检查。如果大部分值都落在 `+Inf` 桶，基于它计算 P95 不够准确；平均值可通过 `_sum` 除以 `_count` 计算。

## Python 进程与运行时指标

Python Prometheus 客户端还会暴露进程和垃圾回收指标：

```promql
process_resident_memory_bytes
```

进程实际驻留内存，单位为字节。

```promql
process_virtual_memory_bytes
```

进程虚拟内存空间，单位为字节；它不等于实际物理内存使用量。

```promql
rate(process_cpu_seconds_total[5m])
```

最近 5 分钟的进程 CPU 时间增长速率。

```promql
process_open_fds
```

当前进程打开的文件描述符数量。

```promql
python_gc_collections_total
```

Python 各代垃圾回收的累计次数。相关 `python_gc_objects_collected_total` 和 `python_gc_objects_uncollectable_total` 分别统计回收对象数和无法回收对象数。

## 原始文本中的辅助指标

Prometheus Python 客户端可能为 Counter 和 Histogram 额外输出以 `_created` 结尾的时间戳指标。它们表示对应计数器或直方图序列的创建时间，日常请求量、耗时和错误率查询通常不需要使用这些指标。

## 指标与单次请求排障的区别

Prometheus 指标是按标签聚合的统计数据，不包含用户对话内容，也不用于查找某一个请求的 `trace_id`。排查单次请求时，应从 `/chat` 响应获取 `trace_id`，再在 LiveHub 应用日志中搜索它；查看整体请求量、耗时和失败趋势时，再使用 PromQL。
