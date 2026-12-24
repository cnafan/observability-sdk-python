# Mapping SDK inputs to OpenTelemetry

[简体中文](../zh/OTel映射说明.md) · [Signal catalog](signal-catalog.md) · [API reference](api-reference.md) · [Configuration](configuration.md)

The SDK validates inputs against its bundled YAML before creating OpenTelemetry data. This page shows how Python API calls become exported traces, metrics, and logs. The examples use a synthetic Task-T scenario; the values are illustrative, not real business latency. For per-signal allowlists and required fields, see the [signal catalog](signal-catalog.md).

## Traces

| Python input | OpenTelemetry output | Notes |
|---|---|---|
| `trace("SendMessage", SignalKind.CLIENT, attrs)` | `CLIENT` span named `SendMessage` | The application controls start, status, and end; OpenTelemetry generates trace and span IDs |
| `trace("workflow", SignalKind.INTERNAL, attrs)` | `INTERNAL` span named `workflow` | Workflow root span |
| `trace("step.<name>", SignalKind.INTERNAL, attrs)` | `INTERNAL` span named `step.<name>` | Name is the prefix plus the step name |
| `trace("substep.<name>", SignalKind.INTERNAL, attrs)` | `INTERNAL` span named `substep.<name>` | Name is the prefix plus the substep name |
| `extension.name="task-t"` | `gen_ai.agent.a2at.extension.name="task-t"` | Short input names map through YAML to the declared `otel_name` |
| `task.type="diagnosis"` | `gen_ai.agent.a2at.task.type="diagnosis"` | Task-T requires a nonblank `task.type` |
| `operation.name="SendMessage"` | `gen_ai.agent.a2a.operation.name="SendMessage"` | A2A protocol attribute prefix |
| `workflow.id="wf-001"` | `gen_ai.agent.a2at.workflow.id="wf-001"` | Workflow attribute prefix |
| `gen_ai.agent.name="diagnosis-agent"` | `gen_ai.agent.name="diagnosis-agent"` | Standard GenAI attributes keep their declared name |
| `error.type="timeout"` | `error.type="timeout"` | Standard OTel attribute |

Span names are exported verbatim. A2A protocol spans use `CLIENT` or `SERVER`; workflow and agent spans use `INTERNAL`. The SDK accepts either the short YAML attribute name or the declared full OpenTelemetry name, but not both for the same attribute.

`span.ok()` sets status `OK`; `span.error()` sets status `ERROR`; `span.error(exception)` also adds an `exception` event with `exception.type` (`module.qualname`) and a cleaned `exception.message`, without a stack trace. Ending a span does not infer a business outcome. Stream and subscription `-event` / `-end` spans are ordinary parent/child spans based on the supplied `parent` or current context, not root spans with links. `A2AStreamCancellation` can add `a2a.stream.cancelled=true`, `gen_ai.agent.a2a.operation.name=SendStreamingMessage`, and an optional `gen_ai.agent.a2at.extension.name` to a server `SendStreamingMessage-end` span.

## Metrics

| Python input | OpenTelemetry output | Notes |
|---|---|---|
| `metric("task.duration", 42.0, attrs, span=span)` | Histogram `gen_ai.agent.a2at.task.duration`, unit `s`, sample `42.0` | Pass one duration per observation; OpenTelemetry aggregates count, sum, and buckets |
| `metric("task.count", 1, attrs, span=span)` | Counter `gen_ai.agent.a2at.task.count`, increment `1` | Counters are monotonic; metrics export periodically |
| `metric("negotiation.rounds", 3, attrs)` | Histogram `gen_ai.agent.a2at.negotiation.rounds`, unit `{round}` | Integer histogram sample |
| `metric("gen_ai.client.inference.usage.input_tokens", 120, attrs)` | Counter `gen_ai.client.inference.usage.input_tokens`, unit `{token}` | Token usage counter |
| `metric("workflow.duration", 42.0, attrs)` | Histogram `gen_ai.agent.a2at.workflow.duration`, unit `s` | Same metric rules |

