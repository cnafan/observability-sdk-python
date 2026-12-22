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

import threading
import unittest

from opentelemetry import baggage
from opentelemetry.context import attach, detach, get_current
from opentelemetry.trace import get_current_span
from support import MemoryTelemetry

from openan_observability_sdk import SignalKind, TaskTraceContext, TraceContextPropagation

TRACEPARENT = "00-0123456789abcdef0123456789abcdef-0123456789abcdef-01"


class _CustomGetter:
    def __init__(self):
        self.keys_called = False

    def get(self, carrier, key):
        return carrier.get("X-" + key)

    def keys(self, carrier):
        self.keys_called = True
        return ["X-traceparent", "X-tracestate"]


class TraceContextPropagationTest(unittest.TestCase):
    def test_inject_extract_and_extract_to_current(self):
        with MemoryTelemetry() as telemetry:
            observe = telemetry.observe
            client = observe.trace("SendMessage", SignalKind.CLIENT, {})
            carrier: dict[str, str] = {}
            with client.make_current():
                self.assertIs(carrier, TraceContextPropagation.inject(carrier))
                captured = TraceContextPropagation.capture()
            self.assertIn("traceparent", carrier)
            self.assertNotIn("tracestate", carrier)

            extracted = TraceContextPropagation.extract(carrier)
            remote = get_current_span(extracted).get_span_context()
            self.assertTrue(remote.is_remote)
            self.assertEqual(client.span_context.trace_id, remote.trace_id)
            self.assertEqual(client.span_context.span_id, remote.span_id)

            with TraceContextPropagation.extract_to_current(carrier) as context:
                self.assertEqual(remote.trace_id, get_current_span().get_span_context().trace_id)
                server = observe.trace("SendMessage", SignalKind.SERVER, {})
                server.end()
                self.assertEqual(remote.trace_id, get_current_span(context).get_span_context().trace_id)
            self.assertFalse(get_current_span().get_span_context().is_valid)
            client.end()
            spans = telemetry.spans()
            self.assertEqual(spans[1].context.span_id, spans[0].parent.span_id)

            explicit: dict[str, str] = {}
            TraceContextPropagation.inject(explicit, captured)
            self.assertEqual(carrier["traceparent"], explicit["traceparent"])
            empty: dict[str, str] = {}
            TraceContextPropagation.inject(empty)
            self.assertEqual({}, empty)

    def test_extract_uses_root_and_does_not_propagate_baggage(self):
        with MemoryTelemetry() as telemetry:
            observe = telemetry.observe
            client = observe.trace("SendMessage", SignalKind.CLIENT, {})
            carrier: dict[str, str] = {}
            with client.make_current():
                TraceContextPropagation.inject(carrier)
            unrelated = observe.trace("SendMessage", SignalKind.SERVER, {})
            with unrelated.make_current():
                extracted = TraceContextPropagation.extract(carrier)
                remote = get_current_span(extracted).get_span_context()
                self.assertEqual(client.span_context.trace_id, remote.trace_id)
                self.assertTrue(remote.is_remote)

                def callback():
                    self.assertEqual(remote.trace_id, get_current_span().get_span_context().trace_id)
                    observe.trace("SendMessage", SignalKind.SERVER, {}).end()
                    return "result"

                self.assertEqual("result", TraceContextPropagation.run_with_extracted(carrier, callback))
                self.assertEqual(
                    unrelated.span_context.span_id,
                    get_current_span().get_span_context().span_id,
                )
            client.end()
            unrelated.end()
            spans = telemetry.spans()
            self.assertEqual(client.span_context.trace_id, spans[0].context.trace_id)
            self.assertEqual(client.span_context.span_id, spans[0].parent.span_id)

            token = attach(baggage.set_baggage("task", "secret"))
            try:
                with client.make_current():
                    carrier_with_baggage: dict[str, str] = {}
                    TraceContextPropagation.inject(carrier_with_baggage)
                self.assertNotIn("baggage", carrier_with_baggage)
            finally:
                detach(token)
            extracted = TraceContextPropagation.extract({
                "traceparent": TRACEPARENT, "baggage": "task=secret",
            })
            self.assertIsNone(baggage.get_baggage("task", extracted))
            self.assertIsNone(baggage.get_baggage("task", get_current()))

    def test_custom_getters_callables_and_context_base(self):
        carrier = {"X-traceparent": TRACEPARENT}
        getter = _CustomGetter()
        extracted = TraceContextPropagation.extract(carrier, getter)
        remote = get_current_span(extracted).get_span_context()
        self.assertTrue(remote.is_valid)
        callable_context = TraceContextPropagation.extract(carrier, lambda c, k: c.get("X-" + k))
        self.assertEqual(remote.span_id, get_current_span(callable_context).get_span_context().span_id)
        with TraceContextPropagation.extract_to_current(carrier, getter):
            self.assertTrue(get_current_span().get_span_context().is_valid)
        self.assertFalse(get_current_span().get_span_context().is_valid)
        with self.assertRaises(ValueError):
            TraceContextPropagation.extract(carrier, object())
        with self.assertRaises(ValueError):
            TraceContextPropagation.extract(None)
        with self.assertRaises(ValueError):
            TraceContextPropagation.inject(None)
        with self.assertRaises(ValueError):
            TraceContextPropagation.run_with_extracted(carrier, "not-callable")
        with self.assertRaises(ValueError):
            TraceContextPropagation.wrap(None, lambda: None)
        with self.assertRaises(ValueError):
            TraceContextPropagation.wrap(get_current(), None)

    def test_custom_setters_accept_objects_and_callables(self):
        carrier = {"X-traceparent": TRACEPARENT}
        context = TraceContextPropagation.extract(carrier, lambda c, k: c.get("X-" + k))
        written: dict[str, str] = {}

        class Setter:
            def set(self, target, key, value):
                target["X-" + key] = value

        self.assertIs(written, TraceContextPropagation.inject(written, context, setter=Setter()))
        self.assertEqual(TRACEPARENT, written["X-traceparent"])
        callable_written: dict[str, str] = {}
        TraceContextPropagation.inject(
            callable_written,
            context,
            setter=lambda target, key, value: target.__setitem__("X-" + key, value),
        )
        self.assertEqual(TRACEPARENT, callable_written["X-traceparent"])
        with self.assertRaises(ValueError):
            TraceContextPropagation.inject({}, context, setter=object())

    def test_wrap_runs_task_in_captured_context_and_restores_worker(self):
        with MemoryTelemetry() as telemetry:
            observe = telemetry.observe
            root = observe.trace("SendMessage", SignalKind.CLIENT, {})
            with root.make_current():
                captured = TraceContextPropagation.capture()
            results = {}
            errors = []

            def worker():
                wrapped = TraceContextPropagation.wrap(
                    captured,
                    lambda value: (observe.trace("SendMessage", SignalKind.SERVER, {}).end(), value * 2)[1],
                )
                results["value"] = wrapped(21)
                results["valid_after"] = get_current_span().get_span_context().is_valid

                def failing():
                    raise RuntimeError("boom")

                try:
                    TraceContextPropagation.wrap(captured, failing)()
                except RuntimeError:
                    errors.append("raised")
                results["valid_after_error"] = get_current_span().get_span_context().is_valid

                def check_context():
                    return get_current_span().get_span_context().span_id

                results["inner"] = TraceContextPropagation.wrap(captured, check_context)()

            thread = threading.Thread(target=worker)
            thread.start()
            thread.join(5)
            root.end()
            self.assertFalse(thread.is_alive())
            self.assertEqual(42, results["value"])
            self.assertFalse(results["valid_after"])
            self.assertFalse(results["valid_after_error"])
            self.assertEqual(root.span_context.span_id, results["inner"])
            self.assertEqual(["raised"], errors)
            spans = telemetry.spans()
            self.assertEqual(2, len(spans))
            server = next(span for span in spans if span.parent and span.parent.span_id == root.span_context.span_id)
            self.assertEqual(root.span_context.trace_id, server.context.trace_id)


