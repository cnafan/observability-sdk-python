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

"""Composes the official A2A OpenTelemetry plugin with OpenAN enrichment.

The official ``a2a.plugins.otel.OpenTelemetryPlugin`` owns the main CLIENT and
SERVER spans, W3C propagation and stream lifecycle. This module never copies or
reimplements that logic. It only borrows the official span that is current
inside the official ``wrap_*_call`` hook, adds validated A2A attributes, and
creates the OpenAN ``-event``/``-end`` child spans and client duration metrics.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from a2a.plugins.base import CompletePlugin
from a2a.plugins.manager import SequentialPluginManager, sequential
from a2a.plugins.otel import OpenTelemetryPlugin
from a2a.plugins.types import ClientRequest, ClientResponse, ServerRequest, ServerResponse
from openan_observability_sdk import Observability, ObservabilitySdk, ObservationSpan, SignalKind
from opentelemetry import trace
from opentelemetry.trace import SpanKind

from openan_observability_sdk_a2a.mapping import (
    STREAMING_OPERATIONS,
    event_attributes,
    operation_name,
    request_attributes,
)
from openan_observability_sdk_a2a.options import A2AEnrichmentOptions

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

logger = logging.getLogger(__name__)

# Per-call state is kept in the A2A call context, never in the official plugin's state.
STATE_KEY = "openan.a2a.observability.state"

# Semantic-convention attribute written by the official plugin to its main span.
# It identifies the span owned by the official plugin without reading its private state.
_OFFICIAL_METHOD_ATTRIBUTE = "a2a.method.name"


@dataclass
class _CallState:
    """Enrichment state for one A2A call."""

    handle: ObservationSpan
    operation: str
    request: Any
    started: float
    streaming: bool
    last_event: Any = None


class OpenanEnrichmentPlugin(CompletePlugin):
    """Adds OpenAN A2A attributes, stream children and client metrics.

    This plugin must be registered *after* the official
    ``a2a.plugins.otel.OpenTelemetryPlugin`` in a sequential plugin manager;
    ``create_a2a_plugin`` does that for you. It never creates or ends the main
    A2A span. It borrows the recording span that the official plugin made
    current for the call, and it does nothing when that span is absent,
    non-recording, not an official A2A span for the same operation, or when
    the OpenAN SDK is disabled.

    The main span keeps the official instrumentation scope
    (``a2a-python-sdk.otel``). The ``-event``/``-end`` children and client
    metrics use the OpenAN SDK scope (``a2at.observability``).
    """

    name = "openan-a2a-enrichment"

    def __init__(self, observe: Observability, options: A2AEnrichmentOptions | None = None) -> None:
        """Create the enrichment plugin.

        Args:
            observe: OpenAN observability facade whose providers the official
                plugin also uses.
            options: Optional application callbacks.
        """

        if not isinstance(observe, Observability):
            raise TypeError("observe must be an Observability instance")
        if options is not None and not isinstance(options, A2AEnrichmentOptions):
            raise TypeError("options must be an A2AEnrichmentOptions instance or None")
        self._observe = observe
        self._options = options or A2AEnrichmentOptions()

    async def wrap_client_call(self, request: ClientRequest, call: Callable[[], Awaitable[Any]]) -> Any:
        """Enrich the official client span that is current for this call."""

        self._prepare(request, "client")
        return await call()

    async def wrap_server_call(self, request: ServerRequest, call: Callable[[], Awaitable[Any]]) -> Any:
        """Enrich the official server span (owned or transport) that is current."""

        self._prepare(request, "server")
        return await call()

    async def after_client_request(self, response: ClientResponse) -> None:
        """Record stream children, final status and client metrics."""

        self._after(response, "client")

    async def after_handler_run(self, response: ServerResponse) -> None:
        """Record stream children and final status; servers record no metrics."""

        self._after(response, "server")

    def _prepare(self, request: ClientRequest | ServerRequest, side: str) -> None:
        operation = operation_name(request.method)
        if operation is None or not self._observe.enabled:
            return
        started = time.perf_counter()
        current = _official_span(operation, side)
        if current is None:
            return

        base: dict[str, Any] = {"operation.name": operation}
        try:
            base.update(request_attributes(operation, request.payload))
        except BaseException as error:  # noqa: BLE001 - enrichment must not break the protocol call
            logger.warning(
                "A2A protocol attributes could not be read operation=%s side=%s error=%s",
                operation,
                side,
                type(error).__name__,
            )

        merged = dict(base)
        provider = self._options.attribute_provider
        if provider is not None:
            try:
                extra = provider(operation, request.payload, side)
            except BaseException as error:  # noqa: BLE001 - optional callbacks must not break the call
                logger.warning(
                    "A2A attribute_provider failed operation=%s side=%s error=%s; using protocol attributes",
                    operation,
                    side,
                    type(error).__name__,
                )
                extra = None
            if extra is not None and not isinstance(extra, Mapping):
                logger.warning(
                    "A2A attribute_provider returned %s operation=%s side=%s; using protocol attributes",
                    type(extra).__name__,
                    operation,
                    side,
                )
                extra = None
            if extra is not None:
                try:
                    merged.update(extra)
                except BaseException as error:  # noqa: BLE001 - optional callbacks must not break the call
                    logger.warning(
                        "A2A attribute_provider result could not be read operation=%s side=%s error=%s; "
                        "using protocol attributes",
                        operation,
                        side,
                        type(error).__name__,
                    )
                    merged = dict(base)
                else:
                    # The operation is protocol-defined and must not be overridden by the provider.
                    merged["operation.name"] = operation

        handle = self._observe.borrow_a2a_span(current, operation, merged)
        if handle is None and merged != base:
            logger.warning(
                "A2A enriched attributes were rejected operation=%s side=%s; using protocol attributes",
                operation,
                side,
            )
            merged = dict(base)
            handle = self._observe.borrow_a2a_span(current, operation, merged)
        if handle is None:
            return
        if not self._observe.enrich_a2a_span(current, operation, merged) and merged != base:
            logger.warning(
                "A2A enriched attributes were rejected operation=%s side=%s; using protocol attributes",
                operation,
                side,
            )
            merged = dict(base)
            fallback = self._observe.borrow_a2a_span(current, operation, merged)
            if fallback is not None:
                handle = fallback
            self._observe.enrich_a2a_span(current, operation, merged)

        request.context.state[STATE_KEY] = _CallState(
            handle=handle,
            operation=operation,
            request=request.payload,
            started=started,
            streaming=operation in STREAMING_OPERATIONS,
        )

    def _after(self, response: ClientResponse | ServerResponse, side: str) -> None:
        state = response.context.state.get(STATE_KEY)
        if not isinstance(state, _CallState):
            return
        error = response.error
        failed = error is not None and not isinstance(error, asyncio.CancelledError)
        error_type = _error_type(error) if failed else None
        try:
            if response.is_stream_event and state.streaming:
                state.last_event = response.payload
                self._record_event(state, response, side)
            if not response.is_final:
                return
            if state.streaming:
                self._finish_stream(state, side, error_type)
            else:
                self._finish_unary(state, response, side, error_type)
        finally:
            if response.is_final:
                response.context.state.pop(STATE_KEY, None)

    def _record_event(
        self, state: _CallState, response: ClientResponse | ServerResponse, side: str
    ) -> None:
        try:
            attributes = event_attributes(state.operation, response.payload)
        except BaseException as error:  # noqa: BLE001 - enrichment must not break the protocol call
            logger.warning(
                "A2A event attributes could not be read operation=%s error=%s",
                state.operation,
                type(error).__name__,
            )
            attributes = {"operation.name": state.operation}
        span = self._observe.trace(
            f"{state.operation}-event", _signal_kind(side), attributes, parent=state.handle
        )
        try:
            self._notify(f"{state.operation}-event", state.request, response.payload, span)
            span.ok()
        finally:
            span.close()

    def _finish_stream(
        self,
        state: _CallState,
        side: str,
        error_type: str | None,
    ) -> None:
        attributes: dict[str, Any] = {"operation.name": state.operation}
        if error_type is not None:
            attributes["error.type"] = error_type
        end = self._observe.trace(
            f"{state.operation}-end", _signal_kind(side), attributes, parent=state.handle
        )
        try:
            self._notify(f"{state.operation}-end", state.request, state.last_event, end)
            if error_type is not None:
                end.error()
                state.handle.attributes({"error.type": error_type})
                state.handle.error()
            else:
                end.ok()
                state.handle.ok()
        finally:
            end.close()
        if side == "client":
            self._record_client_metrics(state, error_type)

    def _finish_unary(
        self,
        state: _CallState,
        response: ClientResponse | ServerResponse,
        side: str,
        error_type: str | None,
    ) -> None:
        if error_type is not None:
            state.handle.attributes({"error.type": error_type})
            state.handle.error()
        else:
            self._notify(state.operation, state.request, response.payload, state.handle)
            state.handle.ok()
        if side == "client":
            self._record_client_metrics(state, error_type)

    def _record_client_metrics(self, state: _CallState, error_type: str | None) -> None:
        dimensions: dict[str, Any] = {"operation.name": state.operation}
        if error_type is not None:
            dimensions["error.type"] = error_type
        duration = max(0.0, time.perf_counter() - state.started)
        self._observe.metric("gen_ai.client.operation.duration", duration, dimensions, span=state.handle)
        if state.streaming:
            self._observe.metric("gen_ai.agent.a2a.streaming.duration", duration, dimensions, span=state.handle)

    def _notify(self, operation: str, request: Any, response: Any, span: ObservationSpan) -> None:
        observer = self._options.response_observer
        if observer is None:
            return
        try:
            observer(operation, request, response, span)
        except BaseException as error:  # noqa: BLE001 - optional callbacks must not break the call
            logger.warning(
                "A2A response_observer failed operation=%s error=%s; ignoring",
                operation,
                type(error).__name__,
            )


def create_a2a_plugin(
    sdk_or_observe: ObservabilitySdk | Observability,
    *,
    options: A2AEnrichmentOptions | None = None,
) -> SequentialPluginManager:
    """Return the official A2A OpenTelemetry plugin followed by OpenAN enrichment.

    Register the returned manager with ``a2a.plugins.set_global`` *before*
    creating A2A clients or ``DefaultRequestHandlerV2`` instances, because
    those capture the global manager when they are constructed::

        from a2a import plugins

        plugins.set_global(create_a2a_plugin(sdk))

    The official plugin creates the main spans, injects/extracts W3C trace
    context and owns the stream lifecycle. The enrichment plugin only adds
    attributes, ``-event``/``-end`` children and client metrics. The order is
    fixed: official first, enrichment second.
    """

    if isinstance(sdk_or_observe, ObservabilitySdk):
        observe = sdk_or_observe.observe()
    elif isinstance(sdk_or_observe, Observability):
        observe = sdk_or_observe
    else:
        raise TypeError("sdk_or_observe must be an ObservabilitySdk or Observability instance")
    official = OpenTelemetryPlugin(tracer_provider=observe.get_tracer_provider())
    enrichment = OpenanEnrichmentPlugin(observe, options)
    return sequential(official, enrichment)


def _signal_kind(side: str) -> SignalKind:
    return SignalKind.CLIENT if side == "client" else SignalKind.SERVER


def _official_span(operation: str, side: str) -> Any | None:
    """Return the current recording span when it is the official A2A main span."""

    current = trace.get_current_span()
    if not _is_recording(current):
        return None
    expected_kind = SpanKind.CLIENT if side == "client" else SpanKind.SERVER
    if getattr(current, "kind", None) is not expected_kind:
        return None
    try:
        attributes = getattr(current, "attributes", None) or {}
        if attributes.get(_OFFICIAL_METHOD_ATTRIBUTE) != operation:
            return None
    except BaseException:  # noqa: BLE001 - never fail the call because of span inspection
        return None
    return current


def _is_recording(span: Any) -> bool:
    is_recording = getattr(span, "is_recording", None)
    return bool(callable(is_recording) and is_recording())


def _error_type(error: BaseException | None) -> str | None:
    if error is None:
        return None
    name = type(error).__name__
    return name if name.strip() else type(error).__qualname__


__all__ = ["OpenanEnrichmentPlugin", "STATE_KEY", "create_a2a_plugin"]
