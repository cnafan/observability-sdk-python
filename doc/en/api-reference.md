# OpenAN Observability SDK for Python: API Reference

[简体中文](../zh/API参考.md) · [Development Guide](development-guide.md)

This reference describes the public API in the current development build, aligned with the Java core SDK v1.0.0. Python 3.10 or later is required. The package covers the Java core module only; Java-specific adapter modules are not ported. All duration metrics use seconds.

## Package and entry point

Import public classes from `openan_observability_sdk`. Create one `ObservabilitySdk` when the application starts and close it when the application stops.

```python
from openan_observability_sdk import ObservabilitySdk, SdkConfig

with ObservabilitySdk.start(SdkConfig(service_name="diagnosis-agent")) as sdk:
    observe = sdk.observe()
    # Record traces, metrics, and logs with observe.
```

## `ObservabilitySdk`

### `start(config=None)`

Creates trace, metric, and log exporters and their OpenTelemetry providers. When omitted, `SdkConfig()` reads supported defaults from the environment.

### `observe()`

Returns the signal-recording facade associated with this SDK instance.

### `flush(timeout=10.0)`

Waits for pending traces, metrics, and logs. The timeout is in seconds. It returns `True` only when all providers finish in time and no exporter failure has been observed since the preceding `flush`.

### `close()`

Shuts down the OpenTelemetry providers and exporters. Repeated calls are safe. Use the SDK as a context manager so it closes when the block exits.

### Runtime controls and diagnostics

`enabled` / `is_enabled()` report whether new SDK telemetry is being recorded; `set_enabled(bool)` changes it at runtime and remains usable after `close()`. `close()` is idempotent and does not clear the enabled switch. Existing spans can still be ended after disabling.

`runtime_status()` returns an immutable snapshot with `enabled`, `closed`, and `reconfiguring`. `signal_definition_versions()` returns the bundled YAML versions (`a2at`, `agent`, `workflow`). `diagnostic_summary()` returns the active non-secret export settings plus `sdkVersion` (from `importlib.metadata`, or `"unknown"`) and the provider-fixed source fields. `export_failure_counts()` returns cumulative failed export batches keyed by `trace`, `metric`, and `log`; values are never reset by flush or exporter updates. All snapshots are copies/read-only mappings.

`update_exporters(config)` flushes and replaces the OTLP exporters, returning whether the update succeeded without raising. Only endpoint, protocol, headers, export timeout, and TLS material may change. Service name, metric interval, histogram aggregation, capture/redaction policy, and span/log batch settings are fixed for a running provider; `enabled` is neither compared nor applied. Rejected/closed/reconfiguring updates return `False`. If the SDK closes during an update, replacement exporters are shut down and not installed. Failure to shut down an old exporter returns `False` without rolling back the installed replacement.

Low-level providers for third-party instrumentation are available as `get_tracer_provider()`, `get_meter_provider()`, `get_logger_provider()`, matching properties, and the immutable `providers` mapping. The facade returned by `observe()` exposes the same getters when it was created by the SDK.

## `SdkConfig` and `BatchConfig`

Explicit values take precedence over supported OpenTelemetry environment variables.

