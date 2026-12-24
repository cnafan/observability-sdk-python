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
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from opentelemetry._logs import SeverityNumber

from openan_observability_sdk import ObservabilitySdk, SdkConfig


class _CollectingHandler(BaseHTTPRequestHandler):
    requests: list[tuple[str, str, dict[str, str], int]] = []

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        headers = {key.lower(): value for key, value in self.headers.items()}
        type(self).requests.append((self.command, self.path, headers, len(body)))
        self.send_response(200)
        self.send_header("Content-Type", "application/x-protobuf")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, format: str, *args: object) -> None:
        return


class OtlpHttpRequestTest(unittest.TestCase):
    def setUp(self) -> None:
        _CollectingHandler.requests = []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _CollectingHandler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._stop_server)
        host, port = self.server.server_address[:2]
        self.endpoint = f"http://{host}:{port}"

    def _stop_server(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(5)
        self.assertFalse(self.thread.is_alive())

    def test_http_protobuf_exports_to_signal_paths_with_headers(self) -> None:
        sdk = ObservabilitySdk.start(
            SdkConfig(
                protocol="http/protobuf",
                endpoint=self.endpoint,
                service_name="http-test",
                headers={"X-Test-Header": "custom-value"},
                metric_interval=3600.0,
            )
        )
        try:
            tracer = sdk.get_tracer_provider().get_tracer("http-test")
            logger = sdk.get_logger_provider().get_logger("http-test")
            meter = sdk.get_meter_provider().get_meter("http-test")
            with tracer.start_as_current_span("raw-span"):
                logger.emit(
                    body="recorded",
                    severity_number=SeverityNumber.INFO,
                    severity_text="INFO",
                )
                meter.create_counter("raw.counter").add(1)
            self.assertTrue(sdk.flush(10))
        finally:
            sdk.close()
        requests = _CollectingHandler.requests
        self.assertEqual(
            {"/v1/traces", "/v1/metrics", "/v1/logs"},
            {path for _, path, _, _ in requests},
        )
        self.assertGreaterEqual(len(requests), 3)
        for method, path, headers, length in requests:
            with self.subTest(path=path):
                self.assertEqual("POST", method)
                self.assertEqual("custom-value", headers.get("x-test-header"))
                self.assertEqual("application/x-protobuf", headers.get("content-type"))
                self.assertGreater(length, 0)


if __name__ == "__main__":
    unittest.main()
