# OpenAN Python 可观测性 SDK：API 参考

[English](../en/api-reference.md) · [开发指南](开发指南.md)

本文介绍当前开发版本的公开 API，与 Java 核心 SDK v1.0.0 对齐。需要 Python 3.10 或更高版本。本包只覆盖 Java 核心模块，不移植 Java 专用适配器。所有时长指标单位为秒。

## 包与入口

公开类从 `openan_observability_sdk` 导入。通常在应用启动时创建一个 `ObservabilitySdk`，并在应用停止时关闭。

```python
from openan_observability_sdk import ObservabilitySdk, SdkConfig

with ObservabilitySdk.start(SdkConfig(service_name="diagnosis-agent")) as sdk:
    observe = sdk.observe()
    # 使用 observe 记录 Trace、Metric 和 Log。
```

## `ObservabilitySdk`

### `start(config=None)`

创建 Trace、Metric、Log 的 Exporter 及 OpenTelemetry Provider。未传入配置时使用 `SdkConfig()`，并读取支持的环境变量。

### `observe()`

返回此 SDK 实例关联的信号记录接口。

### `flush(timeout=10.0)`

等待待导出的 Trace、Metric 和 Log。超时时间单位为秒。只有三个 Provider 均在超时内完成，且自上次 `flush` 后未观测到 Exporter 失败时，才返回 `True`。

### `close()`

关闭 OpenTelemetry Provider 和 Exporter。重复调用安全。建议使用上下文管理器，确保代码块退出时完成关闭。

### 运行时控制与诊断

`enabled` / `is_enabled()` 表示 SDK 是否正在记录新观测数据；`set_enabled(bool)` 可在运行时修改，`close()` 后仍可调用。`close()` 幂等且不会清除启用开关。关闭开关前创建的 Span 仍可结束并导出。

`runtime_status()` 返回不可变快照，包含 `enabled`、`closed`、`reconfiguring`。`signal_definition_versions()` 返回随包 YAML 版本（`a2at`、`agent`、`workflow`）。`diagnostic_summary()` 返回当前生效的非敏感导出配置，并附加 `sdkVersion`（来自 `importlib.metadata`，失败时为 `"unknown"`）和 Provider 固定来源字段。`export_failure_counts()` 返回按 `trace`、`metric`、`log` 统计的累计导出失败批次数；flush 或更新 Exporter 不会清零。上述返回值均为副本/只读映射。

`update_exporters(config)` 先刷新再替换 OTLP Exporter，成功与否以布尔值返回，不抛异常。只允许修改 endpoint、protocol、headers、export timeout 和 TLS。服务名、Metric 间隔、直方图聚合、payload/脱敏策略以及 Span/Log 批处理参数在运行中的 Provider 上固定；`enabled` 不参与比较也不会被应用。被拒绝、已关闭或正在重配置时返回 `False`；更新过程中 SDK 被关闭时，替换 Exporter 会被 shutdown 且不会安装；旧 Exporter shutdown 失败返回 `False`，但不回滚已安装的替换。

第三方埋点可通过 `get_tracer_provider()`、`get_meter_provider()`、`get_logger_provider()`、同名属性以及不可变的 `providers` 映射访问低层 Provider；由 SDK 创建的 `observe()` 也提供相同 getter。

## `SdkConfig` 与 `BatchConfig`

显式设置优先于支持的 OpenTelemetry 环境变量。

