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

"""Loader and index for the versioned signal YAML definitions.

The accepted schema, duplicate checks, and derived span attribute sets mirror
the Java ``SignalConfigurationLoader`` and ``Definitions`` classes.
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib.resources import files
from types import MappingProxyType
from typing import Any, Mapping

import yaml

from openan_observability_sdk._validation import INVALID_EXTENSION, ValidationFailure

_RESOURCE_NAMES = ("a2at.yaml", "agent.yaml", "workflow.yaml")
_PUSH_NOTIFICATION = "SendPushNotification"


@dataclass(frozen=True, slots=True)
class AttributeDefinition:
    name: str
    signals: str
    value_type: str
    values: frozenset[str]


@dataclass(frozen=True, slots=True)
class SignalDefinition:
    extension: str | None
    allowed: frozenset[str]
    required: frozenset[str]


@dataclass(frozen=True, slots=True)
class MetricDefinition:
    name: str
    histogram: bool
    integer: bool
    a2a: bool
    unit: str
    allowed: frozenset[str]
    required: frozenset[str]


@dataclass(frozen=True, slots=True)
class NamedSignalDefinition:
    name: str | None
    name_prefix: str | None
    signal: SignalDefinition

    def matches(self, candidate: str) -> bool:
        if self.name is not None:
            return candidate == self.name
        return (
            self.name_prefix is not None
            and candidate.startswith(self.name_prefix)
            and len(candidate) > len(self.name_prefix)
        )


@dataclass(frozen=True, slots=True)
class A2aProtocolDefinition:
    attribute_prefix: str
    message: str
    stream: str
    stream_event: str
    stream_error: str
    subscribe_event: str
    subscribe_end: str
    trace_names: frozenset[str]
    client_only_traces: frozenset[str]
    server_only_traces: frozenset[str]
    span: SignalDefinition
    stream_event_span: SignalDefinition


@dataclass(frozen=True, slots=True)
class SignalCatalog:
    attributes: Mapping[str, AttributeDefinition]
    metrics: Mapping[str, MetricDefinition]
    spans: Mapping[str, SignalDefinition]
    logs: Mapping[str, SignalDefinition]
    traces: Mapping[str, NamedSignalDefinition]
    named_logs: Mapping[str, NamedSignalDefinition]
    versions: Mapping[str, str]
    message_log: str
    a2a: A2aProtocolDefinition

    def named_trace(self, name: str) -> SignalDefinition | None:
        return _find_named(self.traces, name)

    def named_log(self, name: str) -> SignalDefinition | None:
        return _find_named(self.named_logs, name)


class _UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader that rejects duplicate mapping keys like SnakeYAML does here."""


