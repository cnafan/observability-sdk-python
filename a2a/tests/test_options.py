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
import os
import unittest
from unittest import mock

from a2a.types.a2a_pb2 import (
    AgentCard,
    CancelTaskRequest,
    DeleteTaskPushNotificationConfigRequest,
    GetExtendedAgentCardRequest,
    GetTaskPushNotificationConfigRequest,
    GetTaskRequest,
    ListTaskPushNotificationConfigsRequest,
    ListTaskPushNotificationConfigsResponse,
    ListTasksRequest,
    ListTasksResponse,
    SendMessageRequest,
    SendMessageResponse,
    SubscribeToTaskRequest,
    TaskPushNotificationConfig,
)
from opentelemetry import trace
from opentelemetry.trace import SpanKind, StatusCode
from support import (
    OFFICIAL_SCOPE_NAME,
    SCOPE_NAME,
    AdapterTestCase,
    Telemetry,
    make_message,
    make_task,
    run_stream,
    run_unary,
    stream_artifact_event,
    stream_status_event,
)

from openan_observability_sdk_a2a import A2AEnrichmentOptions, create_a2a_plugin
from openan_observability_sdk_a2a.plugin import STATE_KEY

PLUGIN_LOGGER = "openan_observability_sdk_a2a.plugin"


