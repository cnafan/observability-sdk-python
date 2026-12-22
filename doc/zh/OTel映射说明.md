# OTel 映射说明

[English](../en/otel-mapping.md) · [信号目录](信号目录.md) · [API 参考](API参考.md) · [配置指南](配置指南.md)

SDK 在创建 OpenTelemetry 数据前，会按随包 YAML 校验输入。本文说明 Python API 调用如何变成导出的 Trace、Metric 和 Log。示例使用合成的 Task-T 场景，数值仅作示意，不是真实业务耗时。每种信号的属性白名单和必填字段见[信号目录](信号目录.md)。

## Traces

| Python 输入 | OpenTelemetry 输出 | 说明 |
|---|---|---|
| `trace("SendMessage", SignalKind.CLIENT, attrs)` | 名为 `SendMessage` 的 `CLIENT` Span | 应用控制开始、状态和结束；OpenTelemetry 生成 Trace/Span ID |
| `trace("workflow", SignalKind.INTERNAL, attrs)` | 名为 `workflow` 的 `INTERNAL` Span | Workflow 根 Span |
| `trace("step.<name>", SignalKind.INTERNAL, attrs)` | 名为 `step.<name>` 的 `INTERNAL` Span | 名称为前缀加步骤名 |
| `trace("substep.<name>", SignalKind.INTERNAL, attrs)` | 名为 `substep.<name>` 的 `INTERNAL` Span | 名称为前缀加子步骤名 |
| `extension.name="task-t"` | `gen_ai.agent.a2at.extension.name="task-t"` | 短输入名通过 YAML 映射到声明的 `otel_name` |
| `task.type="diagnosis"` | `gen_ai.agent.a2at.task.type="diagnosis"` | Task-T 要求非空的 `task.type` |
| `operation.name="SendMessage"` | `gen_ai.agent.a2a.operation.name="SendMessage"` | A2A 协议属性前缀 |
| `workflow.id="wf-001"` | `gen_ai.agent.a2at.workflow.id="wf-001"` | Workflow 属性前缀 |
| `gen_ai.agent.name="diagnosis-agent"` | `gen_ai.agent.name="diagnosis-agent"` | 标准 GenAI 属性保持声明名称 |
| `error.type="timeout"` | `error.type="timeout"` | 标准 OTel 属性 |

Span 名称按原样导出。A2A 协议 Span 使用 `CLIENT` 或 `SERVER`；Workflow 和 Agent Span 使用 `INTERNAL`。属性可使用 YAML 短名称或声明的完整 OpenTelemetry 名称，但同一属性不能同时传入两种形式。

`span.ok()` 将状态设为 `OK`；`span.error()` 设为 `ERROR`；`span.error(exception)` 还会添加 `exception` 事件，包含 `exception.type`（`module.qualname`）和清理后的 `exception.message`，不包含堆栈。结束 Span 不会推断业务结果。流与订阅的 `-event` / `-end` Span 是基于传入 `parent` 或当前上下文的普通父子 Span，不是带 Link 的根 Span。`A2AStreamCancellation` 可为服务端 `SendStreamingMessage-end` Span 添加 `a2a.stream.cancelled=true`、`gen_ai.agent.a2a.operation.name=SendStreamingMessage` 以及可选的 `gen_ai.agent.a2at.extension.name`。

## Metrics

| Python 输入 | OpenTelemetry 输出 | 说明 |
|---|---|---|
| `metric("task.duration", 42.0, attrs, span=span)` | Histogram `gen_ai.agent.a2at.task.duration`，单位 `s`，样本 `42.0` | 每次观测传入一个时长；OpenTelemetry 聚合 count、sum 和 buckets |
| `metric("task.count", 1, attrs, span=span)` | Counter `gen_ai.agent.a2at.task.count`，增量 `1` | Counter 单调递增；Metric 周期性导出 |
| `metric("negotiation.rounds", 3, attrs)` | Histogram `gen_ai.agent.a2at.negotiation.rounds`，单位 `{round}` | 整数 Histogram 样本 |
| `metric("gen_ai.client.inference.usage.input_tokens", 120, attrs)` | Counter `gen_ai.client.inference.usage.input_tokens`，单位 `{token}` | Token 用量 Counter |
| `metric("workflow.duration", 42.0, attrs)` | Histogram `gen_ai.agent.a2at.workflow.duration`，单位 `s` | 规则相同 |

