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


from __future__ import annotations

import asyncio
import unittest
from unittest import mock

from a2a import plugins
from a2a.client.base_client import BaseClient
from a2a.client.client import ClientConfig
from a2a.plugins.manager import SequentialPluginManager, get_global, sequential, set_global
from a2a.plugins.otel import OpenTelemetryPlugin
from a2a.types.a2a_pb2 import SendMessageResponse, SubscribeToTaskRequest
from openan_observability_sdk import ObservabilitySdk, SdkConfig
from opentelemetry import trace
from opentelemetry.trace import SpanKind, StatusCode
from support import (
    OFFICIAL_SCOPE_NAME,
    SCOPE_NAME,
    AdapterTestCase,
    FakeTransport,
    make_agent_card,
    run_stream,
    run_unary,
    stream_artifact_event,
    stream_message_event,
    stream_status_event,
)

from openan_observability_sdk_a2a import (
    OpenanEnrichmentPlugin,
    create_a2a_plugin,
)
from openan_observability_sdk_a2a import plugin as plugin_module
from openan_observability_sdk_a2a.plugin import STATE_KEY


class FactoryTest(AdapterTestCase):
    def test_factory_returns_sequential_official_then_enrichment(self) -> None:
        manager = create_a2a_plugin(self.telemetry.observe)
        self.assertIsInstance(manager, SequentialPluginManager)
        self.assertEqual(2, len(manager.plugins))
        self.assertIsInstance(manager.plugins[0], OpenTelemetryPlugin)
        self.assertIsInstance(manager.plugins[1], OpenanEnrichmentPlugin)
        self.assertTrue(manager.has_client_hooks)
        self.assertTrue(manager.has_server_hooks)

    def test_factory_passes_sdk_tracer_provider_to_the_official_plugin(self) -> None:
        observe = self.telemetry.observe
        with mock.patch.object(plugin_module, "OpenTelemetryPlugin", wraps=OpenTelemetryPlugin) as official:
            manager = create_a2a_plugin(observe)
        official.assert_called_once_with(tracer_provider=observe.get_tracer_provider())
        self.assertIsInstance(manager.plugins[0], OpenTelemetryPlugin)

    def test_factory_accepts_observability_sdk_and_rejects_other_values(self) -> None:
        sdk = ObservabilitySdk.start(SdkConfig(enabled=False))
        self.addCleanup(sdk.close)
        manager = create_a2a_plugin(sdk)
        self.assertIsInstance(manager.plugins[0], OpenTelemetryPlugin)
        self.assertIsInstance(manager.plugins[1], OpenanEnrichmentPlugin)
        with self.assertRaises(TypeError):
            create_a2a_plugin(object())  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            OpenanEnrichmentPlugin(object())  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            OpenanEnrichmentPlugin(self.telemetry.observe, options=object())  # type: ignore[arg-type]

    async def test_set_global_registration_is_captured_by_a_new_client(self) -> None:
        previous = get_global()
        self.addCleanup(set_global, previous)
        plugins.set_global(create_a2a_plugin(self.telemetry.observe))
        transport = FakeTransport()
        client = BaseClient(make_agent_card(), ClientConfig(streaming=False), transport, [])
        async for _ in client.send_message(self.send_request()):
            pass
        span = self.telemetry.span("SendMessage")
        self.assertEqual("SendMessage", span.attributes["gen_ai.agent.a2a.operation.name"])

    async def test_enrichment_registered_before_official_does_not_enrich(self) -> None:
        manager = sequential(
            OpenanEnrichmentPlugin(self.telemetry.observe),
            OpenTelemetryPlugin(tracer_provider=self.telemetry.observe.get_tracer_provider()),
        )
        request = self.send_request()
        result, wrapper = await run_unary(manager, "send_message", request, result=SendMessageResponse())
        self.assertIsInstance(result, SendMessageResponse)
        spans = self.telemetry.spans()
        self.assertEqual(["SendMessage"], [span.name for span in spans])
        self.assertNotIn("gen_ai.agent.a2a.operation.name", dict(spans[0].attributes))
        self.assertEqual([], self.telemetry.metric_points("gen_ai.client.operation.duration"))
        self.assertNotIn(STATE_KEY, wrapper.context.state)

    async def test_standalone_enrichment_does_not_use_an_unrelated_current_span(self) -> None:
        enrichment = OpenanEnrichmentPlugin(self.telemetry.observe)
        request = self.send_request()
        with self.telemetry.tracer_provider.get_tracer("app").start_as_current_span("outer") as outer:
            result, wrapper = await run_unary(enrichment, "send_message", request, result=SendMessageResponse())
            self.assertIs(outer, trace.get_current_span())
        self.assertIsInstance(result, SendMessageResponse)
        self.assertEqual(["outer"], [span.name for span in self.telemetry.spans()])
        self.assertNotIn("gen_ai.agent.a2a.operation.name", dict(self.telemetry.spans()[0].attributes))
        self.assertNotIn(STATE_KEY, wrapper.context.state)


