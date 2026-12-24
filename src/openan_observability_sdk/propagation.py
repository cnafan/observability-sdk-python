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

from collections.abc import Callable, Iterable, Mapping, MutableMapping
from concurrent.futures import Executor
from contextlib import contextmanager
from typing import Any, Iterator

from opentelemetry.context import Context, attach, detach, get_current
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator


class _GetterAdapter:
    """Adapt Java-style string getters and callable getters to the OTel getter protocol."""

    def __init__(self, getter: Any) -> None:
        if hasattr(getter, "get") and callable(getter.get):
            self._get = getter.get
        elif callable(getter):
            self._get = getter
        else:
            raise ValueError("getter must be callable or provide get(carrier, key)")
        self._keys = getattr(getter, "keys", None)

    def get(self, carrier: Any, key: str) -> list[str] | None:
        value = self._get(carrier, key)
        if value is None:
            return None
        if isinstance(value, str):
            return [value]
        if isinstance(value, Iterable):
            return [str(item) for item in value]
        return None

    def keys(self, carrier: Any) -> Iterable[str]:
        if callable(self._keys):
            return self._keys(carrier)
        if hasattr(carrier, "keys"):
            return carrier.keys()
        return ("traceparent", "tracestate")


class _SetterAdapter:
    """Adapt Java-style setters and callables to the OTel setter protocol."""

    def __init__(self, setter: Any) -> None:
        if hasattr(setter, "set") and callable(setter.set):
            self._set = setter.set
        elif callable(setter):
            self._set = setter
        else:
            raise ValueError("setter must be callable or provide set(carrier, key, value)")

    def set(self, carrier: Any, key: str, value: str) -> None:
        self._set(carrier, key, value)


class TraceContextPropagation:
    """W3C Trace Context helpers for caller-owned text carriers such as HTTP headers.

    Only ``traceparent`` and ``tracestate`` are propagated; baggage is never
    injected or extracted by this class.
    """

    _propagator = TraceContextTextMapPropagator()

    @classmethod
    def inject(
        cls,
        carrier: MutableMapping[str, str] | Any,
        context: Context | None = None,
        *,
        setter: Any = None,
    ) -> Any:
        """Write the W3C trace context from ``context`` (or the current context) into ``carrier``."""

        if carrier is None:
            raise ValueError("carrier is required")
        active_setter = _SetterAdapter(setter) if setter is not None else None
        active_context = get_current() if context is None else context
        if active_setter is None:
            cls._propagator.inject(carrier, context=active_context)
        else:
            cls._propagator.inject(carrier, context=active_context, setter=active_setter)
        return carrier

    @classmethod
    def extract(cls, carrier: Mapping[str, str] | Any, getter: Any = None) -> Context:
        """Extract W3C headers from the root context without inheriting worker context."""

        if carrier is None:
            raise ValueError("carrier is required")
        active_getter = _GetterAdapter(getter) if getter is not None else None
        if active_getter is None:
            return cls._propagator.extract(carrier, context=Context())
        return cls._propagator.extract(carrier, context=Context(), getter=active_getter)

    @classmethod
    @contextmanager
    def extract_to_current(cls, carrier: Mapping[str, str] | Any, getter: Any = None) -> Iterator[Context]:
        """Extract W3C headers on top of the current context and make the result current."""

        if carrier is None:
            raise ValueError("carrier is required")
        active_getter = _GetterAdapter(getter) if getter is not None else None
        if active_getter is None:
            extracted = cls._propagator.extract(carrier, context=get_current())
        else:
            extracted = cls._propagator.extract(carrier, context=get_current(), getter=active_getter)
        token = attach(extracted)
        try:
            yield extracted
        finally:
            detach(token)

    @classmethod
    def capture(cls) -> Context:
        """Capture the current context for an asynchronous task."""

        return get_current()

    @classmethod
    def run_with_extracted(
        cls, carrier: Mapping[str, str] | Any, callback: Callable[[], Any], getter: Any = None
    ) -> Any:
        """Run ``callback`` with the carrier's root-extracted context and restore afterwards."""

        if not callable(callback):
            raise ValueError("callback is required")
        extracted = cls.extract(carrier, getter)
        token = attach(extracted)
        try:
            return callback()
        finally:
            detach(token)

    @classmethod
    def wrap(cls, context: Context, task: Callable[..., Any]) -> Callable[..., Any]:
        """Return a callable that runs ``task`` in ``context`` and restores the caller's context."""

        if context is None:
            raise ValueError("context is required")
        if not callable(task):
            raise ValueError("task is required")
        return _contextual_callable(context, task)

    @classmethod
    def wrap_consumer(cls, context: Context, callback: Callable[[Any], Any]) -> Callable[[Any], Any]:
        """Return a one-argument callback that runs in ``context`` and restores the caller's context."""

        if context is None:
            raise ValueError("context is required")
        if not callable(callback):
            raise ValueError("callback is required")
        wrapped = _contextual_callable(context, callback)

        def consumer(value: Any) -> Any:
            return wrapped(value)

        return consumer

    @classmethod
    def wrap_bi_consumer(
        cls, context: Context, callback: Callable[[Any, Any], Any]
    ) -> Callable[[Any, Any], Any]:
        """Return a two-argument callback that runs in ``context`` and restores the caller's context."""

        if context is None:
            raise ValueError("context is required")
        if not callable(callback):
            raise ValueError("callback is required")
        wrapped = _contextual_callable(context, callback)

        def bi_consumer(first: Any, second: Any) -> Any:
            return wrapped(first, second)

        return bi_consumer

    @classmethod
    def wrap_executor(cls, executor: Executor) -> Executor:
        """Return an executor that captures the active context at each submit or map call."""

        if executor is None or not all(
            callable(getattr(executor, name, None)) for name in ("submit", "map", "shutdown")
        ):
            raise ValueError("executor must provide submit, map, and shutdown")
        return _ContextExecutor(executor)


def _contextual_callable(context: Context, callback: Callable[..., Any]) -> Callable[..., Any]:
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        token = attach(context)
        try:
            return callback(*args, **kwargs)
        finally:
            detach(token)

    return wrapped


class _ContextExecutor(Executor):
    """Executor proxy that runs work under the context active at submit or map time."""

    def __init__(self, executor: Executor) -> None:
        self._executor = executor

    def submit(self, fn: Callable[..., Any], /, *args: Any, **kwargs: Any) -> Any:
        context = TraceContextPropagation.capture()
        return self._executor.submit(_contextual_callable(context, fn), *args, **kwargs)

    def map(self, fn: Callable[..., Any], *iterables: Iterable[Any], **kwargs: Any) -> Iterator[Any]:
        context = TraceContextPropagation.capture()
        return self._executor.map(_contextual_callable(context, fn), *iterables, **kwargs)

    def shutdown(self, wait: bool = True, *, cancel_futures: bool = False) -> None:
        self._executor.shutdown(wait=wait, cancel_futures=cancel_futures)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._executor, name)