| Field | Environment variable | Default | Notes |
|---|---|---|---|
| `endpoint` | `OTEL_EXPORTER_OTLP_ENDPOINT` | gRPC: `http://localhost:4317`; HTTP/protobuf: `http://localhost:4318` | Collector base address |
| `protocol` | `OTEL_EXPORTER_OTLP_PROTOCOL` | `grpc` | `grpc` or `http/protobuf` |
| `service_name` | `OTEL_SERVICE_NAME` | `unknown_service` | OpenTelemetry `service.name` |
| `metric_interval` | `OTEL_METRIC_EXPORT_INTERVAL` | 60 seconds | Field is seconds; environment value is milliseconds; minimum 1 ms |
| `headers` | `OTEL_EXPORTER_OTLP_HEADERS` | none | Explicit mapping replaces environment headers and is not percent-decoded |
| `trusted_certificate` | `OTEL_EXPORTER_OTLP_CERTIFICATE` | system trust store | PEM CA file; requires `https` |
| `client_certificate` + `client_private_key` | — | none | PEM client identity for mutual TLS; both are required |
| `export_timeout` | `OTEL_EXPORTER_OTLP_TIMEOUT` | 10 seconds | Field is seconds; `0` means no exporter deadline |
| `histogram_aggregation` | `OTEL_EXPORTER_OTLP_METRICS_DEFAULT_HISTOGRAM_AGGREGATION` | `explicit_bucket_histogram` | `explicit_bucket_histogram` or `base2_exponential_bucket_histogram` |
| `capture_a2a_payloads` | — | `True` | `False` omits A2A request/response attributes and replaces structured `message` bodies with `[REDACTED]` |
| `redact_sensitive_data` | — | `False` | Enables credential/URL cleaning and sensitive general-log key masking |
| `enabled` | — | `True` | Initial recording state |
| `span_batch` | — | queue 2048, batch 512, delay 5s | Span batch processor settings; delay and timeout accept 0 |
| `log_batch` | — | queue 2048, batch 512, delay 1s | Log batch processor settings; delay and timeout accept 0 |

For HTTP/protobuf, provide the Collector base URL; the SDK appends `/v1/traces`, `/v1/metrics`, and `/v1/logs`. Environment header values are percent-decoded (`%XX`; `+` becomes a space) and normalized to lowercase names; duplicate names after normalization, control characters, or malformed values are rejected without echoing values. Values in `SdkConfig.headers` are raw.

`BatchConfig.export_timeout=0` maps to the OpenTelemetry Python processor default (30000 ms) because the batch processors require a positive timeout. `SdkConfig.export_timeout=0` maps to a very large positive exporter timeout because `None` falls back to environment/default; this approximates Java's "no deadline" rather than being literally infinite.

`explicit_bucket_histogram` applies second-based boundaries (`0.001` through `3600`) to the five A2A-T duration histograms; `base2_exponential_bucket_histogram` applies exponential histograms to all histograms. The meter provider uses `TraceBasedExemplarFilter`; pass `span=` to `metric()` to associate a measurement with a trace for exemplar sampling (backend support is still required to see exemplars).

`service.instance.id` follows the Java rules: the default resource/`OTEL_RESOURCE_ATTRIBUTES` value is used, the last matching entry wins, values are trimmed and URL-decoded with `+` preserved, and blank, invalid, or longer-than-200 values fall back to a UUID. Trace, metric, and log providers share one resource; `service.name` is always the configured `service_name`.

`SdkConfig.diagnostic_summary(environ=None)` returns an immutable string-valued mapping with `endpointOrigin` (scheme and authority only), `protocol`, `serviceName`, `metricInterval`, `exportTimeout`, `histogramAggregation`, `histogramAggregationSource`, `captureA2aPayloads`, `redactSensitiveData`, and the `*Source` keys (`builder`, `environment`, or `default`). Headers, paths, and TLS material are omitted.

## `Observability`

The object returned by `sdk.observe()` records traces, metrics, and logs. Attribute names may use either a short YAML name or its declared OpenTelemetry name. Do not provide both forms for the same attribute. `enabled` / `is_enabled()` expose the shared recording switch. Invalid signals are dropped and produce a diagnostic warning with only a fixed reason (`UNKNOWN_SIGNAL`, `INVALID_KIND`, `INVALID_ATTRIBUTE`, `INVALID_TYPE`, `INVALID_VALUE`, `MISSING_REQUIRED_ATTRIBUTE`, `INVALID_EXTENSION`, `INVALID_ARGUMENT`, or `INTERNAL_ERROR`); no caller-provided names or values are logged, and recording failures never propagate to the caller.