class ClientUnaryTest(AdapterTestCase):
    async def test_unary_call_creates_one_official_span_and_enriches_it(self) -> None:
        manager = self.manager()
        client, transport = self.client(manager, streaming=False)
        events = [event async for event in client.send_message(self.send_request(extensions=["ext-a"]))]
        self.assertEqual(1, len(events))

        spans = self.telemetry.spans()
        self.assertEqual(["SendMessage"], [span.name for span in spans])
        span = spans[0]
        self.assertIs(SpanKind.CLIENT, span.kind)
        self.assertEqual(OFFICIAL_SCOPE_NAME, span.instrumentation_scope.name)
        self.assertIsNone(span.parent)
        self.assertEqual(StatusCode.OK, span.status.status_code)
        attributes = dict(span.attributes)
        self.assertEqual("SendMessage", attributes["a2a.method.name"])
        self.assertEqual("SendMessage", attributes["gen_ai.agent.a2a.operation.name"])
        self.assertEqual("task-1", attributes["gen_ai.agent.a2a.task_id"])
        self.assertEqual("context-1", attributes["gen_ai.agent.a2a.context_id"])
        self.assertEqual("message-1", attributes["gen_ai.agent.a2a.message_id"])
        self.assertEqual("ROLE_USER", attributes["gen_ai.agent.a2a.role"])
        self.assertEqual(2, attributes["gen_ai.agent.a2a.parts.number"])
        self.assertEqual("ext-a", attributes["gen_ai.agent.a2a.extensions"])
        self.assertNotIn("gen_ai.agent.a2a.streaming-event", attributes)
        self.assertNotIn("secret-body", str(attributes))

        carrier = transport.contexts[0].service_parameters
        self.assertIsNotNone(carrier)
        expected = f"00-{span.context.trace_id:032x}-{span.context.span_id:016x}-"
        self.assertTrue(carrier["traceparent"].startswith(expected), carrier["traceparent"])
        self.assertEqual(1, len(transport.calls))

        points = self.telemetry.metric_points("gen_ai.client.operation.duration")
        self.assertEqual(1, len(points))
        self.assertEqual(
            {"gen_ai.agent.a2a.operation.name": "SendMessage", "gen_ai.system": "a2a"},
            dict(points[0].attributes),
        )
        self.assertEqual({SCOPE_NAME}, self.telemetry.metric_scopes("gen_ai.client.operation.duration"))
        self.assertIn(span.context.span_id, [exemplar.span_id for exemplar in points[0].exemplars])
        self.assertEqual([], self.telemetry.metric_points("gen_ai.agent.a2a.streaming.duration"))

    async def test_unary_error_sets_error_type_and_records_duration(self) -> None:
        manager = self.manager()
        client, transport = self.client(manager, streaming=False)
        transport.error = RuntimeError("boom")
        with self.assertRaisesRegex(RuntimeError, "boom"):
            async for _ in client.send_message(self.send_request()):
                pass
        spans = self.telemetry.spans()
        self.assertEqual(["SendMessage"], [span.name for span in spans])
        span = spans[0]
        self.assertEqual(StatusCode.ERROR, span.status.status_code)
        # The official after hook runs after ours and rewrites error.type with its own value.
        self.assertEqual("builtins.RuntimeError", span.attributes["error.type"])
        points = self.telemetry.metric_points("gen_ai.client.operation.duration")
        self.assertEqual(1, len(points))
        self.assertEqual(
            {
                "gen_ai.agent.a2a.operation.name": "SendMessage",
                "error.type": "RuntimeError",
                "gen_ai.system": "a2a",
            },
            dict(points[0].attributes),
        )
        self.assertEqual([], self.telemetry.metric_points("gen_ai.agent.a2a.streaming.duration"))

    async def test_unary_cancellation_is_not_a_failure(self) -> None:
        manager = self.manager()
        client, transport = self.client(manager, streaming=False)
        transport.error = asyncio.CancelledError()
        with self.assertRaises(asyncio.CancelledError):
            async for _ in client.send_message(self.send_request()):
                pass
        spans = self.telemetry.spans()
        self.assertEqual(["SendMessage"], [span.name for span in spans])
        span = spans[0]
        self.assertEqual(StatusCode.OK, span.status.status_code)
        self.assertNotIn("error.type", span.attributes)
        points = self.telemetry.metric_points("gen_ai.client.operation.duration")
        self.assertEqual(1, len(points))
        self.assertEqual(
            {"gen_ai.agent.a2a.operation.name": "SendMessage", "gen_ai.system": "a2a"},
            dict(points[0].attributes),
        )


