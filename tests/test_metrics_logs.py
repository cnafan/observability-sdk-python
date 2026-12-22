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

import math
import time
import unittest
from datetime import datetime, timezone
from threading import Event

from opentelemetry.context import get_current
from opentelemetry.sdk.metrics import MeterProvider, TraceBasedExemplarFilter
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from support import MemoryTelemetry

from openan_observability_sdk import LogSeverity, SignalKind
from openan_observability_sdk.definitions import load_catalog
from openan_observability_sdk.observability import Observability

TASK = {"extension.name": "task-t", "task.type": "diagnosis"}


def dimension_value(dimension: str):
    return {
        "operation.name": "SendMessage",
        "gen_ai.system": "a2a",
        "error.type": "timeout",
        "negotiation.result": "accept",
        "workflow.status": "completed",
        "workflow.automated": True,
        "workflow.step.status": "done",
        "gen_ai.agent.name": "diagnosis-agent",
        "substep.status": "success",
        "gen_ai.operation.name": "chat",
        "gen_ai.provider.name": "openai",
        "gen_ai.token.modality": "text",
        "gen_ai.request.model": "model-1",
        "task.type": "diagnosis",
        "task.object": "object",
        "task.status": "completed",
        "notification.topic": "topic",
        "notification.result": "sent",
        "authorization.stage": "execute",
        "authorization.policy.operation.type": "create",
        "authorization.result": "allowed",
        "negotiation.id": "n1",
        "workflow.type": "fault-diagnosis",
    }.get(dimension, "test")


