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

from collections.abc import Mapping
from types import MappingProxyType

from opentelemetry.context import Context, get_current
from opentelemetry.trace import get_current_span

from openan_observability_sdk.propagation import TraceContextPropagation


class TaskTraceContext:
    """A validated W3C trace carrier for storage alongside a durable task.

    Only ``traceparent`` and ``tracestate`` are retained. Baggage, task data,
    and authentication headers are never captured or restored.
    """

    __slots__ = ("_headers",)

    def __init__(self, headers: Mapping[str, str]) -> None:
        self._headers = MappingProxyType(dict(headers))

    @classmethod
    def capture(cls, context: Context | None = None) -> TaskTraceContext | None:
        """Capture a valid remote carrier from the current or supplied context."""

        active_context = get_current() if context is None else context
        carrier: dict[str, str] = {}
        TraceContextPropagation.inject(carrier, active_context)
        return cls.from_headers(carrier)

    @classmethod
    def from_headers(cls, headers: Mapping[str, str]) -> TaskTraceContext | None:
        """Validate stored trace headers and ignore every other field."""

        if headers is None:
            raise ValueError("headers are required")
        if not isinstance(headers, Mapping):
            raise ValueError("headers must be a mapping")
        carrier: dict[str, str] = {}
        for key in ("traceparent", "tracestate"):
            value = headers.get(key)
            if isinstance(value, str):
                carrier[key] = value
        extracted = TraceContextPropagation.extract(carrier)
        if not get_current_span(extracted).get_span_context().is_valid:
            return None
        normalized: dict[str, str] = {}
        TraceContextPropagation.inject(normalized, extracted)
        return cls(normalized)

    @property
    def headers(self) -> Mapping[str, str]:
        """Return the minimal immutable carrier suitable for the host's task storage."""

        return self._headers

    def restore(self) -> Context:
        """Restore a remote context independently of the current worker context."""

        return TraceContextPropagation.extract(self._headers)
