# Copyright (c) 2026 Huawei Technologies Co., Ltd.
# All Rights Reserved.
#
# SPDX-License-Identifier: Apache-2.0
#
#    Licensed under the Apache License, Version 2.0 (the License); you may
#    not use this file except in compliance with the License. You may obtain
#    a copy of the License at
#
#         http://www.apache.org/licenses/LICENSE-2.0
#
#    Unless required by applicable law or agreed to in writing, software
#    distributed under the License is distributed on an AS IS BASIS, WITHOUT
#    WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the
#    License for the specific language governing permissions and limitations
#    under the License.

"""Shared fixtures and plugin-hook drivers for the A2A adapter tests."""

from __future__ import annotations

import logging
import unittest
import warnings
from collections.abc import Sequence
from threading import Event
from typing import Any

from a2a.client.base_client import BaseClient
from a2a.client.client import ClientCallContext, ClientConfig
from a2a.client.transports.base import ClientTransport
from a2a.plugins.manager import SequentialPluginManager
from a2a.plugins.types import ClientRequest, ClientResponse, ServerRequest, ServerResponse
from a2a.server.context import ServerCallContext
from a2a.types.a2a_pb2 import (
    ROLE_USER,
    TASK_STATE_WORKING,
    AgentCard,
    ListTaskPushNotificationConfigsResponse,
    ListTasksResponse,
    Message,
    SendMessageRequest,
    SendMessageResponse,
    StreamResponse,
    Task,
    TaskArtifactUpdateEvent,
    TaskPushNotificationConfig,
    TaskStatusUpdateEvent,
)
from openan_observability_sdk.definitions import load_catalog
from openan_observability_sdk.observability import Observability
from opentelemetry.sdk._logs import LoggerProvider
from opentelemetry.sdk.metrics import MeterProvider, TraceBasedExemplarFilter
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from openan_observability_sdk_a2a import A2AEnrichmentOptions, create_a2a_plugin

warnings.filterwarnings("ignore", category=DeprecationWarning)
logging.getLogger("openan_observability_sdk").addHandler(logging.NullHandler())
logging.getLogger("openan_observability_sdk_a2a.plugin").addHandler(logging.NullHandler())

SCOPE_NAME = "a2at.observability"
OFFICIAL_SCOPE_NAME = "a2a-python-sdk.otel"


class Telemetry:
    """In-memory trace and metric pipeline whose facade uses the SDK scope name."""

    def __init__(self, *, enabled: bool = True) -> None:
        self.span_exporter = InMemorySpanExporter()
        self.metric_reader = InMemoryMetricReader()
        self.tracer_provider = TracerProvider()
        self.tracer_provider.add_span_processor(SimpleSpanProcessor(self.span_exporter))
        self.meter_provider = MeterProvider(
            metric_readers=[self.metric_reader], exemplar_filter=TraceBasedExemplarFilter()
        )
        self.logger_provider = LoggerProvider()
        self.enabled = Event()
        if enabled:
            self.enabled.set()
        self.observe = Observability(
            tracer=self.tracer_provider.get_tracer(SCOPE_NAME),
            meter=self.meter_provider.get_meter(SCOPE_NAME),
            logger=self.logger_provider.get_logger(SCOPE_NAME),
            catalog=load_catalog(),
            enabled=self.enabled,
            tracer_provider=self.tracer_provider,
            meter_provider=self.meter_provider,
            logger_provider=self.logger_provider,
        )

    def spans(self) -> list[Any]:
        return list(self.span_exporter.get_finished_spans())

    def span(self, name: str) -> Any:
        matches = [span for span in self.spans() if span.name == name]
        if len(matches) != 1:
            raise AssertionError(f"expected one span named {name!r}, found {len(matches)}")
        return matches[0]

    def metric_scopes(self, name: str) -> set[str]:
        data = self.metric_reader.get_metrics_data()
        scopes: set[str] = set()
        if data is None:
            return scopes
        for resource_metrics in data.resource_metrics:
            for scope_metrics in resource_metrics.scope_metrics:
                for metric in scope_metrics.metrics:
                    if metric.name == name:
                        scopes.add(scope_metrics.scope.name)
        return scopes

    def metric_points(self, name: str) -> list[Any]:
        data = self.metric_reader.get_metrics_data()
        points: list[Any] = []
        if data is None:
            return points
        for resource_metrics in data.resource_metrics:
            for scope_metrics in resource_metrics.scope_metrics:
                for metric in scope_metrics.metrics:
                    if metric.name == name:
                        points.extend(metric.data.data_points)
        return points

    def metrics_snapshot(self) -> dict[str, tuple[str, list[Any]]]:
        """Collect all metrics once so exemplars are not reset between lookups."""

        data = self.metric_reader.get_metrics_data()
        result: dict[str, tuple[str, list[Any]]] = {}
        if data is None:
            return result
        for resource_metrics in data.resource_metrics:
            for scope_metrics in resource_metrics.scope_metrics:
                for metric in scope_metrics.metrics:
                    result[metric.name] = (scope_metrics.scope.name, list(metric.data.data_points))
        return result

    def close(self) -> None:
        for provider in (self.tracer_provider, self.meter_provider, self.logger_provider):
            provider.shutdown()

    def __enter__(self) -> Telemetry:
        return self

    def __exit__(self, exc_type: Any, exc: BaseException | None, traceback: Any) -> None:
        self.close()


