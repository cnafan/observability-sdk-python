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

from opentelemetry.context import get_current, get_value
from opentelemetry.sdk.trace import SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind

from openan_observability_sdk import A2AStreamCancellation

CANCEL_KEY = "openan.a2a.stream.cancel"
EXTENSION_KEY = "openan.a2a.stream.extension"


class A2AStreamCancellationTest(unittest.TestCase):
    def setUp(self):
        self.exporter = InMemorySpanExporter()
        self.processor = A2AStreamCancellation()
        self.provider = TracerProvider()
        self.provider.add_span_processor(self.processor)
        self.provider.add_span_processor(SimpleSpanProcessor(self.exporter))
        self.tracer = self.provider.get_tracer("official")

    def tearDown(self):
        self.provider.shutdown()

    def test_processor_interface(self):
        self.assertIsInstance(self.processor, SpanProcessor)
        self.assertTrue(self.processor.force_flush())
        self.assertIsNone(self.processor.on_end(None))
        self.assertIsNone(self.processor.shutdown())

    def test_make_current_marks_only_server_stream_end(self):
        with A2AStreamCancellation.make_current("Task-T"):
            self.assertIs(True, get_value(CANCEL_KEY, get_current()))
            self.assertEqual("task-t", get_value(EXTENSION_KEY, get_current()))
            self.tracer.start_span("SendStreamingMessage-end", kind=SpanKind.SERVER).end()
            self.tracer.start_span("unrelated", kind=SpanKind.SERVER).end()
            self.tracer.start_span("SendStreamingMessage-end", kind=SpanKind.CLIENT).end()
            self.tracer.start_span("SendStreamingMessage", kind=SpanKind.SERVER).end()
        self.assertIsNone(get_value(CANCEL_KEY, get_current()))
        self.assertIsNone(get_value(EXTENSION_KEY, get_current()))
        spans = self.exporter.get_finished_spans()
        self.assertEqual(4, len(spans))
        cancelled = spans[0]
        self.assertEqual("SendStreamingMessage-end", cancelled.name)
        self.assertEqual("SendStreamingMessage", cancelled.attributes["gen_ai.agent.a2a.operation.name"])
        self.assertIs(True, cancelled.attributes["a2a.stream.cancelled"])
        self.assertEqual("task-t", cancelled.attributes["gen_ai.agent.a2at.extension.name"])
        for span in spans[1:]:
            self.assertNotIn("a2a.stream.cancelled", span.attributes)
            self.assertNotIn("gen_ai.agent.a2a.operation.name", span.attributes)
            self.assertNotIn("gen_ai.agent.a2at.extension.name", span.attributes)

    def test_unknown_and_missing_extension(self):
        with A2AStreamCancellation.make_current("unknown"):
            self.assertIs(True, get_value(CANCEL_KEY, get_current()))
            self.assertIsNone(get_value(EXTENSION_KEY, get_current()))
            self.tracer.start_span("SendStreamingMessage-end", kind=SpanKind.SERVER).end()
        with A2AStreamCancellation.make_current():
            self.tracer.start_span("SendStreamingMessage-end", kind=SpanKind.SERVER).end()
        with A2AStreamCancellation.make_current(""):
            self.tracer.start_span("SendStreamingMessage-end", kind=SpanKind.SERVER).end()
        with A2AStreamCancellation.make_current(123):
            self.tracer.start_span("SendStreamingMessage-end", kind=SpanKind.SERVER).end()
        spans = self.exporter.get_finished_spans()
        self.assertEqual(4, len(spans))
        for span in spans:
            self.assertIs(True, span.attributes["a2a.stream.cancelled"])
            self.assertNotIn("gen_ai.agent.a2at.extension.name", span.attributes)

    def test_nested_contexts_restore_extension(self):
        with A2AStreamCancellation.make_current("Task-T"):
            with A2AStreamCancellation.make_current("Notification-T"):
                self.assertEqual("notification-t", get_value(EXTENSION_KEY, get_current()))
                self.tracer.start_span("SendStreamingMessage-end", kind=SpanKind.SERVER).end()
            self.assertEqual("task-t", get_value(EXTENSION_KEY, get_current()))
            self.tracer.start_span("SendStreamingMessage-end", kind=SpanKind.SERVER).end()
        self.assertIsNone(get_value(CANCEL_KEY, get_current()))
        spans = self.exporter.get_finished_spans()
        self.assertEqual("notification-t", spans[0].attributes["gen_ai.agent.a2at.extension.name"])
        self.assertEqual("task-t", spans[1].attributes["gen_ai.agent.a2at.extension.name"])

    def test_no_cancellation_outside_context(self):
        self.tracer.start_span("SendStreamingMessage-end", kind=SpanKind.SERVER).end()
        span = self.exporter.get_finished_spans()[0]
        self.assertEqual({}, dict(span.attributes))

    def test_make_current_works_with_explicit_parent_context(self):
        with A2AStreamCancellation.make_current("Authorization-T"):
            context = get_current()
        span = self.tracer.start_span("SendStreamingMessage-end", context=context, kind=SpanKind.SERVER)
        span.end()
        recorded = self.exporter.get_finished_spans()[0]
        self.assertIs(True, recorded.attributes["a2a.stream.cancelled"])
        self.assertEqual("authorization-t", recorded.attributes["gen_ai.agent.a2at.extension.name"])


if __name__ == "__main__":
    unittest.main()
