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

"""Names accepted by the bundled signal definitions.

Prefix constants require a nonempty suffix. The values mirror the Java
``SignalNames`` class one-for-one.
"""


class SignalNames:
    """Constants for trace, metric, log, and attribute input names."""

    class Trace:
        """Trace input names."""

        CANCEL_TASK = "CancelTask"
        CREATE_TASK_PUSH_NOTIFICATION_CONFIG = "CreateTaskPushNotificationConfig"
        DELETE_TASK_PUSH_NOTIFICATION_CONFIG = "DeleteTaskPushNotificationConfig"
        GET_EXTENDED_AGENT_CARD = "GetExtendedAgentCard"
        GET_TASK = "GetTask"
        GET_TASK_PUSH_NOTIFICATION_CONFIG = "GetTaskPushNotificationConfig"
        LIST_TASK_PUSH_NOTIFICATION_CONFIGS = "ListTaskPushNotificationConfigs"
        LIST_TASKS = "ListTasks"
        SEND_MESSAGE = "SendMessage"
        SEND_PUSH_NOTIFICATION = "SendPushNotification"
        SEND_STREAMING_MESSAGE = "SendStreamingMessage"
        SEND_STREAMING_MESSAGE_END = "SendStreamingMessage-end"
        SEND_STREAMING_MESSAGE_EVENT = "SendStreamingMessage-event"
        SUBSCRIBE_TO_TASK = "SubscribeToTask"
        SUBSCRIBE_TO_TASK_END = "SubscribeToTask-end"
        SUBSCRIBE_TO_TASK_EVENT = "SubscribeToTask-event"
        STEP_PREFIX = "step."
        SUBSTEP_PREFIX = "substep."
        WORKFLOW = "workflow"

    class Metric:
        """Metric input names."""

        AUTHORIZATION_COUNT = "authorization.count"
        AUTHORIZATION_DURATION = "authorization.duration"
        GEN_AI_AGENT_A2A_STREAMING_DURATION = "gen_ai.agent.a2a.streaming.duration"
        GEN_AI_CLIENT_INFERENCE_USAGE_INPUT_TOKENS = "gen_ai.client.inference.usage.input_tokens"
        GEN_AI_CLIENT_INFERENCE_USAGE_OUTPUT_TOKENS = "gen_ai.client.inference.usage.output_tokens"
        GEN_AI_CLIENT_OPERATION_DURATION = "gen_ai.client.operation.duration"
        NEGOTIATION_COUNT = "negotiation.count"
        NEGOTIATION_ROUNDS = "negotiation.rounds"
        NOTIFICATION_COUNT = "notification.count"
        STEP_COUNT = "step.count"
        STEP_DURATION = "step.duration"
        SUBSTEP_COUNT = "substep.count"
        SUBSTEP_DURATION = "substep.duration"
        TASK_COUNT = "task.count"
        TASK_DURATION = "task.duration"
        WORKFLOW_COUNT = "workflow.count"
        WORKFLOW_DURATION = "workflow.duration"

    class Log:
        """Log input names."""

        AGENT_LCM = "agent.lcm"
        MESSAGE = "message"
        STEP = "step"
        SUBSTEP = "substep"
        WORKFLOW = "workflow"

    class Attribute:
        """Attribute input names."""

        AGENT_ROLE = "agent.role"
        AGENT_SKILLS = "agent.skills"
        AGENT_STATE = "agent.state"
        ARTIFACT_APPEND = "artifact.append"
        ARTIFACT_LAST_CHUNK = "artifact.last_chunk"
        ARTIFACT_NAME = "artifact.name"
        AUTHORIZATION_POLICY_OPERATION_TYPE = "authorization.policy.operation.type"
        AUTHORIZATION_RESULT = "authorization.result"
        AUTHORIZATION_STAGE = "authorization.stage"
        BUSINESS_CUSTOMER = "business.customer"
        BUSINESS_DOMAIN = "business.domain"
        CONFIG_ID = "config_id"
        CONTEXT_ID = "context_id"
        ERROR_TYPE = "error.type"
        EXTENSION_NAME = "extension.name"
        EXTENSIONS = "extensions"
        GEN_AI_AGENT_ID = "gen_ai.agent.id"
        GEN_AI_AGENT_NAME = "gen_ai.agent.name"
        GEN_AI_AGENT_VERSION = "gen_ai.agent.version"
        GEN_AI_OPERATION_NAME = "gen_ai.operation.name"
        GEN_AI_PROVIDER_NAME = "gen_ai.provider.name"
        GEN_AI_REQUEST_MODEL = "gen_ai.request.model"
        GEN_AI_RESPONSE_MODEL = "gen_ai.response.model"
        GEN_AI_SYSTEM = "gen_ai.system"
        GEN_AI_TOKEN_MODALITY = "gen_ai.token.modality"
        MESSAGE_ID = "message_id"
        NEGOTIATION_ID = "negotiation.id"
        NEGOTIATION_MAX_ROUNDS = "negotiation.max_rounds"
        NEGOTIATION_PERFORMATIVE = "negotiation.performative"
        NEGOTIATION_RESULT = "negotiation.result"
        NEGOTIATION_ROUND = "negotiation.round"
        NEGOTIATION_TOTAL_ROUNDS = "negotiation.total_rounds"
        NOTIFICATION_RESULT = "notification.result"
        NOTIFICATION_TOPIC = "notification.topic"
        OPERATION_NAME = "operation.name"
        PARTS_NUMBER = "parts.number"
        PROTOCOL_VERSION = "protocol.version"
        PUSH_NOTIFICATION_URL = "push.notification.url"
        PUSH_NOTIFICATION_EVENT_KIND = "push_notification.event_kind"
        REQUEST = "request"
        RESPONSE = "response"
        ROLE = "role"
        STREAMING_EVENT = "streaming-event"
        SUBSTEP_AUTOMATED = "substep.automated"
        SUBSTEP_NAME = "substep.name"
        SUBSTEP_STATUS = "substep.status"
        TASK_OBJECT = "task.object"
        TASK_STATUS = "task.status"
        TASK_STATUS_STATE = "task.status.state"
        TASK_TYPE = "task.type"
        TASK_ID = "task_id"
        TRANSPORT = "transport"
        USAGE_INPUT_TOKENS = "usage.input_tokens"
        USAGE_OUTPUT_TOKENS = "usage.output_tokens"
        WORKFLOW_AUTOMATED = "workflow.automated"
        WORKFLOW_ID = "workflow.id"
        WORKFLOW_NAME = "workflow.name"
        WORKFLOW_SESSION_ID = "workflow.session_id"
        WORKFLOW_STATUS = "workflow.status"
        WORKFLOW_STEP_AUTOMATED = "workflow.step.automated"
        WORKFLOW_STEP_ID = "workflow.step.id"
        WORKFLOW_STEP_NAME = "workflow.step.name"
        WORKFLOW_STEP_OWNER_AGENT = "workflow.step.owner_agent"
        WORKFLOW_STEP_STATUS = "workflow.step.status"
        WORKFLOW_TYPE = "workflow.type"
