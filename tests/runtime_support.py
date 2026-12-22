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

"""Fake OpenTelemetry exporters for runtime lifecycle tests."""

from __future__ import annotations

from typing import Any

from opentelemetry.sdk._logs.export import LogRecordExporter, LogRecordExportResult
from opentelemetry.sdk.metrics.export import AggregationTemporality, MetricExporter, MetricExportResult
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult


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
