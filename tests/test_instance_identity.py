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

import os
import unittest
from unittest.mock import patch

from openan_observability_sdk import ObservabilitySdk, SdkConfig


class InstanceIdentityTest(unittest.TestCase):
    def test_provider_identity_and_environment_override(self):
        with patch.dict(os.environ, {"OTEL_RESOURCE_ATTRIBUTES": ""}):
            a, b = ObservabilitySdk.start(), ObservabilitySdk.start()
            try:
                first = a._tracer_provider.resource.attributes["service.instance.id"]
                second = b._tracer_provider.resource.attributes["service.instance.id"]
                self.assertNotEqual(first, second)
                self.assertEqual(first, a._meter_provider._sdk_config.resource.attributes["service.instance.id"])
                self.assertEqual(first, a._logger_provider.resource.attributes["service.instance.id"])
                self.assertIs(a._tracer_provider.resource, a._meter_provider._sdk_config.resource)
                self.assertIs(a._tracer_provider.resource, a._logger_provider.resource)
            finally:
                a.close()
                b.close()
        with patch.dict(os.environ, {"OTEL_RESOURCE_ATTRIBUTES": "service.instance.id=provided"}):
            sdk = ObservabilitySdk.start()
            try:
                self.assertEqual("provided", sdk._tracer_provider.resource.attributes["service.instance.id"])
            finally:
                sdk.close()

    def test_instance_id_matches_java_rules(self):
        self.assertNotEqual(ObservabilitySdk.instance_id(None), ObservabilitySdk.instance_id(None))
        self.assertNotEqual(ObservabilitySdk.instance_id(""), ObservabilitySdk.instance_id(""))
        self.assertEqual(
            "node/a+b", ObservabilitySdk.instance_id("other=x,service.instance.id=node%2Fa+b")
        )
        self.assertEqual(
            "second/id",
            ObservabilitySdk.instance_id(
                "service.instance.id=first,service.instance.id=second%2Fid,other=value"
            ),
        )
        self.assertEqual("padded", ObservabilitySdk.instance_id("service.instance.id=  padded  "))
        self.assertEqual("a b", ObservabilitySdk.instance_id("service.instance.id=a%20b"))
        self.assertEqual("keep+plus", ObservabilitySdk.instance_id("service.instance.id=keep+plus"))
        self.assertEqual("keep=equals", ObservabilitySdk.instance_id("service.instance.id=keep=equals"))
        empty = ObservabilitySdk.instance_id("service.instance.id=")
        self.assertNotEqual("", empty)
        self.assertEqual(36, len(empty))
        invalid = ObservabilitySdk.instance_id("service.instance.id=bad%ZZ")
        self.assertNotEqual("bad%ZZ", invalid)
        self.assertEqual(36, len(invalid))
        long_value = "x" * 201
        self.assertEqual(36, len(ObservabilitySdk.instance_id(f"service.instance.id={long_value}")))
        self.assertEqual("y" * 200, ObservabilitySdk.instance_id(f"service.instance.id={'y' * 200}"))

    def test_last_resource_attribute_wins_and_service_name_is_overridden(self):
        env = {
            "OTEL_RESOURCE_ATTRIBUTES": "service.name=resource-name,service.instance.id=first,"
            "service.instance.id=second%2Fid",
            "OTEL_SERVICE_NAME": "environment-name",
        }
        with patch.dict(os.environ, env):
            sdk = ObservabilitySdk.start(SdkConfig(service_name="explicit-name"))
            try:
                for resource in (
                    sdk._tracer_provider.resource,
                    sdk._meter_provider._sdk_config.resource,
                    sdk._logger_provider.resource,
                ):
                    self.assertEqual("explicit-name", resource.attributes["service.name"])
                    self.assertEqual("second/id", resource.attributes["service.instance.id"])
                self.assertEqual("explicit-name", sdk.diagnostic_summary()["serviceName"])
                self.assertEqual("builder", sdk.diagnostic_summary()["serviceNameSource"])
            finally:
                sdk.close()

    def test_invalid_resource_attribute_falls_back_to_uuid(self):
        with patch.dict(os.environ, {"OTEL_RESOURCE_ATTRIBUTES": "service.instance.id=bad%ZZ"}):
            sdk = ObservabilitySdk.start()
            try:
                instance_id = sdk._tracer_provider.resource.attributes["service.instance.id"]
                self.assertEqual(36, len(instance_id))
                self.assertNotIn("%", instance_id)
            finally:
                sdk.close()


if __name__ == "__main__":
    unittest.main()
