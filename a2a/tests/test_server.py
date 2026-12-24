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

from a2a.server.context import ServerCallContext
from a2a.types.a2a_pb2 import (
    TASK_STATE_COMPLETED,
    SendMessageRequest,
    SendMessageResponse,
    SubscribeToTaskRequest,
)
from opentelemetry import trace
from opentelemetry.trace import SpanKind, StatusCode
from support import (
    OFFICIAL_SCOPE_NAME,
    SCOPE_NAME,
    Telemetry,
    make_message,
    make_task,
    raw_artifact_event,
    raw_status_event,
    run_stream,
    run_unary,
)

from openan_observability_sdk_a2a import A2AEnrichmentOptions, create_a2a_plugin
from openan_observability_sdk_a2a.plugin import STATE_KEY

PLUGIN_LOGGER = "openan_observability_sdk_a2a.plugin"
TRACE_ID = "11111111111111111111111111111111"
PARENT_ID = "2222222222222222"


class ServerAdapterTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.telemetry = Telemetry()
        self.addCleanup(self.telemetry.close)

    def manager(self, options: A2AEnrichmentOptions | None = None):
        return create_a2a_plugin(self.telemetry.observe, options=options)

    @staticmethod
    def send_request() -> SendMessageRequest:
        request = SendMessageRequest()
        request.message.CopyFrom(make_message(extensions=["ext-a"]))
        return request

    async def test_standalone_server_span_uses_incoming_w3c_parent(self) -> None:
        manager = self.manager()
        context = ServerCallContext(
            state={
                "headers": {
                    "traceparent": f"00-{TRACE_ID}-{PARENT_ID}-01",
                    "authorization": "Bearer secret-token",
                }
            }
        )
        result, wrapper = await run_unary(
            manager,
            "send_message",
            self.send_request(),
            result=SendMessageResponse(),
            side="server",
            context=context,
        )
        self.assertIsInstance(result, SendMessageResponse)
        spans = self.telemetry.spans()
        self.assertEqual(["SendMessage"], [span.name for span in spans])
        span = spans[0]
        self.assertIs(SpanKind.SERVER, span.kind)
        self.assertEqual(OFFICIAL_SCOPE_NAME, span.instrumentation_scope.name)
        self.assertEqual(int(TRACE_ID, 16), span.context.trace_id)
        self.assertEqual(int(PARENT_ID, 16), span.parent.span_id)
        attributes = dict(span.attributes)
        self.assertEqual("SendMessage", attributes["a2a.method.name"])
        self.assertEqual("SendMessage", attributes["gen_ai.agent.a2a.operation.name"])
        self.assertEqual("task-1", attributes["gen_ai.agent.a2a.task_id"])
        self.assertEqual("context-1", attributes["gen_ai.agent.a2a.context_id"])
        self.assertEqual("message-1", attributes["gen_ai.agent.a2a.message_id"])
        self.assertEqual("ROLE_USER", attributes["gen_ai.agent.a2a.role"])
        self.assertEqual(2, attributes["gen_ai.agent.a2a.parts.number"])
        self.assertEqual("ext-a", attributes["gen_ai.agent.a2a.extensions"])
        self.assertNotIn("authorization", attributes)
        self.assertNotIn("traceparent", attributes)
        self.assertNotIn("Bearer", str(attributes))
        self.assertEqual(StatusCode.OK, span.status.status_code)
        self.assertEqual([], self.telemetry.metric_points("gen_ai.client.operation.duration"))
        self.assertEqual([], self.telemetry.metric_points("gen_ai.agent.a2a.streaming.duration"))
        self.assertNotIn(STATE_KEY, wrapper.context.state)
        self.assertNotIn("a2a.otel.span", wrapper.context.state)

    async def test_http_transport_server_span_is_reused_not_duplicated(self) -> None:
        manager = self.manager()
        tracer = self.telemetry.tracer_provider.get_tracer("http.test")
        with tracer.start_as_current_span(
            "POST /message:send", kind=SpanKind.SERVER, attributes={"http.request.method": "POST"}
        ) as transport_span:
            result, wrapper = await run_unary(
                manager,
                "send_message",
                self.send_request(),
                result=SendMessageResponse(),
                side="server",
                context=ServerCallContext(),
            )
            self.assertIs(transport_span, trace.get_current_span())
            self.assertNotIn(STATE_KEY, wrapper.context.state)
        spans = self.telemetry.spans()
        self.assertEqual(1, len(spans))
        span = spans[0]
        self.assertEqual(transport_span.get_span_context().span_id, span.context.span_id)
        self.assertEqual("SendMessage", span.name)
        self.assertIs(SpanKind.SERVER, span.kind)
        self.assertEqual("http.test", span.instrumentation_scope.name)
        self.assertIsNone(span.parent)
        attributes = dict(span.attributes)
        self.assertEqual("POST", attributes["http.request.method"])
        self.assertEqual("SendMessage", attributes["a2a.method.name"])
        self.assertEqual("SendMessage", attributes["gen_ai.agent.a2a.operation.name"])
        self.assertEqual("task-1", attributes["gen_ai.agent.a2a.task_id"])
        self.assertEqual("context-1", attributes["gen_ai.agent.a2a.context_id"])
        self.assertEqual(StatusCode.OK, span.status.status_code)
        self.assertEqual([], self.telemetry.metric_points("gen_ai.client.operation.duration"))

    async def test_grpc_transport_server_span_is_reused_not_duplicated(self) -> None:
        manager = self.manager()
        tracer = self.telemetry.tracer_provider.get_tracer("grpc.test")
        with tracer.start_as_current_span(
            "grpc-handler", kind=SpanKind.SERVER, attributes={"rpc.system": "grpc"}
        ):
            result, wrapper = await run_unary(
                manager,
                "send_message",
                self.send_request(),
                result=SendMessageResponse(),
                side="server",
                context=ServerCallContext(),
            )
            self.assertNotIn(STATE_KEY, wrapper.context.state)
        spans = self.telemetry.spans()
        self.assertEqual(1, len(spans))
        span = spans[0]
        self.assertEqual("grpc-handler", span.name)
        self.assertIs(SpanKind.SERVER, span.kind)
        self.assertEqual("grpc.test", span.instrumentation_scope.name)
        attributes = dict(span.attributes)
        self.assertEqual("grpc", attributes["rpc.system"])
        self.assertEqual("SendMessage", attributes["a2a.method.name"])
        self.assertEqual("SendMessage", attributes["gen_ai.agent.a2a.operation.name"])
        self.assertEqual("task-1", attributes["gen_ai.agent.a2a.task_id"])
        self.assertEqual([], self.telemetry.metric_points("gen_ai.client.operation.duration"))

    async def test_server_stream_records_event_and_end_children_without_metrics(self) -> None:
        manager = self.manager()
        events = [
            raw_status_event(),
            raw_artifact_event(),
            make_message(extensions=["ext-b"]),
            make_task(task_id="task-2", context_id="context-2", state=TASK_STATE_COMPLETED),
        ]
        emitted, wrapper = await run_stream(
            manager,
            "send_message_streaming",
            self.send_request(),
            events,
            side="server",
            context=ServerCallContext(),
        )
        self.assertEqual(events, emitted)
        by_name: dict[str, list] = {}
        for span in self.telemetry.spans():
            by_name.setdefault(span.name, []).append(span)
        self.assertEqual({"SendStreamingMessage", "SendStreamingMessage-event", "SendStreamingMessage-end"},
                         set(by_name))
        main = by_name["SendStreamingMessage"][0]
        self.assertIs(SpanKind.SERVER, main.kind)
        self.assertEqual(OFFICIAL_SCOPE_NAME, main.instrumentation_scope.name)
        self.assertEqual(StatusCode.OK, main.status.status_code)
        self.assertEqual("SendStreamingMessage", main.attributes["gen_ai.agent.a2a.operation.name"])
        self.assertEqual("task-1", main.attributes["gen_ai.agent.a2a.task_id"])
        event_spans = by_name["SendStreamingMessage-event"]
        self.assertEqual(4, len(event_spans))
        for event_span in event_spans:
            self.assertIs(SpanKind.SERVER, event_span.kind)
            self.assertEqual(SCOPE_NAME, event_span.instrumentation_scope.name)
            self.assertEqual(main.context.span_id, event_span.parent.span_id)
            self.assertEqual(StatusCode.OK, event_span.status.status_code)
            self.assertEqual(
                "SendStreamingMessage", event_span.attributes["gen_ai.agent.a2a.operation.name"]
            )
        by_event = {span.attributes["gen_ai.agent.a2a.streaming-event"]: dict(span.attributes) for span in event_spans}
        self.assertEqual("working", by_event["TaskStatusUpdateEvent"]["gen_ai.agent.a2a.task.status.state"])
        artifact = by_event["TaskArtifactUpdateEvent"]
        self.assertEqual("report", artifact["gen_ai.agent.a2at.artifact.name"])
        self.assertEqual(1, artifact["gen_ai.agent.a2a.parts.number"])
        self.assertIs(True, artifact["gen_ai.agent.a2at.artifact.append"])
        self.assertIs(True, artifact["gen_ai.agent.a2at.artifact.last_chunk"])
        message = by_event["Message"]
        self.assertEqual("ROLE_USER", message["gen_ai.agent.a2a.role"])
        self.assertEqual(2, message["gen_ai.agent.a2a.parts.number"])
        self.assertEqual("ext-b", message["gen_ai.agent.a2a.extensions"])
        task = by_event["Task"]
        self.assertEqual("task-2", task["gen_ai.agent.a2a.task_id"])
        self.assertEqual("context-2", task["gen_ai.agent.a2a.context_id"])
        self.assertEqual("completed", task["gen_ai.agent.a2a.task.status.state"])
        self.assertNotIn("secret-artifact-body", str(by_event))
        end = by_name["SendStreamingMessage-end"][0]
        self.assertIs(SpanKind.SERVER, end.kind)
        self.assertEqual(SCOPE_NAME, end.instrumentation_scope.name)
        self.assertEqual(main.context.span_id, end.parent.span_id)
        self.assertEqual(StatusCode.OK, end.status.status_code)
        self.assertEqual("SendStreamingMessage", end.attributes["gen_ai.agent.a2a.operation.name"])
        self.assertEqual([], self.telemetry.metric_points("gen_ai.client.operation.duration"))
        self.assertEqual([], self.telemetry.metric_points("gen_ai.agent.a2a.streaming.duration"))
        self.assertNotIn(STATE_KEY, wrapper.context.state)

    async def test_subscribe_server_stream_uses_subscribe_operation(self) -> None:
        manager = self.manager()
        request = SubscribeToTaskRequest(id="task-9")
        emitted, wrapper = await run_stream(
            manager,
            "subscribe",
            request,
            [raw_status_event(task_id="task-9", context_id="context-9")],
            side="server",
            context=ServerCallContext(),
        )
        self.assertEqual(1, len(emitted))
        main = self.telemetry.span("SubscribeToTask")
        self.assertIs(SpanKind.SERVER, main.kind)
        self.assertEqual("SubscribeToTask", main.attributes["gen_ai.agent.a2a.operation.name"])
        self.assertEqual("task-9", main.attributes["gen_ai.agent.a2a.task_id"])
        event = self.telemetry.span("SubscribeToTask-event")
        self.assertEqual(main.context.span_id, event.parent.span_id)
        self.assertEqual("TaskStatusUpdateEvent", event.attributes["gen_ai.agent.a2a.streaming-event"])
        end = self.telemetry.span("SubscribeToTask-end")
        self.assertEqual(main.context.span_id, end.parent.span_id)
        self.assertEqual([], self.telemetry.metric_points("gen_ai.client.operation.duration"))
        self.assertNotIn(STATE_KEY, wrapper.context.state)

    async def test_http_transport_stream_children_parent_to_the_transport_span(self) -> None:
        manager = self.manager()
        tracer = self.telemetry.tracer_provider.get_tracer("http.test")
        with tracer.start_as_current_span(
            "POST /message:stream", kind=SpanKind.SERVER, attributes={"http.request.method": "POST"}
        ):
            emitted, wrapper = await run_stream(
                manager,
                "send_message_streaming",
                self.send_request(),
                [raw_status_event(), raw_artifact_event()],
                side="server",
                context=ServerCallContext(),
            )
            self.assertEqual(2, len(emitted))
            self.assertNotIn(STATE_KEY, wrapper.context.state)
        spans = self.telemetry.spans()
        main = self.telemetry.span("SendStreamingMessage")
        self.assertEqual("http.test", main.instrumentation_scope.name)
        self.assertEqual("SendStreamingMessage", main.name)
        self.assertIs(SpanKind.SERVER, main.kind)
        self.assertEqual("SendStreamingMessage", main.attributes["gen_ai.agent.a2a.operation.name"])
        events = [span for span in spans if span.name == "SendStreamingMessage-event"]
        self.assertEqual(2, len(events))
        for event in events:
            self.assertEqual(main.context.span_id, event.parent.span_id)
            self.assertEqual(SCOPE_NAME, event.instrumentation_scope.name)
        end = self.telemetry.span("SendStreamingMessage-end")
        self.assertEqual(main.context.span_id, end.parent.span_id)
        self.assertEqual([], self.telemetry.metric_points("gen_ai.client.operation.duration"))
        self.assertEqual([], self.telemetry.metric_points("gen_ai.agent.a2a.streaming.duration"))

    async def test_server_unary_error_and_cancellation(self) -> None:
        manager = self.manager()
        with self.assertRaisesRegex(RuntimeError, "boom"):
            await run_unary(
                manager,
                "send_message",
                self.send_request(),
                side="server",
                error=RuntimeError("boom"),
            )
        span = self.telemetry.span("SendMessage")
        self.assertEqual(StatusCode.ERROR, span.status.status_code)
        self.assertEqual("builtins.RuntimeError", span.attributes["error.type"])
        self.assertEqual([], self.telemetry.metric_points("gen_ai.client.operation.duration"))

        telemetry = Telemetry()
        self.addCleanup(telemetry.close)
        manager = create_a2a_plugin(telemetry.observe)
        with self.assertRaises(asyncio.CancelledError):
            await run_unary(
                manager,
                "send_message",
                self.send_request(),
                side="server",
                error=asyncio.CancelledError(),
            )
        span = telemetry.span("SendMessage")
        self.assertEqual(StatusCode.OK, span.status.status_code)
        self.assertNotIn("error.type", span.attributes)
        self.assertEqual([], telemetry.metric_points("gen_ai.client.operation.duration"))

    async def test_server_stream_error_marks_end_and_main_but_records_no_metrics(self) -> None:
        manager = self.manager()
        with self.assertRaisesRegex(RuntimeError, "boom"):
            await run_stream(
                manager,
                "send_message_streaming",
                self.send_request(),
                [raw_status_event()],
                side="server",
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
        self.assertEqual([], self.telemetry.metric_points("gen_ai.client.operation.duration"))
        self.assertEqual([], self.telemetry.metric_points("gen_ai.agent.a2a.streaming.duration"))

    async def test_server_stream_cancellation_is_not_a_failure(self) -> None:
        manager = self.manager()
        with self.assertRaises(asyncio.CancelledError):
            await run_stream(
                manager,
                "send_message_streaming",
                self.send_request(),
                [raw_status_event()],
                side="server",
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
        self.assertEqual([], self.telemetry.metric_points("gen_ai.client.operation.duration"))

    async def test_server_attribute_provider_side_and_observer_failure_are_safe(self) -> None:
        provider_calls: list[tuple] = []
        observer_calls: list[tuple] = []

        def provider(operation, request, side):
            provider_calls.append(
                (operation, request, side, trace.get_current_span().get_span_context().span_id)
            )
            return {"extension.name": "task-t", "task.type": "diagnosis"}

        def observer(operation, request, response, span):
            observer_calls.append((operation, request, response, span.span_context.span_id))
            raise RuntimeError("observer failed")

        manager = self.manager(A2AEnrichmentOptions(attribute_provider=provider, response_observer=observer))
        request = self.send_request()
        response = SendMessageResponse()
        response.message.CopyFrom(make_message(message_id="reply-1"))
        with self.assertLogs(PLUGIN_LOGGER, level="WARNING"):
            result, wrapper = await run_unary(
                manager,
                "send_message",
                request,
                result=response,
                side="server",
                context=ServerCallContext(),
            )
        self.assertIs(response, result)
        span = self.telemetry.span("SendMessage")
        self.assertEqual(1, len(provider_calls))
        self.assertEqual("SendMessage", provider_calls[0][0])
        self.assertIs(request, provider_calls[0][1])
        self.assertEqual("server", provider_calls[0][2])
        self.assertEqual(span.context.span_id, provider_calls[0][3])
        attributes = dict(span.attributes)
        self.assertEqual("task-t", attributes["gen_ai.agent.a2at.extension.name"])
        self.assertEqual("diagnosis", attributes["gen_ai.agent.a2at.task.type"])
        self.assertEqual(1, len(observer_calls))
        self.assertEqual("SendMessage", observer_calls[0][0])
        self.assertIs(request, observer_calls[0][1])
        self.assertIs(response, observer_calls[0][2])
        self.assertEqual(span.context.span_id, observer_calls[0][3])
        self.assertEqual(StatusCode.OK, span.status.status_code)
        self.assertEqual(1, len(self.telemetry.spans()))
        self.assertNotIn(STATE_KEY, wrapper.context.state)


if __name__ == "__main__":
    unittest.main()
