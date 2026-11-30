"""Tests for trusted customer identity injection helpers."""

from types import MappingProxyType

from src.tools.runtime_context import (
    get_trusted_customer_phone,
    missing_customer_identity_result,
    normalize_customer_phone,
)


def test_normalize_customer_phone_handles_common_kenyan_formats():
    assert normalize_customer_phone("0701 454 854") == "254701454854"
    assert normalize_customer_phone("+254 701 454 854") == "254701454854"
    assert normalize_customer_phone("701454854") == "254701454854"


def test_get_trusted_customer_phone_reads_only_context_mapping():
    assert get_trusted_customer_phone({"customer_phone": "0701454854"}) == "254701454854"
    assert get_trusted_customer_phone(MappingProxyType({"customer_phone": "+254701454854"})) == "254701454854"


def test_get_trusted_customer_phone_rejects_missing_or_invalid_context():
    assert get_trusted_customer_phone({}) is None
    assert get_trusted_customer_phone(None) is None
    assert get_trusted_customer_phone({"customer_phone": ""}) is None
    assert get_trusted_customer_phone({"customer_phone": 254701454854}) is None


def test_missing_customer_identity_result_is_non_retryable():
    result = missing_customer_identity_result()
    assert result["error_type"] == "missing_trusted_identity"
    assert result["retry_useful"] is False


def test_customer_phone_in_function_arguments_is_not_trusted_context():
    assert get_trusted_customer_phone({"phone_number": "254701454854"}) is None
    assert get_trusted_customer_phone({"customer_phone": None, "phone_number": "254701454854"}) is None


def test_empty_customer_tool_schema_forbids_model_supplied_identity():
    import pytest
    from pydantic import ValidationError

    from src.tools.runtime_context import EmptyToolInput

    with pytest.raises(ValidationError):
        EmptyToolInput.model_validate({"customer_phone": "254701454854"})
