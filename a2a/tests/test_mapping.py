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

import unittest

from a2a.types.a2a_pb2 import (
    ROLE_AGENT,
    ROLE_UNSPECIFIED,
    ROLE_USER,
    TASK_STATE_COMPLETED,
    TASK_STATE_UNSPECIFIED,
    CancelTaskRequest,
    DeleteTaskPushNotificationConfigRequest,
    GetExtendedAgentCardRequest,
    GetTaskPushNotificationConfigRequest,
    GetTaskRequest,
    ListTaskPushNotificationConfigsRequest,
    ListTasksRequest,
    SendMessageRequest,
    StreamResponse,
    SubscribeToTaskRequest,
    TaskPushNotificationConfig,
)
from openan_observability_sdk import SignalKind
from openan_observability_sdk.definitions import load_catalog
from opentelemetry.trace import SpanKind
from support import Telemetry, make_message, make_task, raw_artifact_event, raw_status_event

from openan_observability_sdk_a2a.mapping import (
    METHOD_OPERATIONS,
    STREAMING_OPERATIONS,
    event_attributes,
    operation_name,
    request_attributes,
    unwrap_event,
)


class OperationMappingTest(unittest.TestCase):
    def test_all_sdk_methods_map_to_canonical_operations(self):
        self.assertEqual(
            {
                "send_message": "SendMessage",
                "send_message_streaming": "SendStreamingMessage",
                "subscribe": "SubscribeToTask",
                "get_task": "GetTask",
                "list_tasks": "ListTasks",
                "cancel_task": "CancelTask",
                "create_task_push_notification_config": "CreateTaskPushNotificationConfig",
                "get_task_push_notification_config": "GetTaskPushNotificationConfig",
                "list_task_push_notification_configs": "ListTaskPushNotificationConfigs",
                "delete_task_push_notification_config": "DeleteTaskPushNotificationConfig",
                "get_extended_agent_card": "GetExtendedAgentCard",
            },
            METHOD_OPERATIONS,
        )
        for method, operation in METHOD_OPERATIONS.items():
            self.assertEqual(operation, operation_name(method))
        self.assertIsNone(operation_name("unknown_method"))
        self.assertIsNone(operation_name(None))

    def test_mapped_operations_exist_in_the_core_catalog(self):
        catalog = load_catalog()
        self.assertEqual(set(METHOD_OPERATIONS.values()), set(catalog.a2a.trace_names) - {
            "SendPushNotification",
            "SendStreamingMessage-event",
            "SendStreamingMessage-end",
            "SubscribeToTask-event",
            "SubscribeToTask-end",
        })
        self.assertEqual(frozenset({"SendStreamingMessage", "SubscribeToTask"}), STREAMING_OPERATIONS)
        for operation in STREAMING_OPERATIONS:
            self.assertIn(f"{operation}-event", catalog.a2a.trace_names)
            self.assertIn(f"{operation}-end", catalog.a2a.trace_names)