def _construct_unique_mapping(loader: _UniqueKeyLoader, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
    mapping: dict[Any, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        try:
            duplicate = key in mapping
        except TypeError as error:
            raise RuntimeError("Expected string key") from error
        if duplicate:
            raise RuntimeError("Duplicate mapping key")
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


_UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_unique_mapping
)


def load_catalog() -> SignalCatalog:
    """Load and validate the three bundled YAML signal definitions."""

    attributes: dict[str, AttributeDefinition] = {}
    metrics: dict[str, MetricDefinition] = {}
    spans: dict[str, SignalDefinition] = {}
    logs: dict[str, SignalDefinition] = {}
    traces: dict[str, NamedSignalDefinition] = {}
    named_logs: dict[str, NamedSignalDefinition] = {}
    versions: dict[str, str] = {}
    a2a: A2aProtocolDefinition | None = None
    message_log: str | None = None

    for filename in _RESOURCE_NAMES:
        resource = files("openan_observability_sdk").joinpath("config", filename)
        try:
            with resource.open("r", encoding="utf-8") as stream:
                root = yaml.load(stream, Loader=_UniqueKeyLoader)
        except Exception as error:
            raise RuntimeError(f"Invalid signal configuration: {filename}") from error
        try:
            signal_name = _string(_mapping(root, filename).get("signal"), f"{filename}.signal")
            version = _string(_mapping(root, filename).get("version"), f"{filename}.version")
            if signal_name in versions:
                raise RuntimeError(f"Duplicate signal configuration: {signal_name}")
            versions[signal_name] = version

            _load_attributes(root.get("attributes"), f"{filename}.attributes", attributes)
            for key, raw in _mapping(root.get("metrics"), f"{filename}.metrics").items():
                item = _mapping(raw, f"{filename}.metrics.{key}")
                attributes_path = f"{filename}.metrics.{key}.attributes"
                attribute_spec = _mapping(item.get("attributes"), attributes_path)
                metric_type = _string(item.get("type"), f"{filename}.metrics.{key}.type")
                if metric_type not in {"histogram", "counter"}:
                    raise RuntimeError(f"Unsupported metric type at {filename}.metrics.{key}.type")
                value_type = _string(item.get("value_type"), f"{filename}.metrics.{key}.value_type")
                if value_type not in {"integer", "number"}:
                    raise RuntimeError(f"Unsupported metric value type at {filename}.metrics.{key}.value_type")
                a2a_metric = False
                if "protocol" in item:
                    if _string(item.get("protocol"), f"{filename}.metrics.{key}.protocol") != "a2a":
                        raise RuntimeError(f"Unsupported metric protocol at {filename}.metrics.{key}.protocol")
                    a2a_metric = True
                definition = MetricDefinition(
                    name=_string(item.get("otel_name"), f"{filename}.metrics.{key}.otel_name"),
                    histogram=metric_type == "histogram",
                    integer=value_type == "integer",
                    a2a=a2a_metric,
                    unit=_text(item.get("unit"), f"{filename}.metrics.{key}.unit"),
                    allowed=frozenset(_strings(attribute_spec.get("allowed"), f"{attributes_path}.allowed")),
                    required=frozenset(_strings(attribute_spec.get("required"), f"{attributes_path}.required")),
                )
                if key in metrics:
                    raise RuntimeError(f"Duplicate metric: {key}")
                metrics[key] = definition

            for extension, raw in _mapping(root.get("extensions"), f"{filename}.extensions").items():
                item = _mapping(raw, f"{filename}.extensions.{extension}")
                if extension in spans or extension in logs:
                    raise RuntimeError(f"Duplicate extension: {extension}")
                spans[extension] = _signal(
                    item.get("span_attributes"), f"{filename}.extensions.{extension}.span_attributes", extension
                )
                logs[extension] = _signal(
                    item.get("log_attributes"), f"{filename}.extensions.{extension}.log_attributes", extension
                )

            trace_path = f"{filename}.traces"
            trace_section = root.get("traces")
            if trace_section is not None:
                trace_mapping = _mapping(trace_section, trace_path)
                if "a2a" in trace_mapping:
                    if len(trace_mapping) != 1:
                        raise RuntimeError(f"Expected only the a2a mapping at {trace_path}")
                    if a2a is not None:
                        raise RuntimeError("Duplicate A2A protocol configuration")
                    a2a = _load_a2a_protocol(trace_mapping.get("a2a"), f"{trace_path}.a2a")
                else:
                    _load_named_signals(trace_mapping, trace_path, traces)

            loaded_message_log = _load_logs(root.get("logs"), f"{filename}.logs", named_logs)
            if loaded_message_log is not None:
                if message_log is not None:
                    raise RuntimeError("Duplicate message log configuration")
                message_log = loaded_message_log
        except RuntimeError:
            raise
        except Exception as error:
            raise RuntimeError(f"Invalid signal configuration: {filename}") from error

    if a2a is None:
        raise RuntimeError("Missing A2A protocol configuration")
    if message_log is None:
        raise RuntimeError("Missing message log configuration")
    return SignalCatalog(
        attributes=MappingProxyType(attributes),
        metrics=MappingProxyType(metrics),
        spans=MappingProxyType(spans),
        logs=MappingProxyType(logs),
        traces=MappingProxyType(traces),
        named_logs=MappingProxyType(named_logs),
        versions=MappingProxyType(versions),
        message_log=message_log,
        a2a=a2a,
    )


def span_definition(
    name: str, extension: SignalDefinition | None, catalog: SignalCatalog
) -> SignalDefinition:
    """Resolve the allowed/required attributes for an A2A span and optional extension.

    Mirrors Java ``Definitions.span``: extension attributes are merged only for
    message and stream spans; streaming event/error and push-notification spans
    accept just ``extension.name``; other A2A names reject extensions.
    """

    a2a = catalog.a2a
    if extension is None:
        return a2a.stream_event_span if name in {a2a.stream_event, a2a.subscribe_event} else a2a.span
    if name in {a2a.stream_event, a2a.stream_error, _PUSH_NOTIFICATION}:
        base = a2a.stream_event_span if name in {a2a.stream_event, a2a.subscribe_event} else a2a.span
        return SignalDefinition(
            extension=extension.extension,
            allowed=base.allowed | frozenset({"extension.name"}),
            required=frozenset({"extension.name"}),
        )
    if name not in {a2a.message, a2a.stream}:
        raise ValidationFailure(INVALID_EXTENSION)
    return SignalDefinition(
        extension=extension.extension,
        allowed=a2a.span.allowed | extension.allowed,
        required=extension.required,
    )


def _load_attributes(value: Any, path: str, target: dict[str, AttributeDefinition]) -> None:
    for key, raw in _mapping(value, path).items():
        item = _mapping(raw, f"{path}.{key}")
        value_type = _string(item.get("type"), f"{path}.{key}.type").lower()
        if value_type not in {"string", "integer", "boolean", "string_array"}:
            raise RuntimeError(f"Unsupported attribute type at {path}.{key}.type")
        values = (
            frozenset(_strings(item.get("values"), f"{path}.{key}.values"))
            if "values" in item
            else frozenset()
        )
        if values and key != "extension.name":
            raise RuntimeError(f"Only extension.name may declare values at {path}.{key}")
        signals = _string(item.get("signals"), f"{path}.{key}.signals") if "signals" in item else "SML"
        if any(character not in "SML" for character in signals):
            raise RuntimeError(f"Invalid attribute signals at {path}.{key}.signals")
        definition = AttributeDefinition(
            name=_string(item.get("otel_name"), f"{path}.{key}.otel_name"),
            signals=signals,
            value_type=value_type,
            values=values,
        )
        previous = target.get(key)
        if previous is not None and previous != definition:
            raise RuntimeError(f"Conflicting attribute definition: {key}")
        target[key] = definition


def _load_named_signals(value: Any, path: str, target: dict[str, NamedSignalDefinition]) -> None:
    if value is None:
        return
    for key, raw in _mapping(value, path).items():
        item = _mapping(raw, f"{path}.{key}")
        name = _string(item.get("name"), f"{path}.{key}.name") if "name" in item else None
        name_prefix = (
            _string(item.get("name_prefix"), f"{path}.{key}.name_prefix") if "name_prefix" in item else None
        )
        if (name is None) == (name_prefix is None):
            raise RuntimeError(f"Provide exactly one name or name_prefix at {path}.{key}")
        if key in target:
            raise RuntimeError(f"Duplicate named signal: {key}")
        target[key] = NamedSignalDefinition(
            name=name,
            name_prefix=name_prefix,
            signal=_signal(item.get("attributes"), f"{path}.{key}.attributes"),
        )


def _load_logs(value: Any, path: str, target: dict[str, NamedSignalDefinition]) -> str | None:
    if value is None:
        return None
    message_log: str | None = None
    for key, raw in _mapping(value, path).items():
        item = _mapping(raw, f"{path}.{key}")
        if "attributes" in item:
            _load_named_signals({key: raw}, path, target)
            continue
        if message_log is not None:
            raise RuntimeError(f"Duplicate message log at {path}")
        message_log = _string(item.get("name"), f"{path}.{key}.name")
    return message_log


def _load_a2a_protocol(value: Any, path: str) -> A2aProtocolDefinition:
    protocol = _mapping(value, path)
    special_path = f"{path}.special_traces"
    special = _mapping(protocol.get("special_traces"), special_path)
    message = _string(special.get("message"), f"{special_path}.message")
    stream = _string(special.get("stream"), f"{special_path}.stream")
    stream_event = _string(special.get("stream_event"), f"{special_path}.stream_event")
    stream_error = _string(special.get("stream_error"), f"{special_path}.stream_error")
    subscribe_event = _string(special.get("subscribe_event"), f"{special_path}.subscribe_event")
    subscribe_end = _string(special.get("subscribe_end"), f"{special_path}.subscribe_end")
    trace_names = frozenset(_strings(protocol.get("trace_names"), f"{path}.trace_names"))
    client_only = frozenset(_strings(protocol.get("client_only_traces"), f"{path}.client_only_traces"))
    server_only = frozenset(_strings(protocol.get("server_only_traces"), f"{path}.server_only_traces"))
    special_names = {message, stream, stream_event, stream_error, subscribe_event, subscribe_end}
    if (
        not special_names.issubset(trace_names)
        or not client_only.issubset(trace_names)
        or not server_only.issubset(trace_names)
        or not client_only.isdisjoint(server_only)
    ):
        raise RuntimeError(f"A2A special traces must be listed at {path}")
    return A2aProtocolDefinition(
        attribute_prefix=_string(protocol.get("attribute_prefix"), f"{path}.attribute_prefix"),
        message=message,
        stream=stream,
        stream_event=stream_event,
        stream_error=stream_error,
        subscribe_event=subscribe_event,
        subscribe_end=subscribe_end,
        trace_names=trace_names,
        client_only_traces=client_only,
        server_only_traces=server_only,
        span=_signal(protocol.get("span_attributes"), f"{path}.span_attributes"),
        stream_event_span=_signal(protocol.get("stream_event_attributes"), f"{path}.stream_event_attributes"),
    )


def _signal(value: Any, path: str, extension: str | None = None) -> SignalDefinition:
    item = _mapping(value, path)
    return SignalDefinition(
        extension=extension,
        allowed=frozenset(_strings(item.get("allowed"), f"{path}.allowed")),
        required=frozenset(_strings(item.get("required"), f"{path}.required")),
    )


def _find_named(
    definitions: Mapping[str, NamedSignalDefinition], candidate: str
) -> SignalDefinition | None:
    return next((item.signal for item in definitions.values() if item.matches(candidate)), None)


def _mapping(value: Any, path: str) -> Mapping[str, Any]:
    if not isinstance(value, dict) or any(not isinstance(key, str) for key in value):
        raise RuntimeError(f"Expected mapping at {path}")
    return value


def _string(value: Any, path: str) -> str:
    text = _text(value, path)
    if not text.strip():
        raise RuntimeError(f"Expected non-empty string at {path}")
    return text


def _text(value: Any, path: str) -> str:
    if not isinstance(value, str):
        raise RuntimeError(f"Expected string at {path}")
    return value


def _strings(value: Any, path: str) -> list[str]:
    if not isinstance(value, list):
        raise RuntimeError(f"Expected list at {path}")
    result: list[str] = []
    for item in value:
        text = _string(item, path)
        if text in result:
            raise RuntimeError(f"Duplicate value at {path}")
        result.append(text)
    return result
