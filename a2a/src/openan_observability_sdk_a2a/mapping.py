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

"""Maps A2A SDK method names and protocol payloads to OpenAN A2A attributes.

Only protocol identifiers and structural fields are read. Message text,
artifact contents, push notification URLs/tokens and authentication data are
never extracted.
"""

from __future__ import annotations

from typing import Any

from a2a.types.a2a_pb2 import (
    Message,
    Role,
    StreamResponse,
    Task,
    TaskArtifactUpdateEvent,
    TaskState,
    TaskStatusUpdateEvent,
)

# A2A SDK method names (client and server plugin hooks) to canonical operation names.
METHOD_OPERATIONS: dict[str, str] = {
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
}

# Only these operations produce -event and -end child spans on either side.
STREAMING_OPERATIONS: frozenset[str] = frozenset({"SendStreamingMessage", "SubscribeToTask"})


def operation_name(method: str) -> str | None:
    """Return the canonical operation name, or None for an unknown method."""

    if not isinstance(method, str):
        return None
    return METHOD_OPERATIONS.get(method)


def request_attributes(operation: str, payload: Any) -> dict[str, Any]:
    """Return protocol attributes for an A2A request payload."""

    attributes: dict[str, Any] = {"operation.name": operation}
    if operation in {"SendMessage", "SendStreamingMessage"}:
        if payload.HasField("message"):
            _message_attributes(attributes, payload.message)
    elif operation in {"GetTask", "CancelTask", "SubscribeToTask"}:
        _put(attributes, "task_id", getattr(payload, "id", ""))
    elif operation == "ListTasks":
        _put(attributes, "context_id", getattr(payload, "context_id", ""))
    elif operation == "CreateTaskPushNotificationConfig":
        _put(attributes, "task_id", getattr(payload, "task_id", ""))
        _put(attributes, "config_id", getattr(payload, "id", ""))
    elif operation in {"GetTaskPushNotificationConfig", "DeleteTaskPushNotificationConfig"}:
        _put(attributes, "task_id", getattr(payload, "task_id", ""))
        _put(attributes, "config_id", getattr(payload, "id", ""))
    elif operation == "ListTaskPushNotificationConfigs":
        _put(attributes, "task_id", getattr(payload, "task_id", ""))
    return attributes


def event_attributes(operation: str, payload: Any) -> dict[str, Any]:
    """Return protocol attributes for a stream event payload.

    Client transports deliver ``StreamResponse`` wrappers, while server
    handlers yield the inner event messages. Both shapes are accepted.
    """

    attributes: dict[str, Any] = {"operation.name": operation}
    event = unwrap_event(payload)
    if event is None:
        return attributes
    event_name = getattr(getattr(event, "DESCRIPTOR", None), "name", None)
    if isinstance(event_name, str) and event_name:
        attributes["streaming-event"] = event_name
    if isinstance(event, Message):
        _message_attributes(attributes, event)
    elif isinstance(event, Task):
        _put(attributes, "task_id", event.id)
        _put(attributes, "context_id", event.context_id)
        _task_state(attributes, event.status.state)
    elif isinstance(event, TaskStatusUpdateEvent):
        _put(attributes, "task_id", event.task_id)
        _put(attributes, "context_id", event.context_id)
        _task_state(attributes, event.status.state)
    elif isinstance(event, TaskArtifactUpdateEvent):
        _put(attributes, "task_id", event.task_id)
        _put(attributes, "context_id", event.context_id)
        if event.HasField("artifact"):
            _put(attributes, "artifact.name", event.artifact.name)
            attributes["parts.number"] = len(event.artifact.parts)
        attributes["artifact.append"] = bool(event.append)
        attributes["artifact.last_chunk"] = bool(event.last_chunk)
    return attributes


def unwrap_event(payload: Any) -> Any:
    """Return the event carried by a StreamResponse, or the payload itself."""

    if isinstance(payload, StreamResponse):
        which = payload.WhichOneof("payload")
        if which is None:
            return None
        return getattr(payload, which)
    return payload


def _message_attributes(attributes: dict[str, Any], message: Message) -> None:
    _put(attributes, "task_id", message.task_id)
    _put(attributes, "context_id", message.context_id)
    _put(attributes, "message_id", message.message_id)
    if message.role != Role.ROLE_UNSPECIFIED:
        try:
            attributes["role"] = Role.Name(message.role)
        except ValueError:
            pass
    attributes["parts.number"] = len(message.parts)
    if message.extensions:
        attributes["extensions"] = ",".join(message.extensions)


def _task_state(attributes: dict[str, Any], state: int) -> None:
    if not state:
        return
    try:
        name = TaskState.Name(state)
    except ValueError:
        return
    prefix = "TASK_STATE_"
    if name.startswith(prefix):
        attributes["task.status.state"] = name[len(prefix) :].lower()


def _put(attributes: dict[str, Any], name: str, value: Any) -> None:
    if isinstance(value, str) and value.strip():
        attributes[name] = value
