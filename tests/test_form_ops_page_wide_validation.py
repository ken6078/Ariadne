from aiguide_standalone.strategies.form_ops import _is_page_wide_validation_message


def test_page_wide_validation_messages_are_not_field_constraints():
    assert _is_page_wide_validation_message("At least one manager must confirm approval step")
    assert _is_page_wide_validation_message("MongoError : E11000 duplicate key error collection")
    assert _is_page_wide_validation_message("Access denied")


def test_field_level_validation_messages_still_bind_to_fields():
    assert not _is_page_wide_validation_message("must be at least 8 characters")
    assert not _is_page_wide_validation_message("invalid email")


def test_cross_field_dependency_messages_are_page_wide():
    # parabank openaccount business rule: describes a requirement on ANOTHER account,
    # not the current field's format — must not bind (esp. to the account <select>).
    assert _is_page_wide_validation_message(
        "A minimum of $100.00 must be deposited into this account at time of opening. "
        "Please choose an existing account to transfer funds into the new account."
    )
    assert _is_page_wide_validation_message("You must select an existing account first")
    # a plain amount-min on the field itself is still field-level
    assert not _is_page_wide_validation_message("Amount must be at least $100")