| 字段 | 环境变量 | 默认值 | 说明 |
|---|---|---|---|
| `endpoint` | `OTEL_EXPORTER_OTLP_ENDPOINT` | gRPC：`http://localhost:4317`；HTTP/protobuf：`http://localhost:4318` | Collector 基础地址 |
| `protocol` | `OTEL_EXPORTER_OTLP_PROTOCOL` | `grpc` | `grpc` 或 `http/protobuf` |
| `service_name` | `OTEL_SERVICE_NAME` | `unknown_service` | OpenTelemetry `service.name` |
| `metric_interval` | `OTEL_METRIC_EXPORT_INTERVAL` | 60 秒 | 字段单位为秒，环境变量单位为毫秒；最小 1 毫秒 |
| `headers` | `OTEL_EXPORTER_OTLP_HEADERS` | 无 | 显式映射替代环境变量 Header，且不做百分号解码 |
| `trusted_certificate` | `OTEL_EXPORTER_OTLP_CERTIFICATE` | 系统信任库 | PEM CA 文件；要求使用 `https` |
| `client_certificate` + `client_private_key` | — | 无 | 双向 TLS 的 PEM 客户端证书和私钥；必须同时设置 |
| `export_timeout` | `OTEL_EXPORTER_OTLP_TIMEOUT` | 10 秒 | 字段单位为秒；`0` 表示无导出截止时间 |
| `histogram_aggregation` | `OTEL_EXPORTER_OTLP_METRICS_DEFAULT_HISTOGRAM_AGGREGATION` | `explicit_bucket_histogram` | 也可为 `base2_exponential_bucket_histogram` |
| `capture_a2a_payloads` | — | `True` | `False` 时移除 A2A request/response 属性，结构化 `message` 正文替换为 `[REDACTED]` |
| `redact_sensitive_data` | — | `False` | 开启凭据/URL 清理及通用日志敏感键整值屏蔽 |
| `enabled` | — | `True` | 初始采集状态 |
| `span_batch` | — | 队列 2048、批次 512、延迟 5 秒 | Span 批处理参数；延迟和超时均接受 0 |
| `log_batch` | — | 队列 2048、批次 512、延迟 1 秒 | Log 批处理参数；延迟和超时均接受 0 |

HTTP/protobuf 请填写 Collector 基础 URL；SDK 会补上 `/v1/traces`、`/v1/metrics` 和 `/v1/logs`。环境变量 Header 值按 `%XX` 解码（`+` 解码为空格），名称归一化为小写；归一化后重名、控制字符或格式错误会被拒绝，错误信息不回显值。直接传给 `SdkConfig.headers` 的值保持原样。

OpenTelemetry Python 要求批处理器超时为正数，因此 `BatchConfig.export_timeout=0` 映射为处理器默认值（30000 毫秒）。`SdkConfig.export_timeout=0` 映射为很大的正数 Exporter 超时，因为 `None` 会回退到环境变量/默认值；这是对 Java“无截止时间”的近似，而不是字面上的无限超时。

`explicit_bucket_histogram` 对五个 A2A-T 时长直方图使用以秒为单位的固定边界（`0.001` 至 `3600`）；`base2_exponential_bucket_histogram` 对所有直方图使用指数直方图。MeterProvider 使用 `TraceBasedExemplarFilter`；`metric(..., span=span)` 可关联 Trace 以支持 exemplar 采样（后端仍需支持才能看到 exemplar）。

`service.instance.id` 遵循 Java 规则：使用默认 Resource/`OTEL_RESOURCE_ATTRIBUTES`，最后匹配项优先，值会 trim 并 URL 解码（保留 `+`）；空白、非法或超过 200 字符时回退为 UUID。三个 Provider 共用同一 Resource，`service.name` 始终使用配置的 `service_name`。

`SdkConfig.diagnostic_summary(environ=None)` 返回不可变的字符串值映射，包含 `endpointOrigin`（仅 scheme 与 authority）、`protocol`、`serviceName`、`metricInterval`、`exportTimeout`、`histogramAggregation`、`histogramAggregationSource`、`captureA2aPayloads`、`redactSensitiveData` 以及 `*Source` 键（`builder`、`environment` 或 `default`）。不包含 Header、路径或 TLS 材料。

## `Observability`

`sdk.observe()` 返回的对象用于记录 Trace、Metric 和 Log。属性名可使用 YAML 中的短名称或对应的 OpenTelemetry 名称；同一个属性不能同时传入两种形式。`enabled` / `is_enabled()` 暴露共享的启用开关。无效信号会被丢弃，诊断日志只输出固定 reason（`UNKNOWN_SIGNAL`、`INVALID_KIND`、`INVALID_ATTRIBUTE`、`INVALID_TYPE`、`INVALID_VALUE`、`MISSING_REQUIRED_ATTRIBUTE`、`INVALID_EXTENSION`、`INVALID_ARGUMENT` 或 `INTERNAL_ERROR`），不包含调用方提供的名称或值；记录失败不会抛给调用方。

### `trace(name, kind, attributes=None, parent=None)`

启动并返回 `ObservationSpan`。Workflow 和 Agent Span 使用 `SignalKind.INTERNAL`；A2A Span 使用 `CLIENT` 或 `SERVER`（仅 Client/仅 Server 的名称会被强制校验）。可选的 `parent` 或当前上下文设置父级。所有 A2A 流/订阅 `-event` 与 `-end` Span 都是普通父子 Span，使用该上下文，而不是 root+Link；无有效上下文时自然成为根 Span。