class OptionsTest(AdapterTestCase):
    async def test_attribute_provider_adds_extension_attributes_on_the_official_span(self) -> None:
        seen: list[tuple] = []

        def provider(operation, request, side):
            current = trace.get_current_span()
            seen.append((operation, request, side, current.get_span_context().span_id, current.name))
            return {
                "operation.name": "Overridden",
                "extension.name": "task-t",
                "task.type": "diagnosis",
                "task.object": "order-1",
            }

        manager = self.manager(A2AEnrichmentOptions(attribute_provider=provider))
        request = self.send_request()
        result, wrapper = await run_unary(
            manager, "send_message", request, result=SendMessageResponse(), side="client"
        )
        self.assertIsInstance(result, SendMessageResponse)
        span = self.telemetry.span("SendMessage")
        self.assertEqual(1, len(seen))
        self.assertEqual("SendMessage", seen[0][0])
        self.assertIs(request, seen[0][1])
        self.assertEqual("client", seen[0][2])
        self.assertEqual(span.context.span_id, seen[0][3])
        self.assertEqual("SendMessage", seen[0][4])
        attributes = dict(span.attributes)
        self.assertEqual("SendMessage", attributes["gen_ai.agent.a2a.operation.name"])
        self.assertEqual("task-t", attributes["gen_ai.agent.a2at.extension.name"])
        self.assertEqual("diagnosis", attributes["gen_ai.agent.a2at.task.type"])
        self.assertEqual("order-1", attributes["gen_ai.agent.a2at.task.object"])
        self.assertEqual("task-1", attributes["gen_ai.agent.a2a.task_id"])
        self.assertNotIn(STATE_KEY, wrapper.context.state)

    async def test_invalid_attribute_provider_results_fall_back_to_protocol_attributes(self) -> None:
        def raising(operation, request, side):
            raise RuntimeError("provider failed")

        def cancelled(operation, request, side):
            raise asyncio.CancelledError()

        invalid_providers = [
            ("unknown extension", lambda operation, request, side: {"extension.name": "unknown"}),
            (
                "invalid extension value",
                lambda operation, request, side: {"extension.name": "task-t", "task.type": " "},
            ),
            ("unknown attribute", lambda operation, request, side: {"unknown.attribute": "x"}),
            ("not a mapping", lambda operation, request, side: ["task.type"]),
            ("raising", raising),
            ("cancelled", cancelled),
        ]
        for label, provider in invalid_providers:
            with self.subTest(label=label):
                telemetry = Telemetry()
                try:
                    manager = create_a2a_plugin(
                        telemetry.observe, options=A2AEnrichmentOptions(attribute_provider=provider)
                    )
                    request = SendMessageRequest()
                    request.message.CopyFrom(make_message())
                    with self.assertLogs(PLUGIN_LOGGER, level="WARNING"):
                        result, wrapper = await run_unary(
                            manager, "send_message", request, result=SendMessageResponse()
                        )
                    self.assertIsInstance(result, SendMessageResponse)
                    span = telemetry.span("SendMessage")
                    attributes = dict(span.attributes)
                    self.assertEqual(StatusCode.OK, span.status.status_code)
                    self.assertEqual("SendMessage", attributes["gen_ai.agent.a2a.operation.name"])
                    self.assertEqual("task-1", attributes["gen_ai.agent.a2a.task_id"])
                    self.assertNotIn("gen_ai.agent.a2at.extension.name", attributes)
                    self.assertNotIn("gen_ai.agent.a2at.task.type", attributes)
                    self.assertNotIn("unknown.attribute", attributes)
                    self.assertNotIn(STATE_KEY, wrapper.context.state)
                finally:
                    telemetry.close()

    async def test_response_observer_receives_payloads_and_exceptions_are_swallowed(self) -> None:
        seen: list[tuple] = []

        def observer(operation, request, response, span):
            seen.append((operation, request, response, span.valid, span.span_context.span_id))
            raise RuntimeError("observer failed")

        manager = self.manager(A2AEnrichmentOptions(response_observer=observer))
        request = self.send_request()
        response = SendMessageResponse()
        response.message.CopyFrom(make_message(message_id="reply-1"))
        with self.assertLogs(PLUGIN_LOGGER, level="WARNING") as logs:
            result, wrapper = await run_unary(manager, "send_message", request, result=response)
        self.assertIs(response, result)
        span = self.telemetry.span("SendMessage")
        self.assertEqual(1, len(seen))
        self.assertEqual("SendMessage", seen[0][0])
        self.assertIs(request, seen[0][1])
        self.assertIs(response, seen[0][2])
        self.assertTrue(seen[0][3])
        self.assertEqual(span.context.span_id, seen[0][4])
        self.assertTrue(any("response_observer failed" in line for line in logs.output), logs.output)
        self.assertEqual(1, len(self.telemetry.spans()))
        self.assertEqual(StatusCode.OK, span.status.status_code)
        self.assertEqual(1, len(self.telemetry.metric_points("gen_ai.client.operation.duration")))

    async def test_response_observer_cancelled_error_is_ignored(self) -> None:
        def observer(operation, request, response, span):
            raise asyncio.CancelledError()

        manager = self.manager(A2AEnrichmentOptions(response_observer=observer))
        with self.assertLogs(PLUGIN_LOGGER, level="WARNING"):
            result, wrapper = await run_unary(
                manager, "send_message", self.send_request(), result=SendMessageResponse()
            )
        self.assertIsInstance(result, SendMessageResponse)
        self.assertEqual(["SendMessage"], [span.name for span in self.telemetry.spans()])
        self.assertEqual(StatusCode.OK, self.telemetry.spans()[0].status.status_code)

    async def test_stream_response_observer_exception_does_not_affect_the_stream(self) -> None:
        def observer(operation, request, response, span):
            raise RuntimeError("observer failed")

        manager = self.manager(A2AEnrichmentOptions(response_observer=observer))
        events = [stream_status_event(), stream_artifact_event()]
        with self.assertLogs(PLUGIN_LOGGER, level="WARNING"):
            emitted, _ = await run_stream(manager, "send_message_streaming", self.send_request(), events)
        self.assertEqual(events, emitted)
        names = [span.name for span in self.telemetry.spans()]
        self.assertEqual(1, names.count("SendStreamingMessage"))
        self.assertEqual(2, names.count("SendStreamingMessage-event"))
        self.assertEqual(1, names.count("SendStreamingMessage-end"))
        self.assertEqual(1, len(self.telemetry.metric_points("gen_ai.agent.a2a.streaming.duration")))

    async def test_response_observer_stream_calls_and_borrowed_handle_never_ends_official_span(self) -> None:
        calls: list[tuple] = []

        def observer(operation, request, response, span):
            calls.append((operation, request, response))

        manager = self.manager(A2AEnrichmentOptions(response_observer=observer))
        events = [stream_status_event(), stream_artifact_event()]
        request = self.send_request()
        emitted, wrapper = await run_stream(manager, "send_message_streaming", request, events)
        self.assertEqual(2, len(emitted))
        self.assertEqual(
            ["SendStreamingMessage-event", "SendStreamingMessage-event", "SendStreamingMessage-end"],
            [call[0] for call in calls],
        )
        for call in calls:
            self.assertIs(request, call[1])
        self.assertIs(events[0], calls[0][2])
        self.assertIs(events[1], calls[1][2])
        self.assertIs(events[1], calls[2][2])
        names = [span.name for span in self.telemetry.spans()]
        self.assertEqual(1, names.count("SendStreamingMessage"))
        self.assertEqual(2, names.count("SendStreamingMessage-event"))
        self.assertEqual(1, names.count("SendStreamingMessage-end"))
        main = self.telemetry.span("SendStreamingMessage")
        self.assertEqual(StatusCode.OK, main.status.status_code)
        self.assertEqual(1, len(self.telemetry.metric_points("gen_ai.agent.a2a.streaming.duration")))

    async def test_observer_cannot_close_the_borrowed_official_span(self) -> None:
        seen: list = []

        def observer(operation, request, response, span):
            seen.append(span)
            span.close()

        manager = self.manager(A2AEnrichmentOptions(response_observer=observer))
        result, wrapper = await run_unary(
            manager, "send_message", self.send_request(), result=SendMessageResponse()
        )
        self.assertIsInstance(result, SendMessageResponse)
        self.assertEqual(1, len(seen))
        spans = self.telemetry.spans()
        self.assertEqual(["SendMessage"], [span.name for span in spans])
        self.assertEqual(StatusCode.OK, spans[0].status.status_code)