def make_agent_card(*, streaming: bool = True) -> AgentCard:
    card = AgentCard()
    card.name = "test-agent"
    card.capabilities.streaming = streaming
    return card


def make_message(
    *,
    task_id: str = "task-1",
    context_id: str = "context-1",
    message_id: str = "message-1",
    role: int = ROLE_USER,
    parts: int = 2,
    extensions: Sequence[str] = (),
) -> Message:
    message = Message()
    message.task_id = task_id
    message.context_id = context_id
    message.message_id = message_id
    message.role = role
    for index in range(parts):
        message.parts.add().text = f"secret-body-{index}"
    message.extensions.extend(extensions)
    return message


def make_task(*, task_id: str = "task-1", context_id: str = "context-1", state: int = TASK_STATE_WORKING) -> Task:
    task = Task()
    task.id = task_id
    task.context_id = context_id
    task.status.state = state
    return task


def stream_status_event(task_id: str = "task-1", context_id: str = "context-1") -> StreamResponse:
    response = StreamResponse()
    response.status_update.task_id = task_id
    response.status_update.context_id = context_id
    response.status_update.status.state = TASK_STATE_WORKING
    return response


def stream_artifact_event(task_id: str = "task-1", context_id: str = "context-1") -> StreamResponse:
    response = StreamResponse()
    response.artifact_update.task_id = task_id
    response.artifact_update.context_id = context_id
    response.artifact_update.artifact.name = "report"
    response.artifact_update.artifact.parts.add().text = "secret-artifact-body"
    response.artifact_update.append = True
    response.artifact_update.last_chunk = False
    return response


def stream_message_event(message: Message | None = None) -> StreamResponse:
    response = StreamResponse()
    response.message.CopyFrom(message or make_message())
    return response


def raw_status_event(task_id: str = "task-1", context_id: str = "context-1") -> TaskStatusUpdateEvent:
    event = TaskStatusUpdateEvent()
    event.task_id = task_id
    event.context_id = context_id
    event.status.state = TASK_STATE_WORKING
    return event


def raw_artifact_event(task_id: str = "task-1", context_id: str = "context-1") -> TaskArtifactUpdateEvent:
    event = TaskArtifactUpdateEvent()
    event.task_id = task_id
    event.context_id = context_id
    event.artifact.name = "report"
    event.artifact.parts.add().text = "secret-artifact-body"
    event.append = True
    event.last_chunk = True
    return event


async def run_unary(
    manager: Any,
    method: str,
    payload: Any,
    result: Any = None,
    *,
    side: str = "client",
    context: Any = None,
    error: BaseException | None = None,
) -> tuple[Any, Any]:
    """Drive one unary call through the real A2A plugin manager hooks."""

    if side == "client":
        request: Any = ClientRequest(
            method=method,
            payload=payload,
            agent_card=make_agent_card(),
            context=context if context is not None else ClientCallContext(),
        )
        await manager.before_client_request(request)
        raised: BaseException | None = None
        outcome: Any = None
        try:

            async def call() -> Any:
                if error is not None:
                    raise error
                return result

            outcome = await manager.wrap_client_call(request, call)
        except BaseException as caught:  # noqa: BLE001 - the SDK reports every failure to the after hook
            raised = caught
        finally:
            await manager.after_client_request(
                ClientResponse(method=method, payload=outcome, context=request.context, error=raised)
            )
        if raised is not None:
            raise raised
        return outcome, request

    server_request = ServerRequest(
        method=method,
        payload=payload,
        context=context if context is not None else ServerCallContext(),
        agent_card=make_agent_card(),
    )
    await manager.before_handler_run(server_request)
    raised = None
    outcome = None
    try:

        async def server_call() -> Any:
            if error is not None:
                raise error
            return result

        outcome = await manager.wrap_server_call(server_request, server_call)
    except BaseException as caught:  # noqa: BLE001 - the SDK reports every failure to the after hook
        raised = caught
    finally:
        await manager.after_handler_run(
            ServerResponse(method=method, payload=outcome, context=server_request.context, error=raised)
        )
    if raised is not None:
        raise raised
    return outcome, server_request


