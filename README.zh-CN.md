# OpenAN Python 可观测性 SDK

[English](README.md) | 简体中文

用于记录 A2A / A2A-T、Workflow 和 Agent 可观测性信号的 Python SDK。SDK 会校验信号名称和属性，将其转换为 OpenTelemetry 数据，并通过 OTLP 导出 Traces、Metrics 和 Logs。

```text
应用代码 ──> OpenAN SDK ──> OpenTelemetry SDK ──OTLP──> Collector
                       ├── A2A / A2A-T
                       ├── Workflow
                       └── Agent / Substep
```

## 信号范围

| 类别 | Traces | Metrics | Logs |
|---|---|---|---|
| A2A / A2A-T | A2A 消息、任务及流式/订阅调用；Task-T、Negotiation-T、Notification-T、Authorization-T | A2A 操作与流式耗时；七项 A2A-T 指标 | `message` 事件 |
| Workflow | Workflow 和 Step Span | Workflow 与 Step 的时长/计数 | `workflow` 和 `step` 事件 |
| Agent | Agent Substep Span | Substep 时长/计数与 Token 使用量 | `agent.lcm` 和 `substep` 事件 |

信号定义随包发布在 [`src/openan_observability_sdk/config/`](src/openan_observability_sdk/config/) 中。当前 A2A-T、Agent、Workflow 定义版本均为 `1.0.0`，与 Java 核心 SDK v1.0.0 对齐。本包移植 Java 核心行为及对应的公开能力，不包含 Java 专用适配模块（`observability-sdk-a2a-java`、`observability-sdk-log4j2`）。所有时长指标的单位均为**秒**（YAML 中为 `s`）。

完整 API 说明和信号维护流程见[API 参考](doc/zh/API参考.md)和[开发指南](doc/zh/开发指南.md)。

## 安装

需要 Python 3.10 或更高版本：

```powershell
python -m pip install .
```

支持 OTLP/gRPC 和 OTLP/HTTP protobuf。导出前请启动 Collector：gRPC 默认端口为 `4317`，HTTP/protobuf 默认端口为 `4318`。

## 快速开始

```python
from openan_observability_sdk import LogSeverity, ObservabilitySdk, SdkConfig, SignalKind

config = SdkConfig(
    service_name="diagnosis-agent",
    endpoint="http://localhost:4317",
    protocol="grpc",
)

with ObservabilitySdk.start(config) as sdk:
    observe = sdk.observe()
    task = {"extension.name": "task-t", "task.type": "diagnosis"}

    with observe.trace("SendMessage", SignalKind.CLIENT, task) as span:
        with span.make_current():
            observe.log(
                "message",
                LogSeverity.INFO,
                "诊断完成",
                task,
                span=span,
            )
            result = {"task.type": "diagnosis", "task.status": "completed"}
            observe.metric("task.duration", 42.0, result, span=span)  # 单位：秒
            observe.metric("task.count", 1, result, span=span)
            span.ok()

    if not sdk.flush(timeout=10):
        raise RuntimeError("OTLP flush failed or timed out")
```

`ObservationSpan` 支持上下文管理器，退出时会结束 Span。需要子任务继承当前 Span 时，用 `with span.make_current():` 建立 OpenTelemetry 上下文。`span.error()` 仅标记失败；`span.error(exception)` 添加名为 `exception` 的事件，仅包含 `exception.type` 和清理后的 `exception.message`（不导出堆栈），并标记失败；`span.error(None)` 会被拒绝。异常离开 Span 上下文管理器时也会自动标记失败。`capture_a2a_payloads=False` 会移除 A2A 的 `request`/`response` 属性，并把结构化 `message` 日志正文替换为字面量 `[REDACTED]`；其他日志和异常消息不受影响。`redact_sensitive_data` 默认为 `False`，开启后才会清理凭据与 URL。

## Workflow 与 Agent