扩展规则与 Java 一致：`SendMessage`/`SendStreamingMessage` 合并所选扩展的 Span 属性；`SendStreamingMessage-event`/`-end` 和 `SendPushNotification` 只允许 `extension.name`（事件 Span 使用 stream-event 属性集）；`SubscribeToTask-event`/`-end` 及其他 A2A 名称拒绝扩展。未携带扩展时，`SendStreamingMessage-event` 和 `SubscribeToTask-event` 使用 stream-event 集合，其他 A2A Span 使用通用 Span 集合。

```python
from openan_observability_sdk import ObservabilitySdk, SignalKind

with ObservabilitySdk.start() as sdk:
    observe = sdk.observe()
    attrs = {"workflow.id": "wf-001", "workflow.type": "diagnosis", "workflow.status": "running"}
    with observe.trace("workflow", SignalKind.INTERNAL, attrs) as span:
        span.ok()
```

### `metric(id, value, attributes=None, *, span=None)`

记录 Metric 样本。值必须有限且非负；`NaN`、无穷大、负值（包括下溢的负浮点数）和布尔值会被拒绝。整数 Metric 要求 Python `int`；Histogram 可使用整数或浮点数。Metric 标识可使用 YAML 短名称、非 A2A Metric 的 A2A-T 前缀短名称或 OpenTelemetry 名称。A2A Metric 只接受无前缀名称并要求 `operation.name`；`gen_ai.system` 校验为小写 `a2a` 并由 SDK 写入。非 A2A Metric 要求配置的所有必填维度存在，字符串维度不能为空白。时长 Metric 单位为秒。传入 `span` 后，会将其 OpenTelemetry 上下文关联到测量值，用于基于 Trace 的 exemplar 采样。

### `log(name, severity, body, attributes=None, *, span=None, context=None)`

记录结构化 Log。可将 Log 关联到 `ObservationSpan` 或 OpenTelemetry `Context`；两者都未传入时使用当前上下文。严重级别为 `TRACE`、`DEBUG`、`INFO`、`WARN`、`ERROR` 和 `FATAL`。消息 Log 需要已配置的 `extension.name`；命名日志包括 `workflow`、`step`、`substep`、`agent.lcm`。`capture_a2a_payloads=False` 时消息正文变为字面量 `[REDACTED]`，其他日志正文只做清理/截断。

### `log_record(severity, body, attributes=None, *, event_name=None, timestamp=None, exception=None, context=None)`

记录不使用预定义信号 Schema 的通用 OpenTelemetry Log。`timestamp` 接受带时区的 `datetime`（无时区按 UTC 处理）或从 Unix epoch 起算的非负纳秒整数；未提供时使用当前时间。属性支持字符串、布尔值、signed 64-bit 整数、有限浮点数和字符串数组；`None` 键/值、空白键、非有限数和不受支持的类型会被拒绝。`redact_sensitive_data=True` 时，匹配敏感键模式的键整值屏蔽，字符串和异常消息会被清理。异常只添加 `exception.type`（`module.qualname`）和 `exception.message`，不导出堆栈。`capture_a2a_payloads` 不影响通用日志或异常消息。

### `enrich_a2a_span(span, name, attributes)` 与 `borrow_a2a_span(span, name, attributes)`

`enrich_a2a_span` 为已有录制中的 OpenTelemetry Span 补充属性；仅当 SDK 启用、Span 正在录制且名称是已配置 A2A 名称时返回 `True`。不创建或结束 Span，不要求必填属性，使用与 `trace()` 相同的扩展规则，并按策略移除 payload。`borrow_a2a_span` 返回 `ObservationSpan`（`owned=False`），其 `context` 将底层 Span 叠加到当前上下文；关闭/结束句柄不会结束底层 Span。无效输入分别返回 `False`/`None`。

A2A Trace 名称使用 JSON-RPC 方法名，例如 `SendMessage`、`SendStreamingMessage`、`SubscribeToTask`、`GetTask`、`CancelTask`、`ListTasks` 和推送通知配置方法。`GetExtendedAgentCard` 与 `SendPushNotification` 仅支持 Client。流/订阅 `-event` Span 可记录任务状态及 Artifact 属性。消息 Log 使用名称 `message`。`SignalNames` 暴露与 Java 类一致的 Trace、Metric、Log 和属性输入名常量。