class TaskTraceContextTest(unittest.TestCase):
    def test_capture_headers_are_minimal_frozen_and_restore_remote(self):
        with MemoryTelemetry() as telemetry:
            observe = telemetry.observe
            self.assertIsNone(TaskTraceContext.capture())
            self.assertIsNone(TaskTraceContext.capture(get_current()))
            parent = observe.trace("SendMessage", SignalKind.CLIENT, {})
            with parent.make_current():
                saved = TaskTraceContext.capture()
                self.assertIsNotNone(saved)
                self.assertEqual({"traceparent"}, set(saved.headers))
                self.assertNotIn("baggage", saved.headers)
                with self.assertRaises(TypeError):
                    saved.headers["other"] = "value"
                explicit = TaskTraceContext.capture(get_current())
                self.assertEqual(dict(saved.headers), dict(explicit.headers))
            self.assertIsNone(TaskTraceContext.capture())
            restored = saved.restore()
            remote = get_current_span(restored).get_span_context()
            self.assertTrue(remote.is_remote)
            self.assertEqual(parent.span_context.trace_id, remote.trace_id)
            self.assertEqual(parent.span_context.span_id, remote.span_id)
            unrelated = observe.trace("SendMessage", SignalKind.SERVER, {})
            with unrelated.make_current():
                restored_again = saved.restore()
                self.assertEqual(remote.span_id, get_current_span(restored_again).get_span_context().span_id)
                self.assertNotEqual(
                    unrelated.span_context.span_id, get_current_span(restored_again).get_span_context().span_id
                )
            parent.end()
            unrelated.end()

    def test_from_headers_filters_fields_and_validates(self):
        saved = TaskTraceContext.from_headers({
            "traceparent": TRACEPARENT,
            "tracestate": "vendor=value",
            "authorization": "synthetic-secret",
            "baggage": "task=secret",
            "task.id": "task-1",
        })
        self.assertIsNotNone(saved)
        self.assertEqual({"traceparent", "tracestate"}, set(saved.headers))
        self.assertNotIn("synthetic-secret", repr(saved.headers))
        self.assertNotIn("secret", repr(saved.headers))
        self.assertEqual(TRACEPARENT, saved.headers["traceparent"])
        remote = get_current_span(saved.restore()).get_span_context()
        self.assertTrue(remote.is_remote)
        self.assertEqual("0123456789abcdef0123456789abcdef", f"{remote.trace_id:032x}")
        self.assertEqual("0123456789abcdef", f"{remote.span_id:016x}")
        self.assertEqual("value", remote.trace_state.get("vendor"))
        self.assertIsNone(TaskTraceContext.from_headers({}))
        self.assertIsNone(TaskTraceContext.from_headers({"traceparent": "invalid"}))
        self.assertIsNone(TaskTraceContext.from_headers({"traceparent": "00-" + "0" * 32 + "-" + "0" * 16 + "-01"}))
        self.assertIsNone(TaskTraceContext.from_headers({"authorization": "Bearer secret"}))
        with self.assertRaises(ValueError):
            TaskTraceContext.from_headers(None)
        with self.assertRaises(ValueError):
            TaskTraceContext.from_headers("not-a-mapping")

    def test_restore_across_thread_creates_child_of_saved_span(self):
        with MemoryTelemetry() as telemetry:
            observe = telemetry.observe
            parent = observe.trace("SendMessage", SignalKind.CLIENT, {})
            with parent.make_current():
                saved = TaskTraceContext.capture()
            result = {}

            def worker():
                restored = saved.restore()
                token = attach(restored)
                try:
                    child = observe.trace("SendMessage", SignalKind.SERVER, {})
                    child.end()
                    result["parent"] = get_current_span(restored).get_span_context().span_id
                finally:
                    detach(token)
                result["valid_after"] = get_current_span().get_span_context().is_valid

            thread = threading.Thread(target=worker)
            thread.start()
            thread.join(5)
            parent.end()
            self.assertFalse(thread.is_alive())
            self.assertEqual(parent.span_context.span_id, result["parent"])
            self.assertFalse(result["valid_after"])
            spans = telemetry.spans()
            self.assertEqual(2, len(spans))
            child = next(span for span in spans if span.parent and span.parent.span_id == parent.span_context.span_id)
            self.assertEqual(parent.span_context.trace_id, child.context.trace_id)


if __name__ == "__main__":
    unittest.main()
