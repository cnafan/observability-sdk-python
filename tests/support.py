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

"""Shared in-memory OpenTelemetry fixtures for the SDK tests."""

from __future__ import annotations

import logging
import warnings
from threading import Event
from typing import Any

from opentelemetry.sdk._logs import LoggerProvider
from opentelemetry.sdk._logs.export import (
    InMemoryLogRecordExporter,
    LogRecordExporter,
    LogRecordExportResult,
    SimpleLogRecordProcessor,
)
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import (
    AggregationTemporality,
    InMemoryMetricReader,
    MetricExporter,
    MetricExportResult,
)
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from openan_observability_sdk.definitions import SignalCatalog, load_catalog
from openan_observability_sdk.observability import Observability

warnings.filterwarnings("ignore", category=DeprecationWarning)
logging.getLogger("openan_observability_sdk").addHandler(logging.NullHandler())


class MemoryTelemetry:
    """In-memory trace, metric, and log pipeline with an Observability facade."""

    def __init__(
        self,
        *,
        redact: bool = False,
        capture: bool = True,
        enabled: bool = True,
        catalog: SignalCatalog | None = None,
    ) -> None:
        self.catalog = catalog or load_catalog()
        self.span_exporter = InMemorySpanExporter()
        self.log_exporter = InMemoryLogRecordExporter()
        self.metric_reader = InMemoryMetricReader()
        self.tracer_provider = TracerProvider()
        self.tracer_provider.add_span_processor(SimpleSpanProcessor(self.span_exporter))
        self.meter_provider = MeterProvider(metric_readers=[self.metric_reader])
        self.logger_provider = LoggerProvider()
        self.logger_provider.add_log_record_processor(SimpleLogRecordProcessor(self.log_exporter))
        self.enabled = Event()
        if enabled:
            self.enabled.set()
        self.observe = Observability(
            tracer=self.tracer_provider.get_tracer("test"),
            meter=self.meter_provider.get_meter("test"),
            logger=self.logger_provider.get_logger("test"),
            catalog=self.catalog,
            enabled=self.enabled,
            capture_a2a_payloads=capture,
            redact_sensitive_data=redact,
        )

    def spans(self) -> list[Any]:
        return list(self.span_exporter.get_finished_spans())

    def logs(self) -> list[Any]:
        return [item.log_record for item in self.log_exporter.get_finished_logs()]

    def metrics(self) -> dict[str, Any]:
        data = self.metric_reader.get_metrics_data()
        result: dict[str, Any] = {}
        if data is None:
            return result
        for resource_metrics in data.resource_metrics:
            for scope_metrics in resource_metrics.scope_metrics:
                for metric in scope_metrics.metrics:
                    result[metric.name] = metric
        return result

    def close(self) -> None:
        for provider in (self.tracer_provider, self.meter_provider, self.logger_provider):
            provider.shutdown()

    def __enter__(self) -> MemoryTelemetry:
        return self

    def __exit__(self, exc_type: Any, exc: BaseException | None, traceback: Any) -> None:
        self.close()


class FakeSpanExporter(SpanExporter):
    def __init__(self) -> None:
        self.spans: list[Any] = []
        self.shutdowns = 0
        self.shutdown_raises = False
        self.fail = False

    def export(self, spans):
        self.spans.extend(spans)
        return SpanExportResult.FAILURE if self.fail else SpanExportResult.SUCCESS

    def shutdown(self) -> None:
        self.shutdowns += 1
        if self.shutdown_raises:
            raise RuntimeError("synthetic shutdown failure")

    def force_flush(self, timeout_millis: int = 30_000) -> bool:
        return True


class FakeMetricExporter(MetricExporter):
    def __init__(self) -> None:
        super().__init__()
        self.shutdowns = 0
        self.shutdown_raises = False
        self.fail = False
        self.batches: list[Any] = []

    def export(self, metrics, timeout_millis: float = 10_000, **kwargs):
        self.batches.append(metrics)
        return MetricExportResult.FAILURE if self.fail else MetricExportResult.SUCCESS

    def force_flush(self, timeout_millis: int = 30_000) -> bool:
        return True

    def shutdown(self, timeout_millis: int = 30_000, **kwargs) -> None:
        self.shutdowns += 1
        if self.shutdown_raises:
            raise RuntimeError("synthetic shutdown failure")

    def get_aggregation_temporality(self, instrument_type):
        return AggregationTemporality.CUMULATIVE

    def get_default_aggregation(self, instrument_type):
        return None


class FakeLogExporter(LogRecordExporter):
    def __init__(self) -> None:
        self.logs: list[Any] = []
        self.shutdowns = 0
        self.shutdown_raises = False
        self.fail = False

    def export(self, batch):
        self.logs.extend(batch)
        return LogRecordExportResult.FAILURE if self.fail else LogRecordExportResult.SUCCESS

    def shutdown(self) -> None:
        self.shutdowns += 1
        if self.shutdown_raises:
            raise RuntimeError("synthetic shutdown failure")

    def force_flush(self, timeout_millis: int = 30_000) -> bool:
        return True
