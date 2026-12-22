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

from contextlib import contextmanager
from functools import lru_cache
from typing import Any, Iterator

from opentelemetry.context import attach, detach, get_current, get_value, set_value
from opentelemetry.sdk.trace import ReadableSpan, SpanProcessor
from opentelemetry.trace import SpanKind

from openan_observability_sdk.definitions import load_catalog

_CANCEL_KEY = "openan.a2a.stream.cancel"
_EXTENSION_KEY = "openan.a2a.stream.extension"
_STREAM_END = "SendStreamingMessage-end"
_OPERATION_ATTRIBUTE = "gen_ai.agent.a2a.operation.name"
_CANCELLED_ATTRIBUTE = "a2a.stream.cancelled"
_EXTENSION_ATTRIBUTE = "gen_ai.agent.a2at.extension.name"


@lru_cache(maxsize=1)
def _known_extensions() -> frozenset[str]:
    return frozenset(load_catalog().spans.keys())


class A2AStreamCancellation(SpanProcessor):
    """Supplies cancellation context to official A2A server end-span creation."""

    @classmethod
    @contextmanager
    def make_current(cls, extension: str | None = None) -> Iterator[None]:
        """Mark a synchronous call to the official stream subscription's cancel method."""

        context = set_value(_CANCEL_KEY, True, get_current())
        if isinstance(extension, str):
            normalized = extension.lower()
            if normalized in _known_extensions():
                context = set_value(_EXTENSION_KEY, normalized, context)
        token = attach(context)
        try:
            yield
        finally:
            detach(token)

    def on_start(self, span: Any, parent_context=None) -> None:
        try:
            active_context = get_current() if parent_context is None else parent_context
            if get_value(_CANCEL_KEY, active_context) is not True:
                return
            if span.kind != SpanKind.SERVER or span.name != _STREAM_END:
                return
            span.set_attribute(_OPERATION_ATTRIBUTE, "SendStreamingMessage")
            span.set_attribute(_CANCELLED_ATTRIBUTE, True)
            extension = get_value(_EXTENSION_KEY, active_context)
            if extension is not None:
                span.set_attribute(_EXTENSION_ATTRIBUTE, extension)
        except Exception:
            # Span processors must never fail span creation.
            return

    def on_end(self, span: ReadableSpan) -> None:
        return None

    def shutdown(self) -> None:
        return None

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return True