```python
from openan_observability_sdk import LogSeverity, ObservabilitySdk, SignalKind

with ObservabilitySdk.start() as sdk:
    observe = sdk.observe()
    workflow = {
        "workflow.id": "wf-001",
        "workflow.type": "fault-diagnosis",
        "workflow.status": "running",
    }

    with observe.trace("workflow", SignalKind.INTERNAL, workflow) as span:
        observe.metric("workflow.duration", 42.0, {
            "workflow.type": "fault-diagnosis",
            "workflow.status": "completed",
            "workflow.automated": True,
        }, span=span)
        observe.metric("workflow.count", 1, {
            "workflow.type": "fault-diagnosis",
            "workflow.status": "completed",
        }, span=span)
        observe.log("workflow", LogSeverity.INFO, "workflow completed", {
            **workflow,
            "workflow.status": "completed",
        }, span=span)
        span.ok()

    agent = {
        "gen_ai.agent.name": "diagnosis-agent",
        "substep.name": "retrieve-alarms",
        "substep.status": "active",
    }
    with observe.trace("substep.retrieve-alarms", SignalKind.INTERNAL, agent) as span:
        observe.metric("substep.duration", 50.0, {
            "gen_ai.agent.name": "diagnosis-agent",
            "substep.status": "success",
        }, span=span)
        observe.metric("gen_ai.client.inference.usage.input_tokens", 120, {
            "gen_ai.operation.name": "chat",
            "gen_ai.provider.name": "openai",
            "gen_ai.agent.name": "diagnosis-agent",
            "gen_ai.request.model": "model-1",
            "gen_ai.token.modality": "text",
        }, span=span)
        observe.metric("gen_ai.client.inference.usage.output_tokens", 80, {
            "gen_ai.operation.name": "chat",
            "gen_ai.provider.name": "openai",
            "gen_ai.agent.name": "diagnosis-agent",
            "gen_ai.request.model": "model-1",
            "gen_ai.token.modality": "text",
        }, span=span)
        observe.log("substep", LogSeverity.INFO, "substep completed", agent, span=span)
        span.ok()
```

## 低层 A2A 辅助接口

当官方 A2A 实现持有 Span 时，可用 `observe.enrich_a2a_span(span, name, attributes)` 补充属性。仅当 SDK 启用、Span 正在录制且名称是已配置的 A2A 名称时返回 `True`；不创建或结束 Span，也不要求必填属性。`observe.borrow_a2a_span(span, name, attributes)` 返回绑定同一录制中 Span 的 `ObservationSpan`（`owned=False`），关闭或结束该句柄不会结束底层 Span。两者与 `trace()` 使用相同的扩展与属性规则。

`A2AStreamCancellation` 注册在批处理器之前。在官方流订阅的 cancel 调用外使用 `with A2AStreamCancellation.make_current("task-t"):`，服务端 `SendStreamingMessage-end` Span 会写入 `gen_ai.agent.a2a.operation.name=SendStreamingMessage`、`a2a.stream.cancelled=True` 以及可选的扩展名。

## Trace Context 传播

`TraceContextPropagation` 可用于 HTTP Header 等调用方持有的映射载体，仅传播 W3C `traceparent`/`tracestate`，不传播 baggage。`inject(carrier, context=None, *, setter=None)` 支持显式上下文和自定义 setter。`extract(carrier, getter=None)` 从 root 上下文提取；`extract_to_current(carrier, getter=None)` 在当前上下文基础上提取并 attach。`capture()`、`run_with_extracted(carrier, callback, getter=None)` 和 `wrap(context, task)` 用于异步任务，并在结束后恢复工作线程原有上下文。自定义 getter 可以是 `(carrier, key)` 可调用对象，或带 `get(carrier, key)`（可选 `keys(carrier)`）的对象；自定义 setter 可以是 `(carrier, key, value)` 可调用对象，或带 `set(carrier, key, value)` 的对象。

```python
from openan_observability_sdk import ObservabilitySdk, SignalKind, TaskTraceContext, TraceContextPropagation

with ObservabilitySdk.start() as sdk:
    observe = sdk.observe()
    headers: dict[str, str] = {}

    with observe.trace("SendMessage", SignalKind.CLIENT, {"operation.name": "SendMessage"}) as span:
        with span.make_current():
            TraceContextPropagation.inject(headers)
            saved = TaskTraceContext.capture()

    with TraceContextPropagation.extract_to_current(headers):
        with observe.trace("SendMessage", SignalKind.SERVER, {"operation.name": "SendMessage"}) as server:
            server.ok()

    # 仅将冻结的 traceparent/tracestate 映射与持久化任务一起保存。
    if saved is not None:
        restored = saved.restore()  # 远程 Context，不继承当前工作线程的 Span
```

`TaskTraceContext.from_headers(mapping)` 只接受 `traceparent`/`tracestate`，忽略其他字段，校验 SpanContext；无有效上下文时返回 `None`。`saved.headers` 为只读映射。

## OTLP 配置

`SdkConfig` 中显式设置的值优先于 OpenTelemetry 环境变量。