class MetricSignalTest(unittest.TestCase):
    def test_all_configured_metrics_use_units_types_and_dimensions(self):
        catalog = load_catalog()
        with MemoryTelemetry(catalog=catalog) as telemetry:
            for name, definition in catalog.metrics.items():
                attributes = {dimension: dimension_value(dimension) for dimension in definition.allowed}
                telemetry.observe.metric(name, 2, attributes)
            metrics = telemetry.metrics()
            self.assertEqual(len(catalog.metrics), len(metrics))
            for name, definition in catalog.metrics.items():
                with self.subTest(metric=name):
                    metric = metrics[definition.name]
                    self.assertEqual(definition.unit, metric.unit)
                    if definition.histogram:
                        point = metric.data.data_points[0]
                        self.assertEqual(2.0, point.sum)
                        self.assertEqual(1, point.count)
                    else:
                        point = metric.data.data_points[0]
                        self.assertEqual(2, point.value)
                        self.assertTrue(metric.data.is_monotonic)
                    self.assertEqual(len(definition.allowed), len(point.attributes))

    def test_invalid_values_and_dimensions_are_rejected(self):
        with MemoryTelemetry() as telemetry:
            observe = telemetry.observe
            observe.metric("unknown", 1, {})
            observe.metric("task.duration", 1, {"task.object": "x"})
            observe.metric("task.duration", -1, {"task.type": "t"})
            observe.metric("task.duration", float("nan"), {"task.type": "t"})
            observe.metric("task.duration", float("inf"), {"task.type": "t"})
            observe.metric("task.duration", -1e-400, {"task.type": "t"})
            observe.metric("task.duration", True, {"task.type": "t"})
            observe.metric("task.count", -1, {"task.type": "t"})
            observe.metric("task.count", 1.5, {"task.type": "t"})
            observe.metric("negotiation.rounds", 1.5, {})
            observe.metric("task.count", 1, {})
            observe.metric("task.count", 1, {"task.type": " "})
            observe.metric("task.count", 1, {"task.type": 12})
            observe.metric("task.count", 1, {"task.type": "t", "notification.result": "sent"})
            observe.metric("task.count", 1, {"task.type": "t", "extension.name": "task-t"})
            observe.metric("authorization.count", 1, {"authorization.result": "allowed"})
            observe.metric("authorization.duration", 1, {"authorization.policy.operation.type": "create"})
            observe.metric("authorization.preauthorize.count", 1, {"authorization.stage": "preauthorize"})
            observe.metric("authorization.execute.count", 1, {"authorization.stage": "execute"})
            observe.metric("gen_ai.client.operation.duration", 1, {})
            observe.metric("gen_ai.client.operation.duration", 1, {"operation.name": "SendMessage",
                                                                   "gen_ai.system": "wrong"})
            observe.metric("gen_ai.client.operation.duration", 1, {"operation.name": "SendMessage",
                                                                   "task_id": "wrong"})
            observe.metric("gen_ai.agent.a2at.gen_ai.client.operation.duration", 1,
                           {"operation.name": "SendMessage"})
            observe.metric("gen_ai.agent.a2at.gen_ai.agent.a2a.streaming.duration", 1,
                           {"operation.name": "SendMessage"})
            observe.metric("task.count", 2**63, {"task.type": "t"})
            observe.metric("task.count", 1, "not-a-mapping")
            self.assertEqual({}, telemetry.metrics())

    def test_a2a_metrics_force_system_dimension_and_accept_aliases(self):
        with MemoryTelemetry() as telemetry:
            observe = telemetry.observe
            operation = "gen_ai.client.operation.duration"
            streaming = "gen_ai.agent.a2a.streaming.duration"
            observe.metric(operation, 0.125, {"operation.name": "SendMessage"})
            observe.metric(streaming, 0.5, {
                "gen_ai.agent.a2a.operation.name": "SendStreamingMessage",
                "error.type": "timeout", "gen_ai.system": "a2a",
            })
            observe.metric(operation, 100, {})
            observe.metric(operation, 100, {"operation.name": "SendMessage", "gen_ai.system": "wrong"})
            observe.metric(operation, 100, {"operation.name": "SendMessage", "task_id": "wrong"})
            metrics = telemetry.metrics()
            self.assertEqual({operation, streaming}, set(metrics))
            for name, expected_sum, operation_name in [
                (operation, 0.125, "SendMessage"), (streaming, 0.5, "SendStreamingMessage")
            ]:
                metric = metrics[name]
                self.assertEqual("s", metric.unit)
                points = metric.data.data_points
                self.assertEqual(1, len(points))
                self.assertEqual(expected_sum, points[0].sum)
                attributes = dict(points[0].attributes)
                self.assertEqual("a2a", attributes["gen_ai.system"])
                self.assertEqual(operation_name, attributes["gen_ai.agent.a2a.operation.name"])
                if name == streaming:
                    self.assertEqual("timeout", attributes["error.type"])
                    self.assertEqual(3, len(attributes))
                else:
                    self.assertEqual(2, len(attributes))

            observe.metric("gen_ai.agent.a2at.task.duration", 2.5, {"task.type": "diagnosis"})
            observe.metric("task.duration", 3.5, {"task.type": "diagnosis"})
            points = telemetry.metrics()["gen_ai.agent.a2at.task.duration"].data.data_points
            self.assertEqual(1, len(points))
            self.assertEqual(2, points[0].count)
            self.assertEqual(6.0, points[0].sum)

    def test_exemplars_use_explicit_span_context(self):
        catalog = load_catalog()
        reader = InMemoryMetricReader()
        meter_provider = MeterProvider(metric_readers=[reader], exemplar_filter=TraceBasedExemplarFilter())
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import SimpleSpanProcessor
        from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

        span_exporter = InMemorySpanExporter()
        tracer_provider = TracerProvider()
        tracer_provider.add_span_processor(SimpleSpanProcessor(span_exporter))
        from opentelemetry.sdk._logs import LoggerProvider
        from opentelemetry.sdk._logs.export import InMemoryLogRecordExporter, SimpleLogRecordProcessor

        logger_provider = LoggerProvider()
        logger_provider.add_log_record_processor(SimpleLogRecordProcessor(InMemoryLogRecordExporter()))
        enabled = Event()
        enabled.set()
        observe = Observability(
            tracer_provider.get_tracer("test"), meter_provider.get_meter("test"),
            logger_provider.get_logger("test"), catalog, enabled,
        )
        try:
            span = observe.trace("SendMessage", SignalKind.CLIENT, TASK)
            observe.metric("task.duration", 0.042, {"task.type": "diagnosis"}, span=span)
            span.end()
            metric = next(
                metric
                for resource_metrics in reader.get_metrics_data().resource_metrics
                for scope_metrics in resource_metrics.scope_metrics
                for metric in scope_metrics.metrics
                if metric.name == "gen_ai.agent.a2at.task.duration"
            )
            point = metric.data.data_points[0]
            self.assertEqual(1, len(point.exemplars))
            self.assertEqual(span.span_context.trace_id, point.exemplars[0].trace_id)
            self.assertEqual(span.span_context.span_id, point.exemplars[0].span_id)
        finally:
            for provider in (tracer_provider, meter_provider, logger_provider):
                provider.shutdown()


