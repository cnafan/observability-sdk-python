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

"""Internal validation failures with fixed, value-free diagnostic reasons."""

from __future__ import annotations

UNKNOWN_SIGNAL = "UNKNOWN_SIGNAL"
INVALID_KIND = "INVALID_KIND"
INVALID_ATTRIBUTE = "INVALID_ATTRIBUTE"
INVALID_TYPE = "INVALID_TYPE"
INVALID_VALUE = "INVALID_VALUE"
MISSING_REQUIRED_ATTRIBUTE = "MISSING_REQUIRED_ATTRIBUTE"
INVALID_EXTENSION = "INVALID_EXTENSION"
INVALID_ARGUMENT = "INVALID_ARGUMENT"
INTERNAL_ERROR = "INTERNAL_ERROR"

REASONS = frozenset(
    {
        UNKNOWN_SIGNAL,
        INVALID_KIND,
        INVALID_ATTRIBUTE,
        INVALID_TYPE,
        INVALID_VALUE,
        MISSING_REQUIRED_ATTRIBUTE,
        INVALID_EXTENSION,
        INVALID_ARGUMENT,
        INTERNAL_ERROR,
    }
)


class ValidationFailure(ValueError):
    """Internal rejection reason. Only the fixed reason may reach diagnostics."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def reason_of(error: BaseException) -> str:
    """Return a fixed diagnostic reason without exposing caller-provided values."""

    if isinstance(error, ValidationFailure) and error.reason in REASONS:
        return error.reason
    return INTERNAL_ERROR