class SafetyTest(AdapterTestCase):
    async def test_state_is_removed_and_current_context_is_restored(self) -> None:
        seen: list[int] = []

        def provider(operation, request, side):
            seen.append(trace.get_current_span().get_span_context().span_id)
            return None

        manager = self.manager(A2AEnrichmentOptions(attribute_provider=provider))
        request = self.send_request()
        with self.telemetry.tracer_provider.get_tracer("app").start_as_current_span("outer") as outer:
            result, wrapper = await run_unary(manager, "send_message", request, result=SendMessageResponse())
            self.assertIs(outer, trace.get_current_span())
            self.assertNotIn(STATE_KEY, wrapper.context.state)
            self.assertNotIn("a2a.otel.span", wrapper.context.state)
            stream_request = self.send_request()
            emitted, stream_wrapper = await run_stream(
                manager, "send_message_streaming", stream_request, [stream_status_event()]
            )
            self.assertEqual(1, len(emitted))
            self.assertIs(outer, trace.get_current_span())
            self.assertNotIn(STATE_KEY, stream_wrapper.context.state)
            self.assertNotIn("a2a.otel.span", stream_wrapper.context.state)
        main = self.telemetry.span("SendMessage")
        streaming_main = self.telemetry.span("SendStreamingMessage")
        self.assertEqual([main.context.span_id, streaming_main.context.span_id], seen)
        self.assertEqual(outer.get_span_context().span_id, main.parent.span_id)
        self.assertEqual(outer.get_span_context().span_id, streaming_main.parent.span_id)

    async def test_disabled_openan_sdk_does_not_enrich_or_record_metrics(self) -> None:
        telemetry = Telemetry(enabled=False)
        self.addCleanup(telemetry.close)
        provider_calls: list[tuple] = []
        observer_calls: list[tuple] = []
        options = A2AEnrichmentOptions(
            attribute_provider=lambda *args: provider_calls.append(args) or {"extension.name": "task-t",
                                                                             "task.type": "diagnosis"},
            response_observer=lambda *args: observer_calls.append(args),
        )
        manager = create_a2a_plugin(telemetry.observe, options=options)
        request = self.send_request()
        result, wrapper = await run_unary(manager, "send_message", request, result=SendMessageResponse())
        self.assertIsInstance(result, SendMessageResponse)
        spans = telemetry.spans()
        self.assertEqual(1, len(spans))
        span = spans[0]
        self.assertEqual(OFFICIAL_SCOPE_NAME, span.instrumentation_scope.name)
        attributes = dict(span.attributes)
        self.assertNotIn("gen_ai.agent.a2a.operation.name", attributes)
        self.assertNotIn("gen_ai.agent.a2at.extension.name", attributes)
        self.assertEqual([], provider_calls)
        self.assertEqual([], observer_calls)
        self.assertEqual([], telemetry.metric_points("gen_ai.client.operation.duration"))
        self.assertEqual([], telemetry.metric_points("gen_ai.agent.a2a.streaming.duration"))
        self.assertNotIn(STATE_KEY, wrapper.context.state)

    async def test_official_plugin_disabled_is_a_noop_even_with_an_outer_span(self) -> None:
        provider_calls: list[tuple] = []
        options = A2AEnrichmentOptions(
            attribute_provider=lambda *args: provider_calls.append(args) or {"extension.name": "task-t",
                                                                             "task.type": "diagnosis"}
        )
        with mock.patch.dict(os.environ, {"A2A_OTEL_PLUGIN_ENABLED": "false"}):
            manager = create_a2a_plugin(self.telemetry.observe, options=options)
        request = self.send_request()
        with self.telemetry.tracer_provider.get_tracer("app").start_as_current_span("outer") as outer:
            result, wrapper = await run_unary(manager, "send_message", request, result=SendMessageResponse())
            self.assertIsInstance(result, SendMessageResponse)
            self.assertIs(outer, trace.get_current_span())
            self.assertNotIn(STATE_KEY, wrapper.context.state)
            emitted, stream_wrapper = await run_stream(
                manager, "send_message_streaming", self.send_request(), [stream_status_event()]
            )
            self.assertEqual(1, len(emitted))
            self.assertIs(outer, trace.get_current_span())
            self.assertNotIn(STATE_KEY, stream_wrapper.context.state)
        spans = self.telemetry.spans()
        self.assertEqual(["outer"], [span.name for span in spans])
        attributes = dict(spans[0].attributes)
        self.assertNotIn("gen_ai.agent.a2a.operation.name", attributes)
        self.assertNotIn("gen_ai.agent.a2a.task_id", attributes)
        self.assertEqual([], provider_calls)
        self.assertEqual([], self.telemetry.metric_points("gen_ai.client.operation.duration"))
        self.assertEqual([], self.telemetry.metric_points("gen_ai.agent.a2a.streaming.duration"))

    async def test_unknown_method_is_not_enriched(self) -> None:
        provider_calls: list[tuple] = []
        options = A2AEnrichmentOptions(attribute_provider=lambda *args: provider_calls.append(args) or {})
        manager = self.manager(options)
        result, wrapper = await run_unary(manager, "unknown_method", object(), result="ok")
        self.assertEqual("ok", result)
        spans = self.telemetry.spans()
        self.assertEqual(["unknown_method"], [span.name for span in spans])
        attributes = dict(spans[0].attributes)
        self.assertNotIn("gen_ai.agent.a2a.operation.name", attributes)
        self.assertEqual([], provider_calls)
        self.assertEqual([], self.telemetry.metric_points("gen_ai.client.operation.duration"))
        self.assertNotIn(STATE_KEY, wrapper.context.state)

    async def test_every_canonical_operation_is_enriched_through_the_manager(self) -> None:
        manager = self.manager()
        task_id = {"gen_ai.agent.a2a.task_id": "task-1"}
        unary_cases = [
            ("send_message", SendMessageRequest(message=make_message()), SendMessageResponse(), "SendMessage", task_id),
            ("get_task", GetTaskRequest(id="task-1"), make_task(), "GetTask", task_id),
            ("list_tasks", ListTasksRequest(context_id="context-1"), ListTasksResponse(), "ListTasks",
             {"gen_ai.agent.a2a.context_id": "context-1"}),
            ("cancel_task", CancelTaskRequest(id="task-1"), make_task(), "CancelTask", task_id),
            (
                "create_task_push_notification_config",
                TaskPushNotificationConfig(task_id="task-1", id="config-1"),
                TaskPushNotificationConfig(),
                "CreateTaskPushNotificationConfig",
                {**task_id, "gen_ai.agent.a2a.config_id": "config-1"},
            ),
            (
                "get_task_push_notification_config",
                GetTaskPushNotificationConfigRequest(task_id="task-1", id="config-1"),
                TaskPushNotificationConfig(),
                "GetTaskPushNotificationConfig",
                {**task_id, "gen_ai.agent.a2a.config_id": "config-1"},
            ),
            (
                "list_task_push_notification_configs",
                ListTaskPushNotificationConfigsRequest(task_id="task-1"),
                ListTaskPushNotificationConfigsResponse(),
                "ListTaskPushNotificationConfigs",
                task_id,
            ),
            (
                "delete_task_push_notification_config",
                DeleteTaskPushNotificationConfigRequest(task_id="task-1", id="config-1"),
                None,
                "DeleteTaskPushNotificationConfig",
                {**task_id, "gen_ai.agent.a2a.config_id": "config-1"},
            ),
            (
                "get_extended_agent_card",
                GetExtendedAgentCardRequest(),
                AgentCard(),
                "GetExtendedAgentCard",
                {},
            ),
        ]
        for method, payload, result, operation, expected in unary_cases:
            with self.subTest(method=method):
                await run_unary(manager, method, payload, result=result, side="client")
                span = self.telemetry.span(operation)
                self.assertIs(SpanKind.CLIENT, span.kind)
                self.assertEqual(OFFICIAL_SCOPE_NAME, span.instrumentation_scope.name)
                attributes = dict(span.attributes)
                self.assertEqual(operation, attributes["gen_ai.agent.a2a.operation.name"])
                for key, value in expected.items():
                    self.assertEqual(value, attributes[key], key)

        stream_cases = [
            ("send_message_streaming", SendMessageRequest(message=make_message()), "SendStreamingMessage", task_id),
            ("subscribe", SubscribeToTaskRequest(id="task-1"), "SubscribeToTask", task_id),
        ]
        for method, payload, operation, expected in stream_cases:
            with self.subTest(method=method):
                await run_stream(manager, method, payload, [stream_status_event()], side="client")
                span = self.telemetry.span(operation)
                self.assertIs(SpanKind.CLIENT, span.kind)
                attributes = dict(span.attributes)
                self.assertEqual(operation, attributes["gen_ai.agent.a2a.operation.name"])
                for key, value in expected.items():
                    self.assertEqual(value, attributes[key], key)
                event = self.telemetry.span(f"{operation}-event")
                end = self.telemetry.span(f"{operation}-end")
                self.assertEqual(span.context.span_id, event.parent.span_id)
                self.assertEqual(span.context.span_id, end.parent.span_id)
                self.assertEqual(SCOPE_NAME, event.instrumentation_scope.name)
                self.assertEqual(SCOPE_NAME, end.instrumentation_scope.name)


if __name__ == "__main__":
    unittest.main()