### `trace(name, kind, attributes=None, parent=None)`

Starts and returns an `ObservationSpan`. Workflow and agent spans use `SignalKind.INTERNAL`; A2A spans use `CLIENT` or `SERVER` (client-only/server-only names are enforced). The optional `parent` or the current context sets the parent. All A2A stream/subscription `-event` and `-end` spans are ordinary parent/child spans using that context; they are not root+Link spans and naturally become roots when no valid context exists.

Extension selection follows the Java rules: `SendMessage` and `SendStreamingMessage` merge the selected extension's span attributes; `SendStreamingMessage-event`/`-end` and `SendPushNotification` accept only `extension.name` (event spans use the stream-event attribute set); `SubscribeToTask-event`/`-end` and other A2A names reject extensions. Without an extension, `SendStreamingMessage-event` and `SubscribeToTask-event` use the stream-event set, while other A2A spans use the generic span set.

```python
from openan_observability_sdk import ObservabilitySdk, SignalKind

with ObservabilitySdk.start() as sdk:
    observe = sdk.observe()
    attrs = {"workflow.id": "wf-001", "workflow.type": "diagnosis", "workflow.status": "running"}
    with observe.trace("workflow", SignalKind.INTERNAL, attrs) as span:
        span.ok()
```

### `metric(id, value, attributes=None, *, span=None)`

Records a metric sample. Values must be finite and non-negative; `NaN`, infinities, negative values (including underflowed negative floats), and booleans are rejected. Integer metrics require a Python `int`; histogram values may be integers or floats. The identifier may be the short YAML name, an A2A-T-prefixed short name for non-A2A metrics, or the OpenTelemetry metric name. A2A metrics only accept the unprefixed name and require `operation.name`; `gen_ai.system` is validated as lowercase `a2a` and written by the SDK. Non-A2A metrics require every configured required dimension to be present and, for strings, non-blank. Duration metrics are in seconds. Pass `span` to associate its OpenTelemetry context with the measurement for trace-based exemplar sampling.

### `log(name, severity, body, attributes=None, *, span=None, context=None)`

Emits a structured log. A log can be associated with an `ObservationSpan` or an OpenTelemetry `Context`; when neither is supplied, the current context is used. Severity values are `TRACE`, `DEBUG`, `INFO`, `WARN`, `ERROR`, and `FATAL`. Message logs require a configured `extension.name`; named logs include `workflow`, `step`, `substep`, and `agent.lcm`. With `capture_a2a_payloads=False`, message bodies become the literal `[REDACTED]`; other log bodies are only cleaned/truncated.

### `log_record(severity, body, attributes=None, *, event_name=None, timestamp=None, exception=None, context=None)`

Emits a general OpenTelemetry log without a configured signal schema. `timestamp` accepts a timezone-aware `datetime` (naive values are treated as UTC) or a non-negative integer number of nanoseconds since the Unix epoch; when omitted, the current time is assigned. Attributes may contain strings, booleans, signed 64-bit integers, finite floats, or string arrays; `None` keys/values, blank keys, non-finite numbers, and unsupported types are rejected. With `redact_sensitive_data=True`, keys matching the sensitive-key pattern are masked as a whole, and strings/exception messages are cleaned. An exception adds only `exception.type` (`module.qualname`) and `exception.message`; no stack trace is exported. `capture_a2a_payloads` does not affect general logs or exception messages.

### `enrich_a2a_span(span, name, attributes)` and `borrow_a2a_span(span, name, attributes)`

`enrich_a2a_span` adds attributes to an existing recording OpenTelemetry span and returns `True` only for an enabled SDK, a recording span, and a configured A2A name. It does not create/end the span, does not require mandatory attributes, uses the same extension rules as `trace()`, and removes payloads according to policy. `borrow_a2a_span` returns an `ObservationSpan` (`owned=False`) whose `context` contains the span on top of the current context; closing/ending it never ends the underlying span. Both return `False`/`None` on invalid input.