class StructuredLogTest(unittest.TestCase):
    def test_all_named_logs_and_required_fields(self):
        with MemoryTelemetry() as telemetry:
            observe = telemetry.observe
            observe.log("agent.lcm", LogSeverity.INFO, "agent online", {
                "gen_ai.agent.name": "diagnosis-agent", "agent.role": "diagnosis",
                "agent.skills": ["retrieve", "reason"], "agent.state": "online",
            })
            observe.log("substep", LogSeverity.INFO, "substep started", {
                "gen_ai.agent.name": "diagnosis-agent", "substep.name": "retrieve-alarms",
                "substep.status": "active", "workflow.step.name": "diagnosis", "workflow.step.id": "step-1",
            })
            observe.log("workflow", LogSeverity.INFO, "workflow started", {
                "workflow.id": "wf-1", "workflow.type": "fault-diagnosis", "workflow.status": "running",
                "business.domain": "transport", "business.customer": "customer-1",
            })
            observe.log("step", LogSeverity.INFO, "step started", {
                "workflow.step.name": "collect-alarm", "workflow.step.id": "step-1",
                "workflow.step.status": "active", "workflow.step.owner_agent": "alarm-agent",
            })
            observe.log("message", LogSeverity.INFO, "body", TASK)
            observe.log("agent", LogSeverity.INFO, "invalid name", {
                "gen_ai.agent.name": "a", "agent.state": "online",
            })
            observe.log("agent.lcm", LogSeverity.INFO, "invalid", {
                "gen_ai.agent.name": "a", "agent.state": "online", "workflow.id": "wf-1",
            })
            observe.log("agent.lcm", LogSeverity.INFO, "invalid", {
                "gen_ai.agent.name": "a", "agent.state": "online", "agent.skills": [],
            })
            observe.log("message", LogSeverity.INFO, "invalid", {"task.type": "x"})
            observe.log("message", LogSeverity.INFO, "invalid", {"extension.name": "task-t"})
            observe.log("message", LogSeverity.INFO, "invalid", {"extension.name": "unknown"})
            observe.log("workflow", LogSeverity.INFO, "invalid", {"workflow.id": "wf", "workflow.type": "t",
                                                                  "workflow.status": "running",
                                                                  "agent.state": "online"})
            logs = telemetry.logs()
            self.assertEqual(5, len(logs))
            self.assertEqual("agent.lcm", logs[0].event_name)
            self.assertEqual(["retrieve", "reason"], list(logs[0].attributes["gen_ai.agent.a2at.agent.skills"]))
            self.assertEqual("online", logs[0].attributes["gen_ai.agent.a2at.agent.state"])
            self.assertEqual("substep", logs[1].event_name)
            self.assertEqual("workflow", logs[2].event_name)
            self.assertEqual("transport", logs[2].attributes["gen_ai.agent.a2at.business.domain"])
            self.assertEqual("step", logs[3].event_name)
            self.assertEqual("message", logs[4].event_name)
            for log in logs:
                self.assertEqual("INFO", log.severity_text)
                self.assertIsNotNone(log.timestamp)

    def test_structured_log_association_redaction_and_limits(self):
        with MemoryTelemetry(redact=True) as telemetry:
            observe = telemetry.observe
            span = observe.trace("SendMessage", SignalKind.CLIENT, TASK)
            payload = '{"token":"private-value","message":"' + "x" * 17000 + '"}'
            observe.log("message", LogSeverity.WARN, payload, TASK, span=span)
            observe.log("workflow", LogSeverity.INFO, "password=secret " + "z" * 3000, {
                "workflow.id": "wf", "workflow.type": "t", "workflow.status": "running",
            })
            with span.make_current():
                observe.log("message", LogSeverity.INFO, "token=abc", TASK)
            explicit_context = span.context
            observe.log("message", LogSeverity.INFO, "token=abc", TASK, context=explicit_context)
            observe.log("message", LogSeverity.INFO, "token=abc", TASK, span=span, context=explicit_context)
            span.end()
            logs = telemetry.logs()
            self.assertEqual(4, len(logs))
            first = logs[0]
            self.assertEqual("message", first.event_name)
            self.assertEqual(span.span_context.trace_id, first.trace_id)
            self.assertEqual(span.span_context.span_id, first.span_id)
            self.assertEqual(16384, len(first.body))
            self.assertIn('"token":"[REDACTED]"', first.body)
            self.assertNotIn("private-value", first.body)
            self.assertEqual(2048, len(logs[1].body))
            self.assertTrue(logs[1].body.startswith("password=[REDACTED]"))
            self.assertNotIn("secret", logs[1].body)
            self.assertEqual("token=[REDACTED]", logs[2].body)
            self.assertEqual("token=[REDACTED]", logs[3].body)
            self.assertEqual(span.span_context.span_id, logs[2].span_id)

        with MemoryTelemetry(capture=False) as telemetry:
            observe = telemetry.observe
            span = observe.trace("SendMessage", SignalKind.CLIENT, TASK)
            observe.log("message", LogSeverity.INFO, "message-secret", TASK, span=span)
            observe.log("workflow", LogSeverity.INFO, "workflow-body", {
                "workflow.id": "wf", "workflow.type": "t", "workflow.status": "running",
            })
            span.end()
            logs = telemetry.logs()
            self.assertEqual("[REDACTED]", logs[0].body)
            self.assertEqual("workflow-body", logs[1].body)
            self.assertEqual("task-t", logs[0].attributes["gen_ai.agent.a2at.extension.name"])

    def test_structured_log_validation_and_context_fallback(self):
        with MemoryTelemetry() as telemetry:
            observe = telemetry.observe
            observe.log("message", LogSeverity.INFO, "body", TASK)
            record = telemetry.logs()[0]
            self.assertEqual(0, record.trace_id)
            self.assertEqual(0, record.span_id)
            span = observe.trace("SendMessage", SignalKind.CLIENT, TASK)
            before = time.time_ns()
            observe.log("message", "debug", "body", TASK, span=span)
            observe.log("message", LogSeverity.INFO, "body", TASK, context=get_current())
            after = time.time_ns()
            span.end()
            logs = telemetry.logs()
            self.assertEqual("DEBUG", logs[1].severity_text)
            self.assertTrue(before <= logs[1].timestamp <= after)
            self.assertTrue(before <= logs[2].timestamp <= after)
            self.assertEqual(span.span_context.span_id, logs[1].span_id)
            self.assertEqual(0, logs[2].span_id)