## `ObservationSpan`

`ObservationSpan` 支持上下文管理器。退出代码块时会结束 Span；重复调用 `close()` 或 `end()` 安全。

| 方法或属性 | 说明 |
|---|---|
| `valid` | 信号是否通过校验并创建了 Span |
| `context` / `span_context` | OpenTelemetry 上下文和 Span 上下文 |
| `attributes(mapping)` | 添加该 Trace 定义允许的属性；无效更新为原子丢弃，并输出固定诊断 reason |
| `ok()` | 将 Span 状态设为 OK |
| `error()` / `error(exception)` | `error()` 仅将状态设为 ERROR。`error(exception)` 添加 `exception` 事件，仅包含 `exception.type`（`module.qualname`）和清理后的 `exception.message`（不导出堆栈），并设为 ERROR；`error(None)` 会报错 |
| `make_current()` | 使该 Span 成为当前上下文的上下文管理器 |
| `close()` / `end()` | 结束自有 Span；无操作/借用句柄安全，借用句柄不会结束底层 Span |

## `TraceContextPropagation` 与 `TaskTraceContext`

`inject(carrier, context=None, *, setter=None)` 从传入或当前上下文写入 W3C `traceparent`/`tracestate`。`extract(carrier, getter=None)` 从 root 上下文提取，避免继承无关的工作线程上下文；`extract_to_current(carrier, getter=None)` 以当前上下文为 base 提取并 attach，供 `with` 使用。`capture()` 返回当前上下文；`run_with_extracted(carrier, callback, getter=None)` 在 root 提取的上下文中运行回调；`wrap(context, task)` 返回在指定上下文运行并在结束后恢复的 callable。载体可以是 Mapping；自定义 getter 可以是 `(carrier, key)` 可调用对象，或带 `get(carrier, key)`（可选 `keys(carrier)`）的对象；自定义 setter 可以是 `(carrier, key, value)` 可调用对象，或带 `set(carrier, key, value)` 的对象。不传播 baggage。

`TaskTraceContext.capture(context=None)` 从当前或传入上下文只捕获 W3C Trace Header，无有效 Span 时返回 `None`。`TaskTraceContext.from_headers(headers)` 只保留 `traceparent`/`tracestate`，忽略其他字段，校验提取的 SpanContext；缺失或非法时返回 `None`。`headers` 是冻结的 `MappingProxyType`；`restore()` 从 root 上下文提取并返回远程 OpenTelemetry `Context`。

```python
headers: dict[str, str] = {}
with observe.trace("SendMessage", SignalKind.CLIENT, {"operation.name": "SendMessage"}) as client:
    with client.make_current():
        TraceContextPropagation.inject(headers)
        saved = TaskTraceContext.capture()

with TraceContextPropagation.extract_to_current(headers):
    with observe.trace("SendMessage", SignalKind.SERVER, {"operation.name": "SendMessage"}) as server:
        server.ok()
```

## `A2AStreamCancellation`

`A2AStreamCancellation` 是 OpenTelemetry `SpanProcessor`，注册在批 Span 处理器之前。`with A2AStreamCancellation.make_current(extension=None):` 标记同步流取消调用；服务端 `SendStreamingMessage-end` Span 会写入 `gen_ai.agent.a2a.operation.name=SendStreamingMessage`、`a2a.stream.cancelled=True`，并在扩展是已配置扩展名时写入 `gen_ai.agent.a2at.extension.name`。

## 信号名称速查

完整名称、属性、类型和 Metric 维度由随包发布的 YAML 文件（版本 `1.0.0`）定义。

| 类别 | Traces | Metrics | Logs |
|---|---|---|---|
| A2A / A2A-T | `SendMessage`、`SendStreamingMessage`、`SubscribeToTask`、流/订阅事件与结束 Span、`GetTask`、`CancelTask`、`ListTasks`、推送通知方法 | A2A 操作/流式耗时；七项 A2A-T 指标（Task、Negotiation、Notification、Authorization） | `message` |
| Workflow | Workflow 和 Step Span | Workflow 与 Step 的时长/计数 | `workflow` 和 `step` 事件 |
| Agent | Agent Substep Span | Substep 时长/计数与 Token 用量 | `agent.lcm` 和 `substep` 事件 |

信号校验和 YAML 维护方式见[开发指南](开发指南.md)。
