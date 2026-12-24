#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Copyright (c) 2026 Huawei Technologies Co., Ltd.
# All Rights Reserved.
#
# SPDX-License-Identifier: Apache-2.0
#
#    Licensed under the Apache License, Version 2.0 (the "License"); you may
#    not use this file except in compliance with the License. You may obtain
#    a copy of the License at
#
#         http://www.apache.org/licenses/LICENSE-2.0
#
#    Unless required by applicable law or agreed to in writing, software
#    distributed under the License is distributed on an "AS IS" BASIS, WITHOUT
#    WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the
#    License for the specific language governing permissions and limitations
#    under the License.

"""Repeatable real-integration smoke tests for the OpenAN Python SDK.

The script exercises the SDK against real infrastructure instead of in-memory
exporters:

* ``collector``: starts a real Docker OpenTelemetry Collector with OTLP
  HTTP/protobuf and gRPC receivers for plaintext, server TLS, and mutual TLS,
  exports traces, metrics, and logs through the ``file`` exporter, and asserts
  the received payloads.
* ``a2a``: runs the official ``a2a-sdk`` HTTP server and client with
  ``create_a2a_plugin`` and asserts spans, streaming events, W3C
  ``traceparent`` propagation, and metrics. By default the telemetry stays in
  memory; ``--collector`` additionally exports it to a real Docker Collector.
* ``all``: runs every Collector mode and the A2A smoke test against a real
  Collector.

These checks are intentionally not part of the default offline test suite.
See ``doc/en/integration-smoke.md`` for prerequisites and usage.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

try:
    from integration_smoke_support import (
        DEFAULT_FLUSH_TIMEOUT,
        DEFAULT_IMAGE,
        DEFAULT_WAIT,
        MODES,
        REPO_ROOT,
        SCOPE_NAME,
        Certificates,
        CollectorInstance,
        SmokeError,
        find_openssl,
        free_port,
        generate_certificates,
        metrics_from_inmemory,
        metrics_from_otlp,
        read_otlp_json,
        spans_from_otlp,
        spans_from_readable,
        validate_a2a,
        validate_collector_outputs,
        wait_until,
    )
except ImportError:  # pragma: no cover - when imported as scripts.integration_smoke
    from scripts.integration_smoke_support import (
        DEFAULT_FLUSH_TIMEOUT,
        DEFAULT_IMAGE,
        DEFAULT_WAIT,
        MODES,
        REPO_ROOT,
        SCOPE_NAME,
        Certificates,
        CollectorInstance,
        SmokeError,
        find_openssl,
        free_port,
        generate_certificates,
        metrics_from_inmemory,
        metrics_from_otlp,
        read_otlp_json,
        spans_from_otlp,
        spans_from_readable,
        validate_a2a,
        validate_collector_outputs,
        wait_until,
    )


# ---------------------------------------------------------------------------
# Collector smoke test
# ---------------------------------------------------------------------------


def _ensure_repo_paths() -> None:
    for path in (REPO_ROOT / "src", REPO_ROOT / "a2a" / "src"):
        if path.is_dir() and str(path) not in sys.path:
            sys.path.insert(0, str(path))


def _emit_collector_signals(
    *,
    mode: str,
    service_name: str,
    endpoint: str,
    protocol: str,
    certs: Certificates | None,
    flush_timeout: float,
) -> None:
    _ensure_repo_paths()
    from openan_observability_sdk import LogSeverity, ObservabilitySdk, SdkConfig, SignalKind

    options: dict[str, Any] = {}
    if mode.startswith(("tls-", "mtls-")):
        assert certs is not None
        options["trusted_certificate"] = certs.ca_cert
        if mode.startswith("mtls-"):
            options["client_certificate"] = certs.client_cert
            options["client_private_key"] = certs.client_key
    config = SdkConfig(
        service_name=service_name,
        endpoint=endpoint,
        protocol=protocol,
        metric_interval=0.2,
        export_timeout=5.0,
        **options,
    )
    workflow_id = f"wf-{mode}"
    trace_attributes = {
        "workflow.id": workflow_id,
        "workflow.type": "smoke",
        "workflow.status": "completed",
        "workflow.automated": True,
    }
    log_attributes = {
        "workflow.id": workflow_id,
        "workflow.type": "smoke",
        "workflow.status": "completed",
        "workflow.automated": True,
    }
    metric_attributes = {
        "workflow.type": "smoke",
        "workflow.status": "completed",
        "workflow.automated": True,
    }
    with ObservabilitySdk.start(config) as sdk:
        observe = sdk.observe()
        with observe.trace("workflow", SignalKind.INTERNAL, trace_attributes) as span:
            with span.make_current():
                observe.log("workflow", LogSeverity.INFO, f"smoke log {mode}", log_attributes, span=span)
                observe.metric("workflow.count", 1, metric_attributes, span=span)
                observe.metric("task.duration", 0.25, {"task.type": "smoke"}, span=span)
                span.ok()
        if not sdk.flush(timeout=flush_timeout):
            raise SmokeError(f"SDK flush failed or timed out for {mode}")


def run_collector_mode(
    *,
    mode: str,
    image: str,
    root: Path,
    certs: Certificates | None,
    wait_timeout: float,
    flush_timeout: float,
) -> str:
    protocol, security = MODES[mode]
    case_dir = root / mode
    collector = CollectorInstance(
        mode=mode,
        security=security,
        image=image,
        case_dir=case_dir,
        certs=certs if security != "plain" else None,
        wait_timeout=wait_timeout,
    )
    service_name = f"openan-py-smoke-{mode}"
    scheme = "https" if security != "plain" else "http"
    port = collector.grpc_port if protocol == "grpc" else collector.http_port
    endpoint = f"{scheme}://127.0.0.1:{port}"
    collector.start()
    try:
        _emit_collector_signals(
            mode=mode,
            service_name=service_name,
            endpoint=endpoint,
            protocol=protocol,
            certs=certs,
            flush_timeout=flush_timeout,
        )
        return wait_until(
            lambda: validate_collector_outputs(collector.out_dir, mode, service_name),
            timeout=wait_timeout,
            description=f"Collector {mode} outputs",
        )
    except SmokeError:
        raise
    except BaseException as error:
        logs = collector.logs()
        detail = f"{error}\n--- Collector logs ({mode}) ---\n{logs[-4000:]}"
        raise SmokeError(f"Collector {mode} smoke failed: {detail}") from error
    finally:
        collector.stop()


def run_collector_smoke(args: argparse.Namespace, root: Path) -> list[str]:
    if shutil.which("docker") is None:
        raise SmokeError("docker CLI was not found on PATH. Install Docker Desktop/Engine and retry.")
    modes = [mode.strip() for mode in args.modes.split(",") if mode.strip()]
    if not modes:
        raise SmokeError("--modes must list at least one mode")
    unknown = [mode for mode in modes if mode not in MODES]
    if unknown:
        raise SmokeError(f"unknown mode(s): {', '.join(unknown)}; expected one of {', '.join(MODES)}")
    certs: Certificates | None = None
    if any(MODES[mode][1] != "plain" for mode in modes):
        openssl = find_openssl(args.openssl)
        certs = generate_certificates(openssl, root / "certs")
    summaries: list[str] = []
    for mode in modes:
        summary = run_collector_mode(
            mode=mode,
            image=args.image,
            root=root,
            certs=certs,
            wait_timeout=args.wait,
            flush_timeout=args.flush_timeout,
        )
        print(f"[PASS] collector {mode}: {summary}")
        summaries.append(summary)
    return summaries


# ---------------------------------------------------------------------------
# Real A2A transport smoke test
# ---------------------------------------------------------------------------


class _MemoryTelemetry:
    """In-memory trace, metric, and log pipeline for the A2A transport smoke."""

    def __init__(self) -> None:
        from threading import Event

        from opentelemetry.sdk.logs import LoggerProvider
        from opentelemetry.sdk.metrics import MeterProvider, TraceBasedExemplarFilter
        from opentelemetry.sdk.metrics.export import InMemoryMetricReader
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import SimpleSpanProcessor
        from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

        from openan_observability_sdk.definitions import load_catalog
        from openan_observability_sdk.observability import Observability

        self.span_exporter = InMemorySpanExporter()
        self.metric_reader = InMemoryMetricReader()
        self.tracer_provider = TracerProvider()
        self.tracer_provider.add_span_processor(SimpleSpanProcessor(self.span_exporter))
        self.meter_provider = MeterProvider(
            metric_readers=[self.metric_reader],
            exemplar_filter=TraceBasedExemplarFilter(),
        )
        self.logger_provider = LoggerProvider()
        enabled = Event()
        enabled.set()
        self.observe = Observability(
            tracer=self.tracer_provider.get_tracer(SCOPE_NAME),
            meter=self.meter_provider.get_meter(SCOPE_NAME),
            logger=self.logger_provider.get_logger(SCOPE_NAME),
            catalog=load_catalog(),
            enabled=enabled,
            tracer_provider=self.tracer_provider,
            meter_provider=self.meter_provider,
            logger_provider=self.logger_provider,
        )

    def shutdown(self) -> None:
        for provider in (self.tracer_provider, self.meter_provider, self.logger_provider):
            provider.shutdown()


async def _run_a2a_round_trip(observe: Any) -> tuple[list[str], list[dict[str, str]]]:
    """Start a real A2A HTTP server, call it with the official client, and return replies/headers."""

    import httpx
    import uvicorn
    from a2a.client import ClientConfig, ClientFactory
    from a2a.server.agent_execution import AgentExecutor, RequestContext
    from a2a.server.events import EventQueue
    from a2a.server.request_handlers import DefaultRequestHandlerV2
    from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
    from a2a.server.tasks import InMemoryTaskStore
    from a2a.types.a2a_pb2 import (
        ROLE_AGENT,
        ROLE_USER,
        AgentCapabilities,
        AgentCard,
        AgentInterface,
        AgentSkill,
        Message,
        SendMessageRequest,
    )
    from openan_observability_sdk_a2a import create_a2a_plugin
    from starlette.applications import Starlette

    from a2a import plugins

    class EchoExecutor(AgentExecutor):
        async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
            reply = Message()
            reply.message_id = "reply-1"
            reply.role = ROLE_AGENT
            reply.task_id = context.task_id or ""
            reply.context_id = context.context_id or ""
            reply.parts.add().text = f"echo: {context.get_user_input()}"
            await event_queue.enqueue_event(reply)

        async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
            raise NotImplementedError

    previous_manager = plugins.get_global()
    manager = create_a2a_plugin(observe)
    plugins.set_global(manager)
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    card = AgentCard(
        name="openan-smoke-agent",
        description="OpenAN integration smoke agent",
        version="1.0.0",
        capabilities=AgentCapabilities(streaming=True),
        default_input_modes=["text/plain"],
        default_output_modes=["text/plain"],
        skills=[AgentSkill(id="echo", name="echo", description="echoes the user message", tags=["echo"])],
        supported_interfaces=[AgentInterface(protocol_binding="JSONRPC", url=f"{base}/", protocol_version="1.0")],
    )
    handler = DefaultRequestHandlerV2(EchoExecutor(), InMemoryTaskStore(), card, plugins=manager)
    app = Starlette(routes=create_agent_card_routes(card) + create_jsonrpc_routes(handler, "/"))
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    server_task = asyncio.create_task(server.serve())
    http_client = httpx.AsyncClient(timeout=30.0)
    request_headers: list[dict[str, str]] = []

    async def capture_request(request: httpx.Request) -> None:
        if request.method == "POST":
            request_headers.append({key.lower(): value for key, value in request.headers.items()})

    http_client.event_hooks["request"].append(capture_request)
    client = None
    try:
        for _ in range(300):
            if server.started:
                break
            if server_task.done():
                raise SmokeError(f"A2A server exited early: {server_task.exception()!r}")
            await asyncio.sleep(0.05)
        else:
            raise SmokeError("A2A server did not start within 15s")
        client = await ClientFactory(ClientConfig(streaming=True, httpx_client=http_client)).create_from_url(f"{base}/")
        request = SendMessageRequest()
        request.message.CopyFrom(Message(role=ROLE_USER, message_id="msg-1", parts=[]))
        request.message.parts.add().text = "hello real transport"
        reply_texts: list[str] = []
        async for event in client.send_message(request):
            if event.WhichOneof("payload") == "message":
                reply_texts.append("".join(part.text for part in event.message.parts))
        return reply_texts, request_headers
    finally:
        if client is not None:
            await client.close()
        await http_client.aclose()
        server.should_exit = True
        try:
            await asyncio.wait_for(server_task, timeout=10)
        except asyncio.TimeoutError:
            server_task.cancel()
        plugins.set_global(previous_manager)


def run_a2a_smoke(args: argparse.Namespace, root: Path, *, use_collector: bool) -> str:
    _ensure_repo_paths()
    if not use_collector:
        telemetry = _MemoryTelemetry()
        try:
            reply_texts, headers = asyncio.run(_run_a2a_round_trip(telemetry.observe))
            spans = spans_from_readable(telemetry.span_exporter.get_finished_spans())
            metrics = metrics_from_inmemory(telemetry.metric_reader.get_metrics_data())
            try:
                return validate_a2a(spans, metrics, headers, reply_texts)
            except AssertionError as error:
                raise SmokeError(f"A2A in-memory smoke assertions failed: {error}") from error
        finally:
            telemetry.shutdown()
    if shutil.which("docker") is None:
        raise SmokeError("docker CLI was not found on PATH. Install Docker Desktop/Engine and retry.")
    from openan_observability_sdk import ObservabilitySdk, SdkConfig

    case_dir = root / "a2a-collector"
    collector = CollectorInstance(
        mode="a2a",
        security="plain",
        image=args.image,
        case_dir=case_dir,
        certs=None,
        wait_timeout=args.wait,
    )
    service_name = "openan-py-smoke-a2a"
    collector.start()
    try:
        config = SdkConfig(
            service_name=service_name,
            endpoint=f"http://127.0.0.1:{collector.http_port}",
            protocol="http/protobuf",
            metric_interval=0.2,
            export_timeout=5.0,
        )
        with ObservabilitySdk.start(config) as sdk:
            reply_texts, headers = asyncio.run(_run_a2a_round_trip(sdk.observe()))
            if not sdk.flush(timeout=args.flush_timeout):
                raise SmokeError("SDK flush failed or timed out for the A2A Collector smoke")

        def check() -> str:
            spans = spans_from_otlp(read_otlp_json(collector.out_dir / "traces.json"))
            metrics = metrics_from_otlp(read_otlp_json(collector.out_dir / "metrics.json"))
            return validate_a2a(spans, metrics, headers, reply_texts, expected_service_name=service_name)

        try:
            return wait_until(check, timeout=args.wait, description="Collector A2A outputs")
        except SmokeError:
            raise
        except AssertionError as error:
            raise SmokeError(f"A2A Collector smoke assertions failed: {error}") from error
    except SmokeError:
        raise
    except BaseException as error:
        logs = collector.logs()
        raise SmokeError(
            f"A2A Collector smoke failed: {error}\n--- Collector logs (a2a) ---\n{logs[-4000:]}"
        ) from error
    finally:
        collector.stop()


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _add_common_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--image", default=DEFAULT_IMAGE, help=f"Collector image (default: {DEFAULT_IMAGE})")
    parser.add_argument(
        "--openssl", default=None, help="Path to the OpenSSL executable used for temporary certificates"
    )
    parser.add_argument(
        "--wait", type=float, default=DEFAULT_WAIT, help="Seconds to wait for readiness and exported data"
    )
    parser.add_argument(
        "--flush-timeout", type=float, default=DEFAULT_FLUSH_TIMEOUT, help="SDK flush timeout in seconds"
    )
    parser.add_argument(
        "--artifacts-dir", default=None, help="Keep Collector configs, certificates, and outputs under this directory"
    )
    parser.add_argument(
        "--keep-artifacts", action="store_true", help="Keep the temporary artifacts directory for inspection"
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Real-integration smoke tests for the OpenAN Python SDK (Docker Collector and real A2A transport).",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    collector = subparsers.add_parser(
        "collector", help="Run OTLP Collector smoke tests (plaintext, TLS, mTLS; HTTP and gRPC)"
    )
    _add_common_arguments(collector)
    collector.add_argument(
        "--modes", default=",".join(MODES), help=f"Comma-separated modes (default: all of {', '.join(MODES)})"
    )
    a2a = subparsers.add_parser("a2a", help="Run the real A2A HTTP server/client transport smoke test")
    _add_common_arguments(a2a)
    a2a.add_argument(
        "--collector", action="store_true", help="Also export the A2A telemetry to a real Docker Collector"
    )
    all_tests = subparsers.add_parser(
        "all", help="Run every Collector mode and the A2A smoke test against a real Collector"
    )
    _add_common_arguments(all_tests)
    all_tests.add_argument(
        "--modes", default=",".join(MODES), help=f"Comma-separated Collector modes (default: all of {', '.join(MODES)})"
    )
    return parser


def _prepare_artifacts(args: argparse.Namespace) -> tuple[Path, bool]:
    if args.artifacts_dir:
        root = Path(args.artifacts_dir).resolve() / f"run-{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}"
        root.mkdir(parents=True, exist_ok=False)
        return root, False
    return Path(tempfile.mkdtemp(prefix="openan-integration-smoke-")), True


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root, temporary = _prepare_artifacts(args)
    print(f"Artifacts: {root}")
    try:
        if args.command == "collector":
            run_collector_smoke(args, root)
        elif args.command == "a2a":
            summary = run_a2a_smoke(args, root, use_collector=bool(args.collector))
            target = "collector" if args.collector else "in-memory"
            print(f"[PASS] a2a ({target}): {summary}")
        else:
            run_collector_smoke(args, root)
            summary = run_a2a_smoke(args, root, use_collector=True)
            print(f"[PASS] a2a (collector): {summary}")
        print("All requested integration smoke checks passed.")
        return 0
    except SmokeError as error:
        print(f"[FAIL] {error}", file=sys.stderr)
        return 1
    finally:
        if temporary:
            if args.keep_artifacts:
                print(f"Kept artifacts: {root}")
            else:
                shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