class ClientStreamTest(AdapterTestCase):
    async def test_stream_records_event_children_end_child_and_both_durations(self) -> None:
        manager = self.manager()
        client, transport = self.client(manager, streaming=True)
        transport.stream_events = [stream_status_event(), stream_artifact_event(), stream_message_event()]
        events = [event async for event in client.send_message(self.send_request(extensions=["ext-a"]))]
        self.assertEqual(3, len(events))

        by_name: dict[str, list] = {}
        for span in self.telemetry.spans():
            by_name.setdefault(span.name, []).append(span)
        self.assertEqual(
            {"SendStreamingMessage", "SendStreamingMessage-event", "SendStreamingMessage-end"}, set(by_name)
        )
        main = by_name["SendStreamingMessage"][0]
        self.assertIs(SpanKind.CLIENT, main.kind)
        self.assertEqual(OFFICIAL_SCOPE_NAME, main.instrumentation_scope.name)
        self.assertEqual(StatusCode.OK, main.status.status_code)
        self.assertEqual("SendStreamingMessage", main.attributes["gen_ai.agent.a2a.operation.name"])
        self.assertEqual("task-1", main.attributes["gen_ai.agent.a2a.task_id"])

        event_spans = by_name["SendStreamingMessage-event"]
        self.assertEqual(3, len(event_spans))
        for event_span in event_spans:
            self.assertIs(SpanKind.CLIENT, event_span.kind)
            self.assertEqual(SCOPE_NAME, event_span.instrumentation_scope.name)
            self.assertEqual(main.context.span_id, event_span.parent.span_id)
            self.assertEqual(StatusCode.OK, event_span.status.status_code)
            self.assertEqual(
                "SendStreamingMessage", event_span.attributes["gen_ai.agent.a2a.operation.name"]
            )
        by_event = {span.attributes["gen_ai.agent.a2a.streaming-event"]: dict(span.attributes) for span in event_spans}
        status = by_event["TaskStatusUpdateEvent"]
        self.assertEqual("task-1", status["gen_ai.agent.a2a.task_id"])
        self.assertEqual("context-1", status["gen_ai.agent.a2a.context_id"])
        self.assertEqual("working", status["gen_ai.agent.a2a.task.status.state"])
        artifact = by_event["TaskArtifactUpdateEvent"]
        self.assertEqual("report", artifact["gen_ai.agent.a2at.artifact.name"])
        self.assertEqual(1, artifact["gen_ai.agent.a2a.parts.number"])
        self.assertIs(True, artifact["gen_ai.agent.a2at.artifact.append"])
        self.assertIs(False, artifact["gen_ai.agent.a2at.artifact.last_chunk"])
        message = by_event["Message"]
        self.assertEqual("message-1", message["gen_ai.agent.a2a.message_id"])
        self.assertEqual("ROLE_USER", message["gen_ai.agent.a2a.role"])
        self.assertEqual(2, message["gen_ai.agent.a2a.parts.number"])
        self.assertNotIn("secret-body", str(by_event))
        self.assertNotIn("secret-artifact-body", str(by_event))

        end_spans = by_name["SendStreamingMessage-end"]
        self.assertEqual(1, len(end_spans))
        end = end_spans[0]
        self.assertIs(SpanKind.CLIENT, end.kind)
        self.assertEqual(SCOPE_NAME, end.instrumentation_scope.name)
        self.assertEqual(main.context.span_id, end.parent.span_id)
        self.assertEqual(StatusCode.OK, end.status.status_code)
        self.assertEqual("SendStreamingMessage", end.attributes["gen_ai.agent.a2a.operation.name"])
        self.assertNotIn("error.type", end.attributes)

        carrier = transport.contexts[0].service_parameters
        expected = f"00-{main.context.trace_id:032x}-{main.context.span_id:016x}-"
        self.assertTrue(carrier["traceparent"].startswith(expected), carrier["traceparent"])
        snapshot = self.telemetry.metrics_snapshot()
        for name in ("gen_ai.client.operation.duration", "gen_ai.agent.a2a.streaming.duration"):
            scope, points = snapshot[name]
            self.assertEqual(SCOPE_NAME, scope)
            self.assertEqual(1, len(points), name)
            self.assertEqual(
                {"gen_ai.agent.a2a.operation.name": "SendStreamingMessage", "gen_ai.system": "a2a"},
                dict(points[0].attributes),
            )
            self.assertIn(main.context.span_id, [exemplar.span_id for exemplar in points[0].exemplars])

    async def test_subscribe_stream_uses_subscribe_operation(self) -> None:
        manager = self.manager()
        client, transport = self.client(manager, streaming=True)
        transport.stream_events = [stream_status_event(task_id="task-9", context_id="context-9")]
        request = SubscribeToTaskRequest(id="task-9")
        events = [event async for event in client.subscribe(request)]
        self.assertEqual(1, len(events))
        main = self.telemetry.span("SubscribeToTask")
        self.assertIs(SpanKind.CLIENT, main.kind)
        self.assertEqual("task-9", main.attributes["gen_ai.agent.a2a.task_id"])
        self.assertEqual("SubscribeToTask", main.attributes["gen_ai.agent.a2a.operation.name"])
        event_span = self.telemetry.span("SubscribeToTask-event")
        self.assertEqual("task-9", event_span.attributes["gen_ai.agent.a2a.task_id"])
        self.assertEqual("TaskStatusUpdateEvent", event_span.attributes["gen_ai.agent.a2a.streaming-event"])
        end_span = self.telemetry.span("SubscribeToTask-end")
        self.assertEqual(main.context.span_id, end_span.parent.span_id)
        self.assertIn("traceparent", transport.contexts[0].service_parameters)
        for name in ("gen_ai.client.operation.duration", "gen_ai.agent.a2a.streaming.duration"):
            points = self.telemetry.metric_points(name)
            self.assertEqual(1, len(points), name)
            self.assertEqual("SubscribeToTask", points[0].attributes["gen_ai.agent.a2a.operation.name"])

    async def test_stream_closed_early_still_records_end_and_metrics_once(self) -> None:
        manager = self.manager()
        client, transport = self.client(manager, streaming=True)
        transport.stream_events = [stream_status_event(), stream_artifact_event()]
        stream = client.send_message(self.send_request())
        first = await anext(stream)
        self.assertEqual("status_update", first.WhichOneof("payload"))
        await stream.aclose()
        await stream.aclose()
        names = [span.name for span in self.telemetry.spans()]
        self.assertEqual(1, names.count("SendStreamingMessage"))
        self.assertEqual(1, names.count("SendStreamingMessage-event"))
        self.assertEqual(1, names.count("SendStreamingMessage-end"))
        main = self.telemetry.span("SendStreamingMessage")
        end = self.telemetry.span("SendStreamingMessage-end")
        self.assertEqual(StatusCode.OK, main.status.status_code)
        self.assertEqual(StatusCode.OK, end.status.status_code)
        for name in ("gen_ai.client.operation.duration", "gen_ai.agent.a2a.streaming.duration"):
            points = self.telemetry.metric_points(name)
            self.assertEqual(1, len(points), name)
            self.assertNotIn("error.type", dict(points[0].attributes))

    async def test_stream_error_marks_end_and_main_and_records_error_dimension(self) -> None:
        manager = self.manager()
        request = self.send_request()
        with self.assertRaisesRegex(RuntimeError, "boom"):
            await run_stream(
                manager,
                "send_message_streaming",
                request,
                [stream_status_event()],
                side="client",
                error=RuntimeError("boom"),
            )
        main = self.telemetry.span("SendStreamingMessage")
        end = self.telemetry.span("SendStreamingMessage-end")
        event = self.telemetry.span("SendStreamingMessage-event")
        self.assertEqual(StatusCode.ERROR, main.status.status_code)
        self.assertEqual(StatusCode.ERROR, end.status.status_code)
        self.assertEqual("RuntimeError", end.attributes["error.type"])
        self.assertEqual("builtins.RuntimeError", main.attributes["error.type"])
        self.assertEqual(StatusCode.OK, event.status.status_code)
        for name in ("gen_ai.client.operation.duration", "gen_ai.agent.a2a.streaming.duration"):
            points = self.telemetry.metric_points(name)
            self.assertEqual(1, len(points), name)
            self.assertEqual(
                {
                    "gen_ai.agent.a2a.operation.name": "SendStreamingMessage",
                    "error.type": "RuntimeError",
                    "gen_ai.system": "a2a",
                },
                dict(points[0].attributes),
            )

    async def test_stream_cancellation_is_not_a_failure(self) -> None:
        manager = self.manager()
        request = self.send_request()
        with self.assertRaises(asyncio.CancelledError):
            await run_stream(
                manager,
                "send_message_streaming",
                request,
                [stream_status_event()],
                side="client",
                error=asyncio.CancelledError(),
            )
        main = self.telemetry.span("SendStreamingMessage")
        end = self.telemetry.span("SendStreamingMessage-end")
        event = self.telemetry.span("SendStreamingMessage-event")
        self.assertEqual(StatusCode.OK, main.status.status_code)
        self.assertEqual(StatusCode.OK, end.status.status_code)
        self.assertEqual(StatusCode.OK, event.status.status_code)
        self.assertNotIn("error.type", main.attributes)
        self.assertNotIn("error.type", end.attributes)
        for name in ("gen_ai.client.operation.duration", "gen_ai.agent.a2a.streaming.duration"):
            points = self.telemetry.metric_points(name)
            self.assertEqual(1, len(points), name)
            self.assertNotIn("error.type", dict(points[0].attributes))




if __name__ == "__main__":
    unittest.main()