async def run_stream(
    manager: Any,
    method: str,
    payload: Any,
    events: Sequence[Any],
    *,
    side: str = "client",
    context: Any = None,
    error: BaseException | None = None,
) -> tuple[list[Any], Any]:
    """Drive a stream call the way the SDK does: wrap each event, then one final after hook."""

    if side == "client":
        request: Any = ClientRequest(
            method=method,
            payload=payload,
            agent_card=make_agent_card(),
            context=context if context is not None else ClientCallContext(),
        )
        await manager.before_client_request(request)
        emitted: list[Any] = []
        raised: BaseException | None = None
        try:
            for event in events:

                async def next_event(value: Any = event) -> Any:
                    return value

                value = await manager.wrap_client_call(request, next_event)
                await manager.after_client_request(
                    ClientResponse(
                        method=method,
                        payload=value,
                        context=request.context,
                        is_stream_event=True,
                        is_final=False,
                    )
                )
                emitted.append(value)
            if error is not None:

                async def fail() -> Any:
                    raise error

                await manager.wrap_client_call(request, fail)
        except BaseException as caught:  # noqa: BLE001 - the SDK reports every failure to the after hook
            raised = caught
        finally:
            await manager.after_client_request(
                ClientResponse(method=method, payload=None, context=request.context, error=raised)
            )
        if raised is not None:
            raise raised
        return emitted, request

    server_request = ServerRequest(
        method=method,
        payload=payload,
        context=context if context is not None else ServerCallContext(),
        agent_card=make_agent_card(),
    )
    await manager.before_handler_run(server_request)
    emitted = []
    raised = None
    try:
        for event in events:

            async def server_event(value: Any = event) -> Any:
                return value

            value = await manager.wrap_server_call(server_request, server_event)
            await manager.after_handler_run(
                ServerResponse(
                    method=method,
                    payload=value,
                    context=server_request.context,
                    is_stream_event=True,
                    is_final=False,
                )
            )
            emitted.append(value)
        if error is not None:

            async def server_fail() -> Any:
                raise error

            await manager.wrap_server_call(server_request, server_fail)
    except BaseException as caught:  # noqa: BLE001 - the SDK reports every failure to the after hook
        raised = caught
    finally:
        await manager.after_handler_run(
            ServerResponse(method=method, payload=None, context=server_request.context, error=raised)
        )
    if raised is not None:
        raise raised
    return emitted, server_request

class FakeTransport(ClientTransport):
    """A real ClientTransport whose calls are controlled by the test."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, object]] = []
        self.contexts: list[ClientCallContext | None] = []
        self.stream_events: list[StreamResponse] = []
        self.error: BaseException | None = None
        self.error_after: int | None = None

    def _record(self, method: str, request: object, context: ClientCallContext | None) -> None:
        self.calls.append((method, request))
        self.contexts.append(context)

    def _unary_error(self) -> None:
        if self.error is not None:
            raise self.error

    async def _stream(self):
        for index, event in enumerate(self.stream_events):
            if self.error is not None and (self.error_after is None or index >= self.error_after):
                raise self.error
            yield event
        if self.error is not None and self.error_after is not None:
            raise self.error

    async def send_message(self, request, *, context=None) -> SendMessageResponse:
        self._record("send_message", request, context)
        self._unary_error()
        response = SendMessageResponse()
        response.message.CopyFrom(make_message())
        return response

    async def send_message_streaming(self, request, *, context=None):
        self._record("send_message_streaming", request, context)
        async for event in self._stream():
            yield event

    async def get_task(self, request, *, context=None):
        self._record("get_task", request, context)
        self._unary_error()
        return make_task()

    async def list_tasks(self, request, *, context=None):
        self._record("list_tasks", request, context)
        self._unary_error()
        return ListTasksResponse()

    async def cancel_task(self, request, *, context=None):
        self._record("cancel_task", request, context)
        self._unary_error()
        return make_task()

    async def create_task_push_notification_config(self, request, *, context=None):
        self._record("create_task_push_notification_config", request, context)
        self._unary_error()
        return request

    async def get_task_push_notification_config(self, request, *, context=None):
        self._record("get_task_push_notification_config", request, context)
        self._unary_error()
        return TaskPushNotificationConfig()

    async def list_task_push_notification_configs(self, request, *, context=None):
        self._record("list_task_push_notification_configs", request, context)
        self._unary_error()
        return ListTaskPushNotificationConfigsResponse()

    async def delete_task_push_notification_config(self, request, *, context=None):
        self._record("delete_task_push_notification_config", request, context)
        self._unary_error()
        return None

    async def subscribe(self, request, *, context=None):
        self._record("subscribe", request, context)
        async for event in self._stream():
            yield event

    async def get_extended_agent_card(self, request, *, context=None):
        self._record("get_extended_agent_card", request, context)
        self._unary_error()
        return AgentCard()

    async def close(self) -> None:
        return None


class AdapterTestCase(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.telemetry = Telemetry()
        self.addCleanup(self.telemetry.close)

    def manager(self, options: A2AEnrichmentOptions | None = None) -> SequentialPluginManager:
        return create_a2a_plugin(self.telemetry.observe, options=options)

    def client(self, manager, *, streaming: bool) -> tuple[BaseClient, FakeTransport]:
        transport = FakeTransport()
        client = BaseClient(
            make_agent_card(),
            ClientConfig(streaming=streaming),
            transport,
            [],
            plugins=manager,
        )
        return client, transport

    @staticmethod
    def send_request(extensions: list[str] | None = None) -> SendMessageRequest:
        request = SendMessageRequest()
        request.message.CopyFrom(make_message(extensions=extensions or []))
        return request


