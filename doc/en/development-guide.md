# OpenAN Observability SDK for Python: Development Guide

[简体中文](../zh/开发指南.md) · [API Reference](api-reference.md)

This guide covers package development, signal definitions, and the expected contribution format.

## 1. Prerequisites and installation

- Python 3.10 or later
- Git
- A reachable OpenTelemetry Collector when exporting telemetry

Install the package in editable mode from the repository root:

```powershell
python -m pip install -e .
```

The package uses OpenTelemetry Python for signal APIs and OTLP exporters. It supports OTLP/gRPC and OTLP/HTTP with protobuf.

## 2. Package layout

| Path | Purpose |
|---|---|
| `src/openan_observability_sdk/config.py` | Public settings and environment resolution |
| `src/openan_observability_sdk/definitions.py` | Loads and indexes signal YAML files and derives A2A span attribute sets |
| `src/openan_observability_sdk/_attributes.py`, `_validation.py` | Internal validation, conversion, redaction, and fixed diagnostic reasons |
| `src/openan_observability_sdk/observability.py` | Validates and records traces, metrics, and logs; low-level A2A enrich/borrow |
| `src/openan_observability_sdk/span.py` | `ObservationSpan` handle, status, error event, and ownership rules |
| `src/openan_observability_sdk/sdk.py` | Creates and manages OpenTelemetry providers, OTLP exporters, and runtime diagnostics |
| `src/openan_observability_sdk/signal_names.py` | `SignalNames` constants matching the Java class |
| `src/openan_observability_sdk/propagation.py`, `task_trace_context.py` | W3C trace propagation helpers and durable task carrier |
| `src/openan_observability_sdk/a2a_stream_cancellation.py` | `A2AStreamCancellation` span processor |
| `src/openan_observability_sdk/config/` | Packaged A2A-T, workflow, and agent definitions |
| `tests/` | Self-contained unittest suite using in-memory/fake exporters |
| `examples/` | Runnable workflow/agent and HTTP propagation examples |
| `doc/` | English and Chinese API and development documentation |

The supported public API is exported from `openan_observability_sdk`. Names beginning with an underscore are implementation details. This package ports the Java core SDK module; the Java-only adapter modules (`observability-sdk-a2a-java`, `observability-sdk-log4j2`) are intentionally not ported.

## 3. Initialize and close the SDK

Create the SDK once for the application process. Close it during application shutdown. Use `flush()` before a short-lived process exits so queued telemetry has a chance to export.

```python
from openan_observability_sdk import ObservabilitySdk, SdkConfig

with ObservabilitySdk.start(SdkConfig(service_name="diagnosis-agent")) as sdk:
    observe = sdk.observe()
    # Record application signals.
    if not sdk.flush(timeout=10):
        raise RuntimeError("OTLP flush failed or timed out")
```

Call `set_enabled(False)` to stop creating new SDK signals at runtime. Spans created before the switch can still be ended and exported. `close()` is idempotent and does not clear the enabled switch.

`runtime_status()` reports `enabled`, `closed`, and `reconfiguring`; `signal_definition_versions()` returns the bundled YAML versions; `diagnostic_summary()` exposes the active non-secret export settings, their sources, and `sdkVersion`; `export_failure_counts()` reports cumulative per-signal export failures. Low-level providers are available through `get_tracer_provider()`, `get_meter_provider()`, `get_logger_provider()`, matching properties, and `providers`.

`SdkConfig` and `BatchConfig` durations are seconds; environment duration variables remain milliseconds. `SdkConfig.export_timeout=0` is allowed (no exporter deadline), as are batch `schedule_delay=0` and `export_timeout=0`. OpenTelemetry Python requires positive batch processor timeouts, so a zero batch export timeout maps to 30000 ms; a zero SDK export timeout maps to a very large positive exporter timeout because `None` would fall back to the environment/default. `metric_interval` must be at least 1 ms. Environment headers are percent-decoded (`+` becomes a space); explicit headers are raw and normalized to lowercase names.

## 4. Record signal categories

### 4.1 A2A / A2A-T

A2A request spans use `CLIENT` or `SERVER`. A2A-T message spans and message logs require `extension.name`, which selects the extension attributes:

A2A trace names follow JSON-RPC method names, including `SendMessage`, `SendStreamingMessage`, `SubscribeToTask`, and `GetTask`. `GetExtendedAgentCard` and `SendPushNotification` are client-only. `SendStreamingMessage-event`/`-end` and `SubscribeToTask-event`/`-end` are ordinary parent/child spans: they use the supplied parent or the current context, never root+Link, and become roots when no valid context exists. `SendMessage`/`SendStreamingMessage` merge the selected extension's span attributes; `SendStreamingMessage-event`/`-end` and `SendPushNotification` accept only `extension.name`; `SubscribeToTask-event`/`-end` and other A2A names reject extensions. Event spans use the stream-event attribute set. Message logs use the configured name `message`.

| `extension.name` | Example attributes |
|---|---|
| `task-t` | `task.type`, `task.object` |
| `negotiation-t` | `negotiation.id`, `negotiation.round`, `negotiation.result`, `negotiation.performative` |
| `notification-t` | `notification.topic`, `push.notification.url` |
| `authorization-t` | `authorization.stage`, `authorization.policy.operation.type` |