class GeneralLogTest(unittest.TestCase):
    def test_timestamp_event_name_exception_and_severity(self):
        with MemoryTelemetry(redact=True) as telemetry:
            observe = telemetry.observe
            when = datetime(2026, 11, 24, 1, 2, 3, tzinfo=timezone.utc)
            observe.log_record(
                LogSeverity.ERROR, "password=secret-body", {"logger.name": "a2a-t-server"},
                event_name="task.completed", timestamp=when,
                exception=ValueError("password=secret-exception"),
            )
            record = telemetry.logs()[0]
            self.assertEqual("task.completed", record.event_name)
            self.assertEqual("password=[REDACTED]", record.body)
            self.assertEqual("ERROR", record.severity_text)
            self.assertEqual(int(when.timestamp()) * 1_000_000_000, record.timestamp)
            self.assertEqual("a2a-t-server", record.attributes["logger.name"])
            self.assertEqual("builtins.ValueError", record.attributes["exception.type"])
            self.assertIn("builtins.ValueError", record.attributes["exception.message"])
            self.assertNotIn("secret-exception", record.attributes["exception.message"])
            self.assertNotIn("exception.stacktrace", record.attributes)
            self.assertEqual({"logger.name", "exception.type", "exception.message"}, set(record.attributes))

            observe.log_record(LogSeverity.INFO, "general", {}, timestamp=1_700_000_000_000_000_000)
            self.assertEqual(1_700_000_000_000_000_000, telemetry.logs()[1].timestamp)
            self.assertIsNone(telemetry.logs()[1].event_name)

            naive = datetime(2026, 11, 24, 1, 2, 3)
            observe.log_record(LogSeverity.INFO, "general", {}, timestamp=naive, event_name="  ")
            self.assertEqual(int(when.timestamp()) * 1_000_000_000, telemetry.logs()[2].timestamp)
            self.assertIsNone(telemetry.logs()[2].event_name)

            observe.log_record(LogSeverity.TRACE, "trace")
            observe.log_record(LogSeverity.DEBUG, "debug")
            observe.log_record(LogSeverity.INFO, "info")
            observe.log_record(LogSeverity.WARN, "warn")
            observe.log_record(LogSeverity.FATAL, "fatal")
            severities = [log.severity_text for log in telemetry.logs()[3:]]
            self.assertEqual(["TRACE", "DEBUG", "INFO", "WARN", "FATAL"], severities)

    def test_redaction_is_disabled_by_default_and_payload_policy_does_not_apply(self):
        with MemoryTelemetry(capture=False) as telemetry:
            observe = telemetry.observe
            observe.log_record(LogSeverity.INFO, "password=synthetic-password", {
                "api_key": "synthetic-key", "message": "token=synthetic-token",
            })
            record = telemetry.logs()[0]
            self.assertEqual("password=synthetic-password", record.body)
            self.assertEqual("synthetic-key", record.attributes["api_key"])
            self.assertEqual("token=synthetic-token", record.attributes["message"])

    def test_general_log_attribute_types_and_validation(self):
        with MemoryTelemetry(redact=True) as telemetry:
            observe = telemetry.observe
            observe.log_record(LogSeverity.INFO, "safe", {
                "flag": True, "count": 42, "ratio": 0.5, "items": ["a", "b"],
                "authorization": "Bearer synthetic-auth", "api_key": "synthetic-key",
                "db.password": "synthetic-pass", "message": "token=synthetic-token",
                "authorization.header": ["Bearer synthetic-auth"],
            })
            record = telemetry.logs()[0]
            self.assertIs(True, record.attributes["flag"])
            self.assertEqual(42, record.attributes["count"])
            self.assertEqual(0.5, record.attributes["ratio"])
            self.assertEqual(["a", "b"], list(record.attributes["items"]))
            for key in ("authorization", "api_key", "db.password", "authorization.header"):
                self.assertEqual("[REDACTED]", record.attributes[key])
            self.assertEqual("token=[REDACTED]", record.attributes["message"])

            rejected = [
                {"": "value"}, {"   ": "value"}, {"key": None}, {None: "value"},
                {"nan": math.nan}, {"inf": math.inf}, {"neg_inf": -math.inf},
                {"big": 2**63}, {"small": -(2**63) - 1}, {"items": ["ok", 1]},
                {"items": ["ok", None]}, {"custom": object()}, {"nested": {"a": 1}},
            ]
            for attributes in rejected:
                with self.subTest(attributes=attributes):
                    observe.log_record(LogSeverity.INFO, "body", attributes)
            self.assertEqual(1, len(telemetry.logs()))
            observe.log_record(LogSeverity.INFO, "body", None)
            self.assertEqual(2, len(telemetry.logs()))
            observe.log_record(LogSeverity.INFO, "body", {"low": -(2**63), "high": 2**63 - 1})
            self.assertEqual(3, len(telemetry.logs()))

    def test_invalid_general_log_arguments_are_rejected(self):
        with MemoryTelemetry() as telemetry:
            observe = telemetry.observe
            observe.log_record(LogSeverity.INFO, "body", {}, timestamp=-1)
            observe.log_record(LogSeverity.INFO, "body", {}, timestamp=True)
            observe.log_record(LogSeverity.INFO, "body", {}, timestamp="now")
            observe.log_record(LogSeverity.INFO, "body", {}, timestamp=datetime(1960, 1, 1, tzinfo=timezone.utc))
            observe.log_record(LogSeverity.INFO, "body", {}, event_name=123)
            observe.log_record(LogSeverity.INFO, "body", {}, exception="not-an-exception")
            observe.log_record(LogSeverity.INFO, "body", {}, context="not-a-context")
            observe.log_record("bogus", "body", {})
            self.assertEqual([], telemetry.logs())
            observe.log_record(LogSeverity.INFO, "body", {}, timestamp=datetime.now(timezone.utc))
            self.assertEqual(1, len(telemetry.logs()))

    def test_general_log_current_timestamp_is_assigned(self):
        with MemoryTelemetry() as telemetry:
            before = time.time_ns()
            telemetry.observe.log_record(LogSeverity.INFO, "general", {})
            after = time.time_ns() + 1_000_000
            record = telemetry.logs()[0]
            self.assertIsNotNone(record.timestamp)
            self.assertTrue(before <= record.timestamp <= after)

    def test_span_error_uses_same_exception_semantics_without_capture_policy(self):
        with MemoryTelemetry(capture=False, redact=False) as telemetry:
            observe = telemetry.observe
            span = observe.trace("SendMessage", SignalKind.CLIENT, TASK)
            span.error(ValueError("raw-message"))
            span.end()
            event = telemetry.spans()[0].events[0]
            self.assertEqual("exception", event.name)
            self.assertEqual("builtins.ValueError", event.attributes["exception.type"])
            self.assertEqual("raw-message", event.attributes["exception.message"])


if __name__ == "__main__":
    unittest.main()
