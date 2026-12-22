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
from pathlib import Path

import yaml

from openan_observability_sdk import SignalNames
from openan_observability_sdk._validation import INVALID_EXTENSION, ValidationFailure
from openan_observability_sdk.definitions import (
    _mapping,
    _signal,
    _string,
    _strings,
    _UniqueKeyLoader,
    load_catalog,
    span_definition,
)


class SignalDefinitionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = load_catalog()

    def test_bundled_versions_and_counts(self):
        self.assertEqual({"a2at": "1.0.0", "agent": "1.0.0", "workflow": "1.0.0"}, dict(self.catalog.versions))
        self.assertEqual(65, len(self.catalog.attributes))
        self.assertEqual(17, len(self.catalog.metrics))
        self.assertEqual(4, len(self.catalog.named_logs))
        self.assertEqual("message", self.catalog.message_log)
        self.assertEqual(16, len(self.catalog.a2a.trace_names))

    def test_signal_names_match_bundled_definitions(self):
        def values(group):
            return {value for name, value in vars(group).items() if not name.startswith("_") and isinstance(value, str)}

        self.assertEqual(65, len(values(SignalNames.Attribute)))
        self.assertEqual(17, len(values(SignalNames.Metric)))
        self.assertEqual(5, len(values(SignalNames.Log)))
        self.assertEqual(values(SignalNames.Attribute), set(self.catalog.attributes))
        self.assertEqual(values(SignalNames.Metric), set(self.catalog.metrics))
        self.assertEqual(
            values(SignalNames.Log), {self.catalog.message_log} | set(self.catalog.named_logs)
        )
        traces = set(self.catalog.a2a.trace_names)
        traces.update(
            definition.name if definition.name is not None else definition.name_prefix
            for definition in self.catalog.traces.values()
        )
        self.assertEqual(values(SignalNames.Trace), traces)
        self.assertEqual(19, len(values(SignalNames.Trace)))

    def test_yaml_matches_java_core_resources_when_available(self):
        java_root = (
            Path(__file__).resolve().parents[2]
            / "observability-sdk-java"
            / "observability-sdk"
            / "src"
            / "main"
            / "resources"
            / "observability"
            / "zh"
        )
        if not java_root.is_dir():
            self.skipTest("Java repository is not present next to the Python repository")
        python_root = Path(__file__).resolve().parents[1] / "src" / "openan_observability_sdk" / "config"
        for filename in ("a2at.yaml", "agent.yaml", "workflow.yaml"):
            with self.subTest(filename=filename):
                self.assertEqual(
                    (java_root / filename).read_bytes(),
                    (python_root / filename).read_bytes(),
                )

    def test_attribute_types_signals_and_new_fields(self):
        attributes = self.catalog.attributes
        self.assertEqual("gen_ai.agent.a2a.operation.name", attributes["operation.name"].name)
        self.assertEqual("SM", attributes["operation.name"].signals)
        self.assertEqual("string_array", attributes["agent.skills"].value_type)
        self.assertEqual("boolean", attributes["workflow.automated"].value_type)
        self.assertEqual("SML", attributes["workflow.automated"].signals)
        self.assertEqual("boolean", attributes["workflow.step.automated"].value_type)
        self.assertEqual("SL", attributes["workflow.step.automated"].signals)
        self.assertEqual("boolean", attributes["substep.automated"].value_type)
        self.assertEqual("SL", attributes["substep.automated"].signals)
        self.assertEqual("gen_ai.agent.a2at.workflow.step.automated", attributes["workflow.step.automated"].name)
        self.assertEqual("S", attributes["task_id"].signals)
        self.assertEqual(
            frozenset({"task-t", "negotiation-t", "notification-t", "authorization-t"}),
            attributes["extension.name"].values,
        )
        self.assertEqual("M", attributes["gen_ai.system"].signals)
        self.assertEqual("gen_ai.agent.a2a.task.status.state", attributes["task.status.state"].name)
        self.assertEqual("gen_ai.agent.a2at.task.status", attributes["task.status"].name)
        self.assertEqual("gen_ai.agent.a2at.notification.result", attributes["notification.result"].name)
        self.assertEqual("gen_ai.agent.a2at.authorization.result", attributes["authorization.result"].name)

    def test_metrics_types_units_and_dimensions(self):
        metrics = self.catalog.metrics
        for key, definition in metrics.items():
            with self.subTest(metric=key):
                self.assertTrue(definition.histogram or definition.required <= definition.allowed)
                self.assertLessEqual(definition.required, definition.allowed)
                if definition.histogram and key.endswith("duration"):
                    self.assertEqual("s", definition.unit)
        self.assertEqual("s", metrics["task.duration"].unit)
        self.assertEqual("s", metrics["authorization.duration"].unit)
        self.assertEqual("s", metrics["gen_ai.client.operation.duration"].unit)
        self.assertEqual("s", metrics["gen_ai.agent.a2a.streaming.duration"].unit)
        self.assertEqual("s", metrics["workflow.duration"].unit)
        self.assertEqual("s", metrics["step.duration"].unit)
        self.assertEqual("s", metrics["substep.duration"].unit)
        self.assertEqual("{round}", metrics["negotiation.rounds"].unit)
        self.assertEqual("", metrics["task.count"].unit)
        self.assertTrue(metrics["task.count"].integer)
        self.assertFalse(metrics["task.count"].histogram)
        self.assertTrue(metrics["task.duration"].histogram)
        self.assertFalse(metrics["task.duration"].integer)
        self.assertTrue(metrics["negotiation.rounds"].histogram)
        self.assertTrue(metrics["negotiation.rounds"].integer)
        self.assertTrue(metrics["gen_ai.client.operation.duration"].a2a)
        self.assertTrue(metrics["gen_ai.agent.a2a.streaming.duration"].a2a)
        self.assertFalse(metrics["task.duration"].a2a)
        self.assertEqual(frozenset({"authorization.stage"}), metrics["authorization.count"].required)
        self.assertEqual(frozenset({"authorization.stage"}), metrics["authorization.duration"].required)
        self.assertNotIn("authorization.preauthorize.count", metrics)
        self.assertNotIn("authorization.execute.count", metrics)
        self.assertEqual(frozenset({"task.type"}), metrics["task.duration"].required)
        self.assertEqual(frozenset({"workflow.type", "workflow.status"}), metrics["workflow.count"].required)
        self.assertEqual(
            frozenset({"gen_ai.operation.name", "gen_ai.provider.name", "gen_ai.token.modality"}),
            metrics["gen_ai.client.inference.usage.input_tokens"].required,
        )

    def test_a2a_special_traces_and_attribute_sets(self):
        a2a = self.catalog.a2a
        self.assertEqual("gen_ai.agent.a2a.", a2a.attribute_prefix)
        self.assertEqual(
            {"SendMessage", "SendStreamingMessage", "SendStreamingMessage-event", "SendStreamingMessage-end",
             "SubscribeToTask-event", "SubscribeToTask-end"},
            {a2a.message, a2a.stream, a2a.stream_event, a2a.stream_error, a2a.subscribe_event, a2a.subscribe_end},
        )
        self.assertEqual(frozenset({"GetExtendedAgentCard", "SendPushNotification"}), a2a.client_only_traces)
        self.assertEqual(frozenset(), a2a.server_only_traces)
        self.assertIn("request", a2a.span.allowed)
        self.assertIn("response", a2a.span.allowed)
        self.assertIn("usage.input_tokens", a2a.span.allowed)
        self.assertIn("push_notification.event_kind", a2a.span.allowed)
        self.assertIn("streaming-event", a2a.stream_event_span.allowed)
        self.assertIn("task.status.state", a2a.stream_event_span.allowed)
        self.assertIn("artifact.append", a2a.stream_event_span.allowed)
        self.assertNotIn("task.type", a2a.stream_event_span.allowed)
        self.assertNotIn("extension.name", a2a.span.allowed)
        self.assertNotIn("extension.name", a2a.stream_event_span.allowed)
        task = self.catalog.spans["task-t"]
        self.assertIn("task.status", task.allowed)
        self.assertIn("task.type", task.required)
        self.assertIn("extension.name", task.required)
        negotiation = self.catalog.spans["negotiation-t"]
        self.assertNotIn("negotiation.max_rounds", negotiation.allowed)
        self.assertIn("negotiation.max_rounds", self.catalog.logs["negotiation-t"].allowed)
        self.assertIn("notification.result", self.catalog.spans["notification-t"].allowed)
        self.assertIn("notification.result", self.catalog.logs["notification-t"].allowed)
        self.assertIn("authorization.result", self.catalog.spans["authorization-t"].allowed)
        self.assertIn("authorization.result", self.catalog.logs["authorization-t"].allowed)
        self.assertNotIn("notification.result", task.allowed)
        self.assertNotIn("task.status", self.catalog.spans["authorization-t"].allowed)

    def test_named_traces_and_logs(self):
        self.assertIsNotNone(self.catalog.named_trace("workflow"))
        self.assertIsNotNone(self.catalog.named_trace("step.collect"))
        self.assertIsNotNone(self.catalog.named_trace("substep.analyze"))
        self.assertIsNone(self.catalog.named_trace("step."))
        self.assertIsNone(self.catalog.named_trace("substep."))
        self.assertEqual(
            frozenset({"workflow.id", "workflow.type", "workflow.status"}),
            self.catalog.named_trace("workflow").required,
        )
        self.assertIn("workflow.automated", self.catalog.named_trace("workflow").allowed)
        self.assertIn("workflow.step.automated", self.catalog.named_trace("step.x").allowed)
        self.assertIn("substep.automated", self.catalog.named_trace("substep.x").allowed)
        for name in ("agent.lcm", "substep", "workflow", "step"):
            self.assertIsNotNone(self.catalog.named_log(name), name)
        self.assertIsNone(self.catalog.named_log("agent"))
        self.assertIn("agent.skills", self.catalog.named_log("agent.lcm").allowed)
        self.assertIn("agent.state", self.catalog.named_log("agent.lcm").required)

    def test_span_definition_extension_rules(self):
        task = self.catalog.spans["task-t"]
        a2a = self.catalog.a2a
        base_event = a2a.stream_event_span
        for name in (a2a.stream_event,):
            definition = span_definition(name, task, self.catalog)
            self.assertEqual(task.extension, definition.extension)
            self.assertEqual(base_event.allowed | frozenset({"extension.name"}), definition.allowed)
            self.assertEqual(frozenset({"extension.name"}), definition.required)
        for name in (a2a.stream_error, "SendPushNotification"):
            definition = span_definition(name, task, self.catalog)
            self.assertEqual(a2a.span.allowed | frozenset({"extension.name"}), definition.allowed)
            self.assertEqual(frozenset({"extension.name"}), definition.required)
        for name in (a2a.message, a2a.stream):
            definition = span_definition(name, task, self.catalog)
            self.assertEqual(a2a.span.allowed | task.allowed, definition.allowed)
            self.assertEqual(task.required, definition.required)
        for name in (a2a.subscribe_event, a2a.subscribe_end, "GetTask", "CancelTask"):
            with self.assertRaises(ValidationFailure) as caught:
                span_definition(name, task, self.catalog)
            self.assertEqual(INVALID_EXTENSION, caught.exception.reason)
        self.assertIs(a2a.span, span_definition("GetTask", None, self.catalog))
        self.assertIs(base_event, span_definition(a2a.stream_event, None, self.catalog))
        self.assertIs(base_event, span_definition(a2a.subscribe_event, None, self.catalog))
        self.assertIs(a2a.span, span_definition(a2a.subscribe_end, None, self.catalog))

    def test_yaml_duplicate_and_missing_validation_helpers(self):
        with self.assertRaises(RuntimeError):
            yaml.load("a: 1\na: 2\n", Loader=_UniqueKeyLoader)
        self.assertEqual({"a": 1}, yaml.load("a: 1\n", Loader=_UniqueKeyLoader))
        with self.assertRaises(RuntimeError):
            _mapping(None, "x")
        with self.assertRaises(RuntimeError):
            _mapping({"a": 1, 2: "b"}, "x")
        with self.assertRaises(RuntimeError):
            _string("  ", "x")
        with self.assertRaises(RuntimeError):
            _strings(["a", "a"], "x")
        with self.assertRaises(RuntimeError):
            _strings([1], "x")
        with self.assertRaises(RuntimeError):
            _signal({"allowed": ["a"]}, "x")
        with self.assertRaises(RuntimeError):
            _signal({"required": ["a"]}, "x")
        with self.assertRaises(RuntimeError):
            _signal({"allowed": ["a"], "required": "not-a-list"}, "x")


if __name__ == "__main__":
    unittest.main()