class RequestAttributeTest(unittest.TestCase):
    def test_send_message_reads_only_message_identifiers_and_structure(self):
        request = SendMessageRequest()
        request.message.CopyFrom(
            make_message(
                task_id="task-1",
                context_id="context-1",
                message_id="message-1",
                role=ROLE_USER,
                parts=3,
                extensions=["ext-a", "ext-b"],
            )
        )
        attributes = request_attributes("SendMessage", request)
        self.assertEqual(
            {
                "operation.name": "SendMessage",
                "task_id": "task-1",
                "context_id": "context-1",
                "message_id": "message-1",
                "role": "ROLE_USER",
                "parts.number": 3,
                "extensions": "ext-a,ext-b",
            },
            attributes,
        )
        self.assertNotIn("secret-body", str(attributes))

    def test_agent_role_and_empty_message_fields(self):
        request = SendMessageRequest()
        request.message.CopyFrom(make_message(role=ROLE_AGENT, parts=0, extensions=[]))
        attributes = request_attributes("SendStreamingMessage", request)
        self.assertEqual("ROLE_AGENT", attributes["role"])
        self.assertEqual(0, attributes["parts.number"])
        self.assertNotIn("extensions", attributes)

        request = SendMessageRequest()
        request.message.CopyFrom(make_message(role=ROLE_UNSPECIFIED, parts=1))
        attributes = request_attributes("SendMessage", request)
        self.assertNotIn("role", attributes)

        self.assertEqual({"operation.name": "SendMessage"}, request_attributes("SendMessage", SendMessageRequest()))

    def test_task_and_context_identifiers(self):
        cases = [
            ("GetTask", GetTaskRequest(id="task-1"), {"operation.name": "GetTask", "task_id": "task-1"}),
            ("CancelTask", CancelTaskRequest(id="task-2"), {"operation.name": "CancelTask", "task_id": "task-2"}),
            (
                "SubscribeToTask",
                SubscribeToTaskRequest(id="task-3"),
                {"operation.name": "SubscribeToTask", "task_id": "task-3"},
            ),
            (
                "ListTasks",
                ListTasksRequest(context_id="context-4"),
                {"operation.name": "ListTasks", "context_id": "context-4"},
            ),
        ]
        for operation, payload, expected in cases:
            with self.subTest(operation=operation):
                self.assertEqual(expected, request_attributes(operation, payload))

    def test_push_notification_configuration_identifiers_only(self):
        create = TaskPushNotificationConfig(task_id="task-1", id="config-1", url="https://secret.example/hook")
        create.token = "secret-token"
        self.assertEqual(
            {"operation.name": "CreateTaskPushNotificationConfig", "task_id": "task-1", "config_id": "config-1"},
            request_attributes("CreateTaskPushNotificationConfig", create),
        )
        get = GetTaskPushNotificationConfigRequest(task_id="task-1", id="config-1")
        self.assertEqual(
            {"operation.name": "GetTaskPushNotificationConfig", "task_id": "task-1", "config_id": "config-1"},
            request_attributes("GetTaskPushNotificationConfig", get),
        )
        list_request = ListTaskPushNotificationConfigsRequest(task_id="task-1")
        self.assertEqual(
            {"operation.name": "ListTaskPushNotificationConfigs", "task_id": "task-1"},
            request_attributes("ListTaskPushNotificationConfigs", list_request),
        )
        delete = DeleteTaskPushNotificationConfigRequest(task_id="task-1", id="config-1")
        self.assertEqual(
            {"operation.name": "DeleteTaskPushNotificationConfig", "task_id": "task-1", "config_id": "config-1"},
            request_attributes("DeleteTaskPushNotificationConfig", delete),
        )

    def test_extended_agent_card_has_only_operation(self):
        self.assertEqual(
            {"operation.name": "GetExtendedAgentCard"},
            request_attributes("GetExtendedAgentCard", GetExtendedAgentCardRequest(tenant="tenant-1")),
        )

    def test_request_attributes_do_not_read_unrelated_or_secret_fields(self):
        create = TaskPushNotificationConfig(task_id="task-1", id="config-1", url="https://secret.example/hook")
        create.token = "secret-token"
        attributes = request_attributes("CreateTaskPushNotificationConfig", create)
        serialized = str(attributes)
        for secret in ("secret.example", "secret-token"):
            self.assertNotIn(secret, serialized)


