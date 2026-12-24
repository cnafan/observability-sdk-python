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

from openan_observability_sdk import LogSeverity, ObservabilitySdk, SignalKind

with ObservabilitySdk.start() as sdk:
    observe = sdk.observe()
    workflow = {
        "workflow.id": "wf-001",
        "workflow.type": "fault-diagnosis",
        "workflow.status": "running",
        "workflow.automated": True,
    }

    with observe.trace("workflow", SignalKind.INTERNAL, workflow) as workflow_span:
        observe.metric(
            "workflow.duration",
            42.0,  # seconds
            {"workflow.type": "fault-diagnosis", "workflow.status": "completed",
             "workflow.automated": True},
            span=workflow_span,
        )
        observe.metric(
            "workflow.count",
            1,
            {"workflow.type": "fault-diagnosis", "workflow.status": "completed",
             "workflow.automated": True},
            span=workflow_span,
        )
        observe.log(
            "workflow",
            LogSeverity.INFO,
            "workflow completed",
            {**workflow, "workflow.status": "completed"},
            span=workflow_span,
        )
        workflow_span.attributes({"workflow.status": "completed"})
        workflow_span.ok()

    agent = {
        "gen_ai.agent.name": "diagnosis-agent",
        "agent.role": "diagnostician",
        "agent.skills": ["alarm-analysis", "fault-localization"],
        "agent.state": "online",
    }
    observe.log("agent.lcm", LogSeverity.INFO, "agent online", agent)

    substep = {
        "gen_ai.agent.name": "diagnosis-agent",
        "substep.name": "retrieve-alarms",
        "substep.status": "active",
        "substep.automated": True,
    }
    with observe.trace("substep.retrieve-alarms", SignalKind.INTERNAL, substep) as substep_span:
        observe.metric(
            "substep.duration",
            0.05,  # seconds
            {"gen_ai.agent.name": "diagnosis-agent", "substep.status": "success"},
            span=substep_span,
        )
        observe.metric(
            "substep.count",
            1,
            {"gen_ai.agent.name": "diagnosis-agent", "substep.status": "success"},
            span=substep_span,
        )
        observe.metric(
            "gen_ai.client.inference.usage.input_tokens",
            120,
            {
                "gen_ai.operation.name": "chat",
                "gen_ai.provider.name": "openai",
                "gen_ai.agent.name": "diagnosis-agent",
                "gen_ai.request.model": "model-1",
                "gen_ai.token.modality": "text",
            },
            span=substep_span,
        )
        observe.metric(
            "gen_ai.client.inference.usage.output_tokens",
            80,
            {
                "gen_ai.operation.name": "chat",
                "gen_ai.provider.name": "openai",
                "gen_ai.agent.name": "diagnosis-agent",
                "gen_ai.request.model": "model-1",
                "gen_ai.token.modality": "text",
            },
            span=substep_span,
        )
        substep["substep.status"] = "success"
        substep_span.attributes({"substep.status": "success"})
        observe.log("substep", LogSeverity.INFO, "substep completed", substep, span=substep_span)
        substep_span.ok()

    if not sdk.flush(timeout=10):
        raise RuntimeError("OTLP flush failed or timed out")