Instrument names and units come from YAML `otel_name` and `unit`. Duration metrics use seconds (`s`). Counters for counts use an empty unit; token counters use `{token}`; negotiation round histograms use `{round}`. Metric attributes use the same declared OpenTelemetry names as traces and logs. A2A protocol metrics require `operation.name`; the SDK records `gen_ai.system=a2a` on them. A2A-T metrics require their configured dimensions; for example, `task.duration` and `task.count` require `task.type`.

Exported metric points are aggregation snapshots, not individual calls. Periodic export or shutdown can emit the same cumulative value again, so do not add successive cumulative snapshots as independent measurements. Different histogram aggregation types or incompatible buckets cannot simply be merged; check Collector translation and backend support.

## Logs

| Python input | OpenTelemetry output | Notes |
|---|---|---|
| `log("message", LogSeverity.INFO, body, attrs, span=span)` | LogRecord with event name `message` | Structured A2A-T message log; `extension.name` selects the attribute allowlist |
| `log("agent.lcm", LogSeverity.INFO, body, attrs)` | LogRecord with event name `agent.lcm` | Agent lifecycle log |
| `log_record(LogSeverity.INFO, body, attrs, event_name="audit")` | General LogRecord with event name `audit` | General OpenTelemetry log; general-log value rules apply instead of the structured allowlist |
| `log_record(LogSeverity.INFO, body, attrs)` | General LogRecord without an event name | `event_name` is optional |

Structured log event names are exported verbatim (`message`, `workflow`, `step`, `substep`, `agent.lcm`). `log()` sets the record timestamp to the current time; `log_record()` accepts an optional timezone-aware `datetime` (naive values are treated as UTC) or a non-negative integer number of nanoseconds since the Unix epoch, and assigns the current time when omitted. Severity `TRACE`, `DEBUG`, `INFO`, `WARN`, `ERROR`, and `FATAL` maps to the corresponding OpenTelemetry severity number and text. Passing `span=` or `context=` associates the record with that span or context; otherwise the current context is used. With `capture_a2a_payloads=False`, structured `message` bodies become `[REDACTED]`; general logs and other log bodies are not replaced by that policy. `redact_sensitive_data=True` cleans credentials and URLs in strings and masks sensitive general-log keys as a whole. An exception passed to `log_record()` adds only `exception.type` and `exception.message`, with no stack trace.

## Resource and instrumentation scope

All three providers share one `Resource`. The SDK sets `service.name` to the configured `service_name` and `service.instance.id` using the Java-compatible resolution rules (last matching `OTEL_RESOURCE_ATTRIBUTES` entry wins, trimmed and URL-decoded with `+` preserved; blank, invalid, or longer-than-200 values fall back to a UUID). See [configuration](configuration.md) for the full rules.

The tracer, meter, and logger are created with instrumentation scope name **`a2at.observability`**. This scope is separate from the resource: it identifies the SDK instrumentation library, while `service.name` and `service.instance.id` identify the service instance. No scope version is set by this SDK.

## Exemplars

The meter provider uses `TraceBasedExemplarFilter`. When `metric(..., span=span)` is called, the measurement is recorded with that span's OpenTelemetry context; without `span=`, the current context is used. If the active trace context is sampled and the metric aggregation supports exemplars, OpenTelemetry may attach a trace-based exemplar. Exemplar creation and query visibility depend on sampling, the metric exporter, the Collector, and backend support; not every sample has an exemplar. See the [signal catalog](signal-catalog.md) for metric types and units.

## Following one Task-T sample

A local Collector debug exporter can show one `SendMessage` span, one `message` log sharing its trace and span IDs when `span=span` is passed, `gen_ai.agent.a2at.task.duration` with count 1 and sum 42 seconds, and a `gen_ai.agent.a2at.task.count` increment of 1. The exact output depends on the Collector pipeline and backend. If a signal is missing, use [operations](operations.md) to check instrumentation, rejection diagnostics, batching, and export.

For context across threads and processes, use the propagation helpers described in the [API reference](api-reference.md) and the [durable task guide](durable-task-context.md).