class EventAttributeTest(unittest.TestCase):
    def test_status_update_event(self):
        response = StreamResponse()
        response.status_update.task_id = "task-1"
        response.status_update.context_id = "context-1"
        response.status_update.status.state = TASK_STATE_COMPLETED
        attributes = event_attributes("SendStreamingMessage", response)
        self.assertEqual(
            {
                "operation.name": "SendStreamingMessage",
                "streaming-event": "TaskStatusUpdateEvent",
                "task_id": "task-1",
                "context_id": "context-1",
                "task.status.state": "completed",
            },
            attributes,
        )

    def test_artifact_update_event(self):
        response = StreamResponse()
        response.artifact_update.task_id = "task-1"
        response.artifact_update.context_id = "context-1"
        response.artifact_update.artifact.name = "report"
        response.artifact_update.artifact.parts.add().text = "secret-artifact-body"
        response.artifact_update.append = True
        response.artifact_update.last_chunk = True
        attributes = event_attributes("SubscribeToTask", response)
        self.assertEqual(
            {
                "operation.name": "SubscribeToTask",
                "streaming-event": "TaskArtifactUpdateEvent",
                "task_id": "task-1",
                "context_id": "context-1",
                "artifact.name": "report",
                "parts.number": 1,
                "artifact.append": True,
                "artifact.last_chunk": True,
            },
            attributes,
        )
        self.assertNotIn("secret-artifact-body", str(attributes))

    def test_artifact_event_without_artifact_still_records_flags(self):
        event = raw_artifact_event()
        event.ClearField("artifact")
        attributes = event_attributes("SendStreamingMessage", event)
        self.assertNotIn("artifact.name", attributes)
        self.assertNotIn("parts.number", attributes)
        self.assertIs(True, attributes["artifact.append"])
        self.assertIs(True, attributes["artifact.last_chunk"])

    def test_message_event(self):
        message = make_message(
            task_id="task-1",
            context_id="context-1",
            message_id="message-1",
            role=ROLE_AGENT,
            parts=2,
            extensions=["ext-a"],
        )
        response = StreamResponse()
        response.message.CopyFrom(message)
        attributes = event_attributes("SendStreamingMessage", response)
        self.assertEqual(
            {
                "operation.name": "SendStreamingMessage",
                "streaming-event": "Message",
                "task_id": "task-1",
                "context_id": "context-1",
                "message_id": "message-1",
                "role": "ROLE_AGENT",
                "parts.number": 2,
                "extensions": "ext-a",
            },
            attributes,
        )

    def test_task_event_records_state_and_raw_server_events_are_accepted(self):
        task = make_task(task_id="task-7", context_id="context-7", state=TASK_STATE_COMPLETED)
        attributes = event_attributes("SubscribeToTask", task)
        self.assertEqual(
            {
                "operation.name": "SubscribeToTask",
                "streaming-event": "Task",
                "task_id": "task-7",
                "context_id": "context-7",
                "task.status.state": "completed",
            },
            attributes,
        )
        status = event_attributes("SendStreamingMessage", raw_status_event(task_id="task-8", context_id="c-8"))
        self.assertEqual("TaskStatusUpdateEvent", status["streaming-event"])
        self.assertEqual("task-8", status["task_id"])
        self.assertEqual("c-8", status["context_id"])
        self.assertEqual("working", status["task.status.state"])

    def test_empty_or_unknown_events_only_have_operation(self):
        self.assertEqual(
            {"operation.name": "SendStreamingMessage"},
            event_attributes("SendStreamingMessage", StreamResponse()),
        )
        self.assertEqual({"operation.name": "SendStreamingMessage"}, event_attributes("SendStreamingMessage", None))
        self.assertIsNone(unwrap_event(StreamResponse()))

    def test_unspecified_state_is_omitted(self):
        task = make_task(state=TASK_STATE_UNSPECIFIED)
        attributes = event_attributes("SendStreamingMessage", task)
        self.assertNotIn("task.status.state", attributes)


class CoreDefinitionCompatibilityTest(unittest.TestCase):
    def test_mapped_request_and_event_attributes_are_accepted_by_core_definitions(self):
        requests = [
            ("SendMessage", SendMessageRequest(message=make_message(extensions=["ext-a"]))),
            ("SendStreamingMessage", SendMessageRequest(message=make_message(extensions=["ext-a"]))),
            ("GetTask", GetTaskRequest(id="task-1")),
            ("CancelTask", CancelTaskRequest(id="task-1")),
            ("SubscribeToTask", SubscribeToTaskRequest(id="task-1")),
            ("ListTasks", ListTasksRequest(context_id="context-1")),
            ("CreateTaskPushNotificationConfig", TaskPushNotificationConfig(task_id="task-1", id="config-1")),
            ("GetTaskPushNotificationConfig", GetTaskPushNotificationConfigRequest(task_id="task-1", id="config-1")),
            ("ListTaskPushNotificationConfigs", ListTaskPushNotificationConfigsRequest(task_id="task-1")),
            (
                "DeleteTaskPushNotificationConfig",
                DeleteTaskPushNotificationConfigRequest(task_id="task-1", id="config-1"),
            ),
            ("GetExtendedAgentCard", GetExtendedAgentCardRequest()),
        ]
        with Telemetry() as telemetry:
            tracer = telemetry.tracer_provider.get_tracer("mapping-test")
            for operation, payload in requests:
                with self.subTest(operation=operation):
                    span = tracer.start_span(operation, kind=SpanKind.CLIENT)
                    try:
                        self.assertTrue(
                            telemetry.observe.enrich_a2a_span(
                                span, operation, request_attributes(operation, payload)
                            )
                        )
                    finally:
                        span.end()
            events = [StreamResponse(status_update=raw_status_event()), raw_artifact_event()]
            for operation in STREAMING_OPERATIONS:
                for kind in (SignalKind.CLIENT, SignalKind.SERVER):
                    for event in events:
                        with self.subTest(operation=operation, kind=kind, event=type(event).__name__):
                            span = telemetry.observe.trace(
                                f"{operation}-event", kind, event_attributes(operation, event)
                            )
                            self.assertTrue(span.valid)
                            span.close()
                    end = telemetry.observe.trace(
                        f"{operation}-end",
                        kind,
                        {"operation.name": operation, "error.type": "RuntimeError"},
                    )
                    self.assertTrue(end.valid)
                    end.close()


if __name__ == "__main__":
    unittest.main()
