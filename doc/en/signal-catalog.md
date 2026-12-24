# Signal catalog

[简体中文](../zh/信号目录.md) · [Configuration](configuration.md) · [API reference](api-reference.md) · [OTel mapping](otel-mapping.md)

The bundled YAML definitions are the source of truth for accepted signal names, attributes, types, required fields, metric dimensions, and units. The Python package ships `a2at.yaml`, `workflow.yaml`, and `agent.yaml` under `src/openan_observability_sdk/config/`; the SDK loads them at startup. All three definitions are version **1.0.0**; `sdk.signal_definition_versions()` returns `{"a2at": "1.0.0", "agent": "1.0.0", "workflow": "1.0.0"}`.

The catalog describes what the SDK **accepts**; it does not collect anything automatically. The application must call `trace()`, `metric()`, and `log()` at the real business events. A span does not create matching counts or durations. For recording rules see the [API reference](api-reference.md) and [development guide](development-guide.md).

## How to read this catalog

- Input attribute names may be the short YAML name (for example `task.type`) or the declared OpenTelemetry name (for example `gen_ai.agent.a2at.task.type`). Do not supply both forms for the same attribute. Export uses the declared OpenTelemetry name. `SignalNames` exposes the same input-name constants as the Java class.
- Trace span names and log event names are exported verbatim; they are not mapped through `otel_name`. Workflow and agent spans use `SignalKind.INTERNAL`; A2A protocol spans use `CLIENT` or `SERVER`.
- Attribute types are `string`, `integer`, `boolean`, and `string_array` (non-empty list of nonblank strings). Required attributes must be present with the declared type. `task.type` and `operation.name` reject blank strings; non-A2A metrics reject blank required string dimensions.
- `extension.name` is an enum: `task-t`, `negotiation-t`, `notification-t`, or `authorization-t` (case-insensitive input, exported lowercase). It selects extension attributes as described below.
- All duration metrics use **seconds** (`s`). Other units are `{round}`, `{token}`, or empty.
- Business values such as `workflow.status`, `task.status`, `notification.result`, `authorization.result`, `substep.status`, and `workflow.step.status` are conventions unless they are an enum in YAML; the SDK validates type, allowlist, and the specific rules noted here.

## Signal counts

| Category | Metrics | Traces | Logs | Total |
|---|---:|---:|---:|---:|
| Workflow | 4 | 2 | 2 | 8 |
| A2A / A2A-T | 9 | 16 | 1 | 26 |
| Agent | 4 | 1 | 2 | 7 |
| **Total** | **17** | **19** | **5** | **41** |

A2A protocol spans are the 16 operation names aligned with the A2A JSON-RPC methods. The four A2A-T extensions are attribute groups on message spans and logs, not extra spans. Stream event/end spans depend on the actual integration and lifecycle.

## Workflow

### Metrics

| Metric | OpenTelemetry name | Type / unit | Required attributes | Optional attributes |
|---|---|---|---|---|
| `workflow.duration` | `gen_ai.agent.a2at.workflow.duration` | Histogram / `s` | `workflow.type`, `workflow.status` | `workflow.automated` |
| `workflow.count` | `gen_ai.agent.a2at.workflow.count` | Counter / — | `workflow.type`, `workflow.status` | `workflow.automated` |
| `step.duration` | `gen_ai.agent.a2at.step.duration` | Histogram / `s` | `workflow.step.status`, `gen_ai.agent.name` | — |
| `step.count` | `gen_ai.agent.a2at.step.count` | Counter / — | `workflow.step.status`, `gen_ai.agent.name` | — |

### Traces

| Span name | Kind | Required attributes | Optional attributes |
|---|---|---|---|
| `workflow` | `INTERNAL` | `workflow.id`, `workflow.type`, `workflow.status` | `workflow.name`, `workflow.session_id`, `workflow.automated` |
| `step.<name>` | `INTERNAL` | `workflow.step.name`, `workflow.step.id`, `workflow.step.status` | `workflow.step.owner_agent`, `workflow.step.automated` |

### Logs

| Event name | Required attributes | Optional attributes |
|---|---|---|
| `workflow` | `workflow.id`, `workflow.type`, `workflow.status` | `workflow.name`, `workflow.session_id`, `workflow.automated`, `business.domain`, `business.customer` |
| `step` | `workflow.step.name`, `workflow.step.id`, `workflow.step.status` | `workflow.step.owner_agent`, `workflow.step.automated` |

`workflow.automated` is also a workflow metric dimension. `workflow.step.automated` and `substep.automated` are boolean attributes for traces/logs only and are not part of the automation-rate metric dimensions.

## A2A / A2A-T