A2A trace names use JSON-RPC method names such as `SendMessage`, `SendStreamingMessage`, `SubscribeToTask`, `GetTask`, `CancelTask`, `ListTasks`, and push-notification configuration methods. `GetExtendedAgentCard` and `SendPushNotification` are client-only. Stream/subscription `-event` spans accept task status and artifact attributes. Message logs use the name `message`. `SignalNames` exposes the same trace, metric, log, and attribute input-name constants as the Java class.

## `ObservationSpan`

`ObservationSpan` is a context manager. Exiting it ends the span, and repeated `close()` or `end()` calls are safe.

| Method or property | Description |
|---|---|
| `valid` | Whether the signal passed validation and created a span |
| `context` / `span_context` | OpenTelemetry context and span context |
| `attributes(mapping)` | Adds attributes allowed by the trace definition; invalid updates are atomic and discarded with a fixed diagnostic reason |
| `ok()` | Sets span status to OK |
| `error()` / `error(exception)` | `error()` only sets status to ERROR. `error(exception)` adds an `exception` event with only `exception.type` (`module.qualname`) and a cleaned `exception.message` (no stack trace) and sets ERROR; `error(None)` raises |
| `make_current()` | Context manager that makes the span current |
| `close()` / `end()` | Ends an owned span; no-op/borrowed handles are safe and borrowed handles never end the underlying span |

## `TraceContextPropagation` and `TaskTraceContext`

`inject(carrier, context=None, *, setter=None)` writes W3C `traceparent`/`tracestate` from the supplied or current context. `extract(carrier, getter=None)` extracts from the root context, avoiding inheritance of an unrelated worker context. `extract_to_current(carrier, getter=None)` extracts on top of the current context and attaches it for a `with` block. `capture()` returns the current context; `run_with_extracted(carrier, callback, getter=None)` runs a callback in the root-extracted context; `wrap(context, task)` returns a callable that runs in the supplied context and restores the previous one afterwards. Carriers may be mappings; custom getters may be callables `(carrier, key)` or objects with `get(carrier, key)` (and optional `keys(carrier)`); custom setters may be callables `(carrier, key, value)` or objects with `set(carrier, key, value)`. Baggage is not propagated.

`TaskTraceContext.capture(context=None)` captures only W3C trace headers from the current or supplied context and returns `None` when no valid span is present. `TaskTraceContext.from_headers(headers)` keeps only `traceparent`/`tracestate`, ignores other fields, validates the extracted span context, and returns `None` for missing/invalid input. `headers` is a frozen `MappingProxyType`; `restore()` returns a remote OpenTelemetry `Context` extracted from the root context.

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

`A2AStreamCancellation` is an OpenTelemetry `SpanProcessor` registered before the batch span processor. `with A2AStreamCancellation.make_current(extension=None):` marks a synchronous stream-cancel call; a server `SendStreamingMessage-end` span then receives `gen_ai.agent.a2a.operation.name=SendStreamingMessage`, `a2a.stream.cancelled=True`, and (when the extension is a configured extension name) `gen_ai.agent.a2at.extension.name`.

## Signal name quick reference

The complete names, attributes, types, and metric dimensions are defined in the packaged YAML files (version `1.0.0`).

| Category | Traces | Metrics | Logs |
|---|---|---|---|
| A2A / A2A-T | `SendMessage`, `SendStreamingMessage`, `SubscribeToTask`, stream/subscription event and end spans, `GetTask`, `CancelTask`, `ListTasks`, push-notification methods | A2A operation/stream duration; seven A2A-T metrics (task, negotiation, notification, authorization) | `message` |
| Workflow | Workflow and step spans | Workflow and step duration/count | `workflow` and `step` events |
| Agent | Agent substep spans | Substep duration/count and token usage | `agent.lcm` and `substep` events |

See the [Development Guide](development-guide.md) for signal validation and YAML maintenance.
