# Real integration smoke tests

[简体中文](../zh/集成冒烟测试.md) · [Documentation index](README.md) · [Development guide](development-guide.md) · [Operations](operations.md)

`scripts/integration_smoke.py` contains opt-in end-to-end checks that exercise the SDK against real infrastructure: a Dockerized OpenTelemetry Collector and the official `a2a-sdk` HTTP server and client with `create_a2a_plugin`. The default unittest suite stays offline; `tests/test_integration_smoke.py` only covers Collector configuration generation, OTLP JSON parsing, payload validation, and OpenSSL certificate generation.

## Prerequisites

- Python 3.10 or later with the repository virtual environment and the package dependencies installed (including `PyYAML`).
- A Docker daemon and the cached image `otel/opentelemetry-collector:0.139.0`, or another image passed with `--image`. The `file` exporter and the OTLP receivers are required.
- OpenSSL. The script looks on `PATH`, in the Git for Windows directory (`C:\Program Files\Git\usr\bin\openssl.exe`), and in common Unix locations; use `--openssl <path>` to override.
- For the A2A checks, `a2a-sdk[telemetry]` must be installed (for example `pip install -e a2a`). The script adds the repository's `src` and `a2a/src` directories to `sys.path`, so a local editable install of the adapter is not required.
- Only localhost and Docker are needed. No backend, external network service, or cloud credentials are involved.

## Commands

Run from the repository root:

```powershell
# All checks: six Collector modes plus the A2A in-memory and A2A-through-Collector checks.
.\.venv\Scripts\python.exe scripts\integration_smoke.py all

# Collector smoke only, optionally a subset of modes.
.\.venv\Scripts\python.exe scripts\integration_smoke.py collector
.\.venv\Scripts\python.exe scripts\integration_smoke.py collector --modes plain-http,plain-grpc,tls-http,tls-grpc,mtls-http,mtls-grpc

# Real A2A HTTP transport with in-memory exporters, or also exporting to the Collector.
.\.venv\Scripts\python.exe scripts\integration_smoke.py a2a
.\.venv\Scripts\python.exe scripts\integration_smoke.py a2a --collector

# Keep generated certificates, Collector configuration, and exported JSON for inspection.
.\.venv\Scripts\python.exe scripts\integration_smoke.py all --keep-artifacts
```

Options:

| Option | Default | Meaning |
|---|---|---|
| `--modes` | all six modes | Comma-separated Collector modes: `plain-http`, `plain-grpc`, `tls-http`, `tls-grpc`, `mtls-http`, `mtls-grpc` |
| `--image` | `otel/opentelemetry-collector:0.139.0` | Collector container image |
| `--openssl` | auto-detected | OpenSSL executable used to generate temporary certificates |
| `--wait` | `30` | Seconds to wait for Collector readiness and for exported data to appear |
| `--flush-timeout` | `20` | SDK flush timeout in seconds |
| `--keep-artifacts` | off | Keep the temporary artifacts directory and print its path |
| `--artifacts-dir` | temporary directory | Write Collector configuration, certificates, and output under this directory and keep them |

## What is verified

### Collector matrix

Each Collector mode starts a fresh `otel/opentelemetry-collector` container on random localhost ports with a generated configuration that enables both the OTLP gRPC and HTTP receivers and `file` exporters for traces, metrics, and logs. The script generates a temporary CA, a server certificate with SANs `localhost` and `127.0.0.1` and server authentication EKU, and a client certificate with client authentication EKU. Private keys never leave the temporary directory.

For every mode the real `ObservabilitySdk` exports a workflow span, a structured log, a counter, and a histogram through the configured protocol and TLS settings:

- `plain-*`: `http://127.0.0.1:<port>` without TLS.
- `tls-*`: `https://127.0.0.1:<port>` with `trusted_certificate` set to the generated CA.
- `mtls-*`: `https://127.0.0.1:<port>` with `trusted_certificate`, `client_certificate`, and `client_private_key` set to the generated files.

After flushing, the script parses the Collector's file-exporter JSON and checks the exported resource `service.name`, instrumentation scope `a2at.observability`, the workflow span name, kind and attributes, the log body/event name and its trace/span linkage, the counter and histogram names and dimensions, and a trace-linked exemplar. The periodic metric reader may export cumulative series in several batches, so metric checks aggregate matching points across batches instead of requiring a single record.

### Real A2A transport

The A2A check starts a real official `a2a-sdk` HTTP server on a random localhost port: Starlette with the SDK's agent-card and JSON-RPC routes (`create_agent_card_routes` and `create_jsonrpc_routes`), `DefaultRequestHandlerV2`, `InMemoryTaskStore`, an echo `AgentExecutor`, and `create_a2a_plugin` registered as the global plugin manager. A real official client created with `ClientFactory(ClientConfig(streaming=True, ...)).create_from_url(...)` sends a streaming `SendStreamingMessage` request. The script validates:

- a client span and a server span named `SendStreamingMessage` in the official A2A instrumentation scope, sharing one trace and linked by parent span ID;
- W3C `traceparent` injection on the real HTTP request and extraction by the server (sampled flag set);
- the streaming `-event` and `-end` child spans with their message attributes;
- client and streaming duration metrics with the expected operation and system attributes;
- the streamed reply text.

With `--collector`, the same run also exports the A2A telemetry to a Docker Collector over OTLP HTTP and validates the spans and metrics there.

## Cleanup and failure behavior

By default the script removes the Collector container, temporary certificates, configuration, and output directory even when a check fails. On failure it prints the tail of the Collector logs to help diagnose the problem. `--keep-artifacts` or `--artifacts-dir` keeps the generated files for inspection; never commit certificates, private keys, or exported telemetry. Each mode uses distinct container names, ports, and output files so a previous run does not satisfy a later check.

These checks are not part of the default offline unittest suite and are not required for a normal pull request. See the [operations guide](operations.md) for the production verification boundary.