### Metrics

| Metric | OpenTelemetry name | Type / unit | Required attributes | Optional attributes |
|---|---|---|---|---|
| `gen_ai.client.operation.duration` | `gen_ai.client.operation.duration` | Histogram / `s` | `operation.name` | `gen_ai.system`, `error.type` |
| `gen_ai.agent.a2a.streaming.duration` | `gen_ai.agent.a2a.streaming.duration` | Histogram / `s` | `operation.name` | `gen_ai.system`, `error.type` |
| `task.duration` | `gen_ai.agent.a2at.task.duration` | Histogram / `s` | `task.type` | `task.object`, `task.status` |
| `task.count` | `gen_ai.agent.a2at.task.count` | Counter / — | `task.type` | `task.object`, `task.status` |
| `negotiation.rounds` | `gen_ai.agent.a2at.negotiation.rounds` | Histogram / `{round}` | — | `negotiation.id`, `negotiation.result` |
| `negotiation.count` | `gen_ai.agent.a2at.negotiation.count` | Counter / — | — | `negotiation.result` |
| `notification.count` | `gen_ai.agent.a2at.notification.count` | Counter / — | — | `notification.topic`, `notification.result` |
| `authorization.count` | `gen_ai.agent.a2at.authorization.count` | Counter / — | `authorization.stage` | `authorization.policy.operation.type`, `authorization.result` |
| `authorization.duration` | `gen_ai.agent.a2at.authorization.duration` | Histogram / `s` | `authorization.stage` | `authorization.policy.operation.type`, `authorization.result` |

The two A2A protocol duration metrics are recorded with `gen_ai.system=a2a`; the SDK sets that attribute when recording them. A2A metrics only accept their unprefixed input names. A2A-T metrics also accept their `gen_ai.agent.a2at.`-prefixed names. `negotiation.rounds` is a histogram with integer samples.

### Traces

The 16 A2A protocol span names are:

| Span name | Allowed kind(s) | Notes |
|---|---|---|
| `SendMessage` | `CLIENT` / `SERVER` | Merges extension span attributes when `extension.name` is present |
| `SendStreamingMessage` | `CLIENT` / `SERVER` | Streaming parent; merges extension span attributes; `-event` / `-end` are ordinary children |
| `SendStreamingMessage-event` | `CLIENT` / `SERVER` | Stream-event attribute set; accepts only `extension.name` from an extension |
| `SendStreamingMessage-end` | `CLIENT` / `SERVER` | Common span attribute set; accepts only `extension.name` from an extension; cancelled server spans also get `a2a.stream.cancelled=true` |
| `GetTask`, `CancelTask`, `ListTasks` | `CLIENT` / `SERVER` | Common span attribute set; extensions rejected |
| `SubscribeToTask` | `CLIENT` / `SERVER` | Subscription parent; common span attribute set; extensions rejected |
| `SubscribeToTask-event` | `CLIENT` / `SERVER` | Stream-event attribute set; extensions rejected |
| `SubscribeToTask-end` | `CLIENT` / `SERVER` | Common span attribute set; extensions rejected |
| `CreateTaskPushNotificationConfig`, `GetTaskPushNotificationConfig`, `ListTaskPushNotificationConfigs`, `DeleteTaskPushNotificationConfig` | `CLIENT` / `SERVER` | Common span attribute set; extensions rejected |
| `GetExtendedAgentCard` | `CLIENT` only | Common span attribute set; extensions rejected |
| `SendPushNotification` | `CLIENT` only | Server records its outbound push as a CLIENT span; common span attribute set; accepts only `extension.name` from an extension |

**Common span attributes (22, all optional):** `operation.name`, `task_id`, `context_id`, `message_id`, `role`, `extensions`, `parts.number`, `config_id`, `request`, `response`, `error.type`, `gen_ai.provider.name`, `gen_ai.operation.name`, `gen_ai.agent.name`, `gen_ai.agent.id`, `gen_ai.agent.version`, `push_notification.event_kind`, `transport`, `protocol.version`, `gen_ai.response.model`, `usage.input_tokens`, `usage.output_tokens`.

**Stream-event span attributes (26, all optional):** the common set without `push_notification.event_kind` (21 items), plus `streaming-event`, `task.status.state`, `artifact.name`, `artifact.append`, and `artifact.last_chunk`.

Stream and subscription `-event` / `-end` spans use the supplied `parent` or the current context; they are ordinary parent/child spans, not root+link spans, and naturally become roots when no valid context exists.

Extension span attributes for `SendMessage` and `SendStreamingMessage`:

| `extension.name` | Required attributes | Optional attributes |
|---|---|---|
| `task-t` | `extension.name`, `task.type` | `task.object`, `task.status` |
| `negotiation-t` | `extension.name` | `negotiation.id`, `negotiation.round`, `negotiation.total_rounds`, `negotiation.result`, `negotiation.performative` |
| `notification-t` | `extension.name` | `notification.topic`, `push.notification.url`, `notification.result` |
| `authorization-t` | `extension.name` | `authorization.stage`, `authorization.policy.operation.type`, `authorization.result` |

The common span attributes remain allowed in addition to these extension-specific attributes.
`negotiation.max_rounds` belongs to the Negotiation-T log allowlist, not the span allowlist.

### Logs

| Event name | Required attributes | Optional attributes |
|---|---|---|
| `message` (`extension.name=task-t`) | `extension.name`, `task.type` | `task.object`, `task.status` |
| `message` (`extension.name=negotiation-t`) | `extension.name` | `negotiation.id`, `negotiation.round`, `negotiation.total_rounds`, `negotiation.max_rounds`, `negotiation.result`, `negotiation.performative` |
| `message` (`extension.name=notification-t`) | `extension.name` | `notification.topic`, `push.notification.url`, `notification.result` |
| `message` (`extension.name=authorization-t`) | `extension.name` | `authorization.stage`, `authorization.policy.operation.type`, `authorization.result` |

`message` is the structured A2A-T message log and requires `extension.name` to select the allowlist. Its body is a string. With `capture_a2a_payloads=False`, the body becomes the literal `[REDACTED]` and A2A `request`/`response` attributes are omitted after validation. `task.status`, `notification.result`, and `authorization.result` are terminal-result conventions written by the application when handling ends; they are optional attributes on spans and logs.

## Agent

### Metrics

| Metric | OpenTelemetry name | Type / unit | Required attributes | Optional attributes |
|---|---|---|---|---|
| `substep.duration` | `gen_ai.agent.a2at.substep.duration` | Histogram / `s` | `substep.status`, `gen_ai.agent.name` | — |
| `substep.count` | `gen_ai.agent.a2at.substep.count` | Counter / — | `substep.status`, `gen_ai.agent.name` | — |
| `gen_ai.client.inference.usage.input_tokens` | `gen_ai.client.inference.usage.input_tokens` | Counter / `{token}` | `gen_ai.operation.name`, `gen_ai.provider.name`, `gen_ai.token.modality` | `gen_ai.agent.name`, `gen_ai.request.model` |
| `gen_ai.client.inference.usage.output_tokens` | `gen_ai.client.inference.usage.output_tokens` | Counter / `{token}` | `gen_ai.operation.name`, `gen_ai.provider.name`, `gen_ai.token.modality` | `gen_ai.agent.name`, `gen_ai.request.model` |

### Traces

| Span name | Kind | Required attributes | Optional attributes |
|---|---|---|---|
| `substep.<name>` | `INTERNAL` | `gen_ai.agent.name`, `substep.name`, `substep.status` | `substep.automated` |

### Logs

| Event name | Required attributes | Optional attributes |
|---|---|---|
| `agent.lcm` | `gen_ai.agent.name`, `agent.state` | `agent.role`, `agent.skills` |
| `substep` | `gen_ai.agent.name`, `substep.name`, `substep.status` | `substep.automated`, `workflow.step.name`, `workflow.step.id` |

`agent.skills` is a `string_array`. `substep.status` and `workflow.step.status` conventionally use `success` / `failed` in metric dimensions; traces and logs carry the runtime state (`active` / `running`) while in progress, and the application updates the same attribute to the terminal state at the end so the outcome is visible on the trace. A span whose status is never updated keeps the runtime value.

## YAML as the source of truth

Each bundled YAML file declares `version`, `signal`, `description`, `attributes`, `metrics`, `traces`, `logs`, and `extensions`. Attribute entries declare the OpenTelemetry name, type, allowed signals (`S`, `M`, `L`), and optional enum values; metric entries declare type (`histogram` or `counter`), value type, unit, protocol, and allowed/required dimensions; trace and log entries declare allowlists and required attributes. The loader mirrors the Java schema checks: it rejects duplicate YAML keys, duplicate or conflicting definitions, unknown types, invalid metric protocol, malformed named signals, and incomplete special-trace configuration. The SDK loads the bundled resources from the installed package; there is no Python API to point it at a different YAML directory.

When changing a definition, keep it aligned with the Java SDK, increment the affected YAML `version`, update both language versions of the [signal catalog](signal-catalog.md), [API reference](api-reference.md), and [development guide](development-guide.md), and update examples. Removing or tightening a published signal, attribute, type, required field, or metric dimension is a breaking change.
