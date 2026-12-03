# Copyright 2026 Abdul Karim Barbour
# SPDX-License-Identifier: AGPL-3.0-or-later
"""msisdn_list accepts a JSON list, a Python-style list or the legacy
comma-separated form, including a single bare number."""
import pytest

from cx_provisioning import normalize_native, numbers


@pytest.mark.parametrize('value', ['5231231', '+5231231', '5231231, 4912345', '["5231231","4912345"]', "['5231231']", [5231231]])
def test_msisdn_list_forms(value):
    result = numbers({'msisdn_list': value})
    assert result[0] == '+5231231'


def test_single_number_is_not_rejected():
    assert normalize_native({'msisdn_list': '5231231'})['msisdn_list'] == '["5231231"]'


def test_garbage_is_still_rejected():
    with pytest.raises(ValueError):
        numbers({'msisdn_list': 'abc'})
    with pytest.raises(ValueError):
        numbers({'msisdn_list': '{"a": 1}'})
