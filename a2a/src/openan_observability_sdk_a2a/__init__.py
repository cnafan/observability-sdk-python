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

"""Optional OpenAN enrichment for the official A2A Python SDK OpenTelemetry plugin."""

from openan_observability_sdk_a2a.options import A2AEnrichmentOptions
from openan_observability_sdk_a2a.plugin import OpenanEnrichmentPlugin, create_a2a_plugin

__all__ = ["A2AEnrichmentOptions", "OpenanEnrichmentPlugin", "create_a2a_plugin"]

