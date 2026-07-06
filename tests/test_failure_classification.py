import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.input_strategy import classify_failure, FailureType  # noqa: E402


def test_string_length_minimum_is_too_short():
    # explicit character/length cue → string length problem (longer string remedy)
    assert classify_failure("Password must be at least 8 characters") == FailureType.TOO_SHORT
    assert classify_failure("Value too short") == FailureType.TOO_SHORT
    assert classify_failure("min length is 6") == FailureType.TOO_SHORT


def test_currency_minimum_is_too_small_not_too_short():
    # the 2229 regression source: "minimum of $100" was TOO_SHORT → longer string.
    msg = ("A minimum of $100.00 must be deposited into this account at time of "
           "opening. Please choose an existing account to transfer funds into.")
    assert classify_failure(msg) == FailureType.TOO_SMALL
    assert classify_failure("Amount must be at least $100") == FailureType.TOO_SMALL


def test_number_field_minimum_is_too_small_even_without_currency_word():
    assert classify_failure("value must be at least 100", html_type="number") == FailureType.TOO_SMALL
    # a composition rule with no length cue and no number → not a "longer string" guess
    assert classify_failure("must contain at least one uppercase letter",
                            html_type="text") == FailureType.GENERIC


def test_bare_at_least_without_cue_is_generic_not_too_short():
    # count/selection rule — a longer string would not help
    assert classify_failure("Please select at least one option") == FailureType.GENERIC


def test_other_types_unchanged():
    assert classify_failure("Invalid email address") == FailureType.BAD_FORMAT
    assert classify_failure("Username already taken") == FailureType.ALREADY_EXISTS
    assert classify_failure("This field is required") == FailureType.REQUIRED
    assert classify_failure("Value too long, exceeds maximum length") == FailureType.TOO_LONG
    assert classify_failure("something odd happened") == FailureType.GENERIC


def test_numeric_maximum_is_not_string_too_long():
    # "maximum of $5000" is a numeric cap, not a string-length problem
    assert classify_failure("Transfer exceeds the maximum of $5000") == FailureType.GENERIC