Instrument 名称和单位来自 YAML 的 `otel_name` 与 `unit`。时长 Metric 使用秒（`s`）。计数 Counter 单位为空；Token Counter 使用 `{token}`；协商轮次 Histogram 使用 `{round}`。Metric 属性使用与 Trace/Log 相同的声明 OpenTelemetry 名称。A2A 协议 Metric 要求 `operation.name`；SDK 会在其上写入 `gen_ai.system=a2a`。A2A-T Metric 要求各自配置的维度，例如 `task.duration` 和 `task.count` 要求 `task.type`。

导出的 Metric 数据点是聚合快照，不是单次调用。周期导出或 shutdown 可能再次发出相同的累计值，因此不要把连续的累计快照当作独立测量相加。不同直方图聚合类型或不兼容的桶不能简单合并；请检查 Collector 转换和后端支持。

## Logs

| Python 输入 | OpenTelemetry 输出 | 说明 |
|---|---|---|
| `log("message", LogSeverity.INFO, body, attrs, span=span)` | 事件名为 `message` 的 LogRecord | 结构化 A2A-T 消息日志；`extension.name` 选择属性白名单 |
| `log("agent.lcm", LogSeverity.INFO, body, attrs)` | 事件名为 `agent.lcm` 的 LogRecord | Agent 生命周期日志 |
| `log_record(LogSeverity.INFO, body, attrs, event_name="audit")` | 事件名为 `audit` 的通用 LogRecord | 通用 OpenTelemetry 日志；适用通用日志值规则，而非结构化白名单 |
| `log_record(LogSeverity.INFO, body, attrs)` | 不带事件名的通用 LogRecord | `event_name` 可选 |

结构化日志事件名按原样导出（`message`、`workflow`、`step`、`substep`、`agent.lcm`）。`log()` 将记录时间戳设为当前时间；`log_record()` 接受可选的带时区 `datetime`（无时区按 UTC 处理）或从 Unix epoch 起算的非负纳秒整数，省略时使用当前时间。严重级别 `TRACE`、`DEBUG`、`INFO`、`WARN`、`ERROR`、`FATAL` 映射为对应的 OpenTelemetry 严重级别数字和文本。传入 `span=` 或 `context=` 会把记录关联到该 Span 或上下文；否则使用当前上下文。`capture_a2a_payloads=False` 时，结构化 `message` 正文变为 `[REDACTED]`；通用日志和其他日志正文不受该策略替换。`redact_sensitive_data=True` 会清理字符串中的凭据与 URL，并整值屏蔽通用日志的敏感键。传入 `log_record()` 的异常只添加 `exception.type` 和 `exception.message`，不导出堆栈。

## Resource 与 Instrumentation Scope

三个 Provider 共用同一 `Resource`。SDK 将 `service.name` 设为配置的 `service_name`，并按与 Java 兼容的规则解析 `service.instance.id`（`OTEL_RESOURCE_ATTRIBUTES` 中最后一个匹配项生效，trim 并做 URL 解码且保留 `+`；空白、非法或超过 200 字符时回退为 UUID）。完整规则见[配置指南](配置指南.md)。

Tracer、Meter 和 Logger 的 Instrumentation Scope 名称均为 **`a2at.observability`**。Scope 与 Resource 不同：Scope 标识 SDK 插桩库，`service.name` 和 `service.instance.id` 标识服务实例。本 SDK 不设置 Scope 版本。

## Exemplar

MeterProvider 使用 `TraceBasedExemplarFilter`。调用 `metric(..., span=span)` 时，测量值使用该 Span 的 OpenTelemetry 上下文记录；未传 `span=` 时使用当前上下文。若当前 Trace 上下文被采样且 Metric 聚合支持 exemplar，OpenTelemetry 可能附加基于 Trace 的 exemplar。exemplar 的创建和查询可见性取决于采样、Metric Exporter、Collector 和后端支持；并非每个样本都有 exemplar。Metric 类型和单位见[信号目录](信号目录.md)。

## 跟随一个 Task-T 示例

本地 Collector 的 debug exporter 可以显示一个 `SendMessage` Span；在传入 `span=span` 时，一条共享其 Trace/Span ID 的 `message` 日志；`gen_ai.agent.a2at.task.duration` 的 count 为 1、sum 为 42 秒；以及 `gen_ai.agent.a2at.task.count` 增加 1。实际输出取决于 Collector pipeline 和后端。若信号缺失，请按[运维排障](运维排障.md)检查插桩、拒绝诊断、批处理和导出。

跨线程和跨进程的上下文传播见 [API 参考](API参考.md)中的传播辅助方法，以及[长周期任务与 Webhook](长周期任务与Webhook.md)。