Task-T spans, message logs, `task.duration`, and `task.count` require a non-blank `task.type`. Task metrics also accept the optional `task.status` result dimension. All duration metrics are in seconds. Extensions export their terminal result fields on trace/log (`task.status`, `notification.result`, `authorization.result`). Workflow, step, and substep automation flags (`workflow.automated`, `workflow.step.automated`, `substep.automated`) are boolean attributes; `workflow.automated` is also a workflow metric dimension, while step/substep automation flags are trace/log only. The agent lifecycle log is `agent.lcm`.

Payload and redaction policy is controlled by `capture_a2a_payloads` (default `True`) and `redact_sensitive_data` (default `False`). With capture disabled, A2A `request`/`response` attributes are omitted from trace, enrich, `span.attributes()`, and structured logs after full validation; structured `message` log bodies become `[REDACTED]`. Other logs and exception messages are unaffected. With redaction enabled, credentials and URLs are cleaned (2048-character limit for normal values, 16384 for payloads with quotes preserved), and general-log keys matching the sensitive-key pattern are masked as a whole. Structured signal rejections log only a fixed reason; invalid `trace`/`metric`/`log`/`log_record`/`span.attributes()` calls never raise.

### 4.2 Workflow

Workflow spans and logs use the name `workflow`; step spans use the `step.` prefix. Step metric dimensions require `workflow.step.status` and `gen_ai.agent.name`.

### 4.3 Agent

Agent lifecycle logs use `agent.lcm`; substep spans use the `substep.` prefix and the substep log uses the name `substep`. Substep metrics require `substep.status` and `gen_ai.agent.name`. Input and output token metrics are separate counters; both require `gen_ai.operation.name`, `gen_ai.provider.name`, and `gen_ai.token.modality`. The agent name and model are optional dimensions. Non-A2A metrics require every configured required dimension to be present and non-blank when it is a string.

## 5. Trace context, errors, and runtime updates

Use `TraceContextPropagation.inject` before an outbound call and `extract` (root) or `extract_to_current` (current base) before creating a receiving span. `capture()`, `run_with_extracted()`, and `wrap()` cover asynchronous callbacks and restore the worker context; `TaskTraceContext` stores only frozen `traceparent`/`tracestate` headers for durable tasks. Baggage is never propagated by these helpers. Use `with span.make_current():` when nested work needs to inherit the current span.

Calling `span.error()` only sets the error status. `span.error(exception)` adds an `exception` event with only `exception.type` and a cleaned `exception.message` (no stack trace); `span.error(None)` is rejected. An exception leaving the `ObservationSpan` context manager also marks the span as failed. `A2AStreamCancellation.make_current(extension)` marks a stream-cancel call for official server end spans. `enrich_a2a_span` and `borrow_a2a_span` let external A2A spans participate without changing their lifecycle.

`update_exporters(config)` flushes and replaces exporters, accepting only endpoint, protocol, headers, export timeout, and TLS changes. Service name, metric interval, histogram aggregation, capture/redaction policy, and span/log batch settings cannot change on an existing provider; create a new SDK instance for those. `enabled` is not compared or applied. A closed/reconfiguring/failed update returns `False`; close-during-update shuts down the replacement without installing it; old exporter shutdown failure returns `False` without rollback. `diagnostic_summary()` reports the active configuration and provider-fixed sources.

`histogram_aggregation` selects explicit second-based buckets for A2A-T duration histograms (`explicit_bucket_histogram`, default) or exponential histograms for all histograms (`base2_exponential_bucket_histogram`). The meter provider uses `TraceBasedExemplarFilter`, so `metric(..., span=span)` supports trace-based exemplars. `service.instance.id` follows the Java last-match/trim/URL-decode/`+`-preserving rules with a UUID fallback; all providers share one resource and the configured service name overrides `service.name`.

## 6. Signal definitions and compatibility

The SDK packages three YAML definitions:

| File | Coverage |
|---|---|
| `src/openan_observability_sdk/config/a2at.yaml` | A2A and the four A2A-T extensions |
| `src/openan_observability_sdk/config/workflow.yaml` | Workflow and step |
| `src/openan_observability_sdk/config/agent.yaml` | Agent, substep, and token usage |

Each file defines its version, attributes and OpenTelemetry names, trace/log allowlists, required fields, metrics, and metric dimensions. When a signal definition changes:

1. Keep the definition aligned with the Java SDK.
2. Increment the affected YAML version.
3. Update relevant examples and both language versions of the API reference and development guide.
4. Treat removal or tightening of a published signal, attribute, type, required field, or metric dimension as a breaking change.

The current A2A-T, agent, and workflow definition versions are all `1.0.0`. The loader mirrors the Java schema checks (duplicate keys, missing/conflicting definitions, metric protocol/type validation, named trace/log and special-trace validation). The Python package does not include the Java-only adapter modules.

## 7. Tests and verification

The unittest suite uses in-memory OpenTelemetry exporters and fake exporters; it does not require a Collector, network access, or long waits. From the repository root:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m ruff check src tests
git diff --check
```

The suite covers YAML loading and Java parity, signal names, traces/extension rules, metrics and dimensions, logs/redaction, config resolution and diagnostics, runtime/update/close races, instance identity, trace propagation, and stream cancellation.

## 8. Commits and pull requests

- Use Conventional Commit messages, such as `feat(sdk): add exporter option` or `fix(validation): reject invalid metric dimension`.
- Sign every commit off with DCO using `git commit -s`.
- Open pull requests from a personal fork and target `project-openan/observability-sdk-python`.
- Describe the main changes, compatibility impact, and verification results in the pull request.