| `SdkConfig` 字段 | 环境变量 | 默认值 |
|---|---|---|
| `endpoint` | `OTEL_EXPORTER_OTLP_ENDPOINT` | gRPC：`http://localhost:4317`；HTTP/protobuf：`http://localhost:4318` |
| `protocol` | `OTEL_EXPORTER_OTLP_PROTOCOL` | `grpc`，也支持 `http/protobuf` |
| `service_name` | `OTEL_SERVICE_NAME` | `unknown_service` |
| `metric_interval`（秒） | `OTEL_METRIC_EXPORT_INTERVAL`（毫秒） | 60 秒，最小 1 毫秒 |
| `headers` | `OTEL_EXPORTER_OTLP_HEADERS` | 无请求 Header |
| `trusted_certificate` | `OTEL_EXPORTER_OTLP_CERTIFICATE` | 系统信任库 |
| `export_timeout`（秒） | `OTEL_EXPORTER_OTLP_TIMEOUT`（毫秒） | 10 秒；`0` 表示无导出截止时间 |
| `histogram_aggregation` | `OTEL_EXPORTER_OTLP_METRICS_DEFAULT_HISTOGRAM_AGGREGATION` | `explicit_bucket_histogram`；也支持 `base2_exponential_bucket_histogram` |
| `capture_a2a_payloads` | — | `True` |
| `redact_sensitive_data` | — | `False` |
| `enabled` | — | `True` |
| `span_batch` / `log_batch` | — | 队列 `2048`、批次 `512`、延迟 `5s` / `1s`；延迟和超时均接受 `0` |

HTTP/protobuf 请填写 Collector 基础 URL；SDK 会补上 `/v1/traces`、`/v1/metrics` 和 `/v1/logs`。配置双向 TLS 时，需要同时设置 `client_certificate` 和 `client_private_key`。自定义 CA 或客户端证书要求使用 `https`。环境变量 Header 值会做百分号解码（`+` 解码为空格）；直接传给 `SdkConfig.headers` 的值保持原样。`service.instance.id` 与 Java 一致：`OTEL_RESOURCE_ATTRIBUTES` 中最后匹配项优先（trim、URL 解码、保留 `+`）；空白、非法或超过 200 字符时回退为 UUID。三个 Provider 共用同一 Resource，`service.name` 始终使用配置值。

`histogram_aggregation=explicit_bucket_histogram` 对五个 A2A-T 时长直方图使用以秒为单位的固定边界；`base2_exponential_bucket_histogram` 对所有直方图使用指数直方图。MeterProvider 使用 `TraceBasedExemplarFilter`，因此 `observe.metric(..., span=span)` 可关联基于 Trace 的 exemplar；exemplar 是否可见还取决于 Collector/后端。

OpenTelemetry Python 要求批处理器超时为正数，因此 `BatchConfig.export_timeout=0` 会映射为处理器默认值（30000 毫秒）。`SdkConfig.export_timeout=0` 映射为一个很大的正数超时，因为 `None` 会回退到环境变量/默认值；这是对 Java“无截止时间”的近似，而不是字面上的无限超时。

运行中调用 `sdk.set_enabled(False)` 可暂停 SDK 新建记录；`close()` 不会清除启用开关。`sdk.update_exporters(config)` 会先刷新，再替换 OTLP Exporter；只允许修改 endpoint、protocol、headers、export timeout 和 TLS。服务名、Metric 间隔、直方图聚合、payload/脱敏策略以及 Span/Log 批处理参数在 Provider 创建后固定；`enabled` 不参与比较也不会被应用。被拒绝、失败或已关闭时返回 `False` 而不抛异常；旧 Exporter shutdown 失败时返回 `False`，但不回滚替换。

运行诊断：`sdk.runtime_status()`（`enabled`、`closed`、`reconfiguring`）、`sdk.signal_definition_versions()`、`sdk.diagnostic_summary()`（包含 `sdkVersion` 与 Provider 固定来源字段）以及 `sdk.export_failure_counts()`（`trace`、`metric`、`log` 累计值，永不因 flush/update 清零）。`SdkConfig.diagnostic_summary(environ=None)` 返回非敏感设置及其 `builder`/`environment`/`default` 来源。`flush(timeout)` 在 Provider 刷新失败/超时，或自上次 flush 后出现新导出失败时返回 `False`；`force_flush()` 为别名。低层 Provider 可通过 `sdk.get_tracer_provider()`、`get_meter_provider()`、`get_logger_provider()`、同名属性以及不可变的 `sdk.providers` 映射访问；由 SDK 创建的 `observe` 也提供相同 getter。

## 开发

以可编辑模式安装：

```powershell
python -m pip install -e .
```

运行自包含测试和 Lint 检查（不依赖 Collector 或网络）：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m ruff check src tests
```

Commit 使用 Conventional Commits 格式，并包含 DCO sign-off。更新信号定义时，需要递增对应 YAML 版本，并同步更新中英文 API 参考和开发指南。Python 包仅移植 Java 核心模块，Java 专用适配器不在范围内。

## 许可证

Apache License 2.0。详见 [LICENSE](LICENSE) 和 [NOTICE](NOTICE)。
