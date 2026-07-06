#!/usr/bin/env python
"""
Example usage of PlaywrightAuditor in a real scenario.
Demonstrates dual-channel monitoring for action verification.
"""

import sys
from pathlib import Path

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))

from agent_framework import PlaywrightAuditor, PlanningStatus
from agent_framework.core import ActionIntent


def example_login_flow_success():
    """Successful login with network + visual confirmation."""
    auditor = PlaywrightAuditor(timeout_ms=5000)
    
    # Action intent from LLM
    intent = ActionIntent(
        action_type="submit_login",
        target_locator="#login-btn",
        parameters={"username": "user@example.com", "password": "secure_pass"},
    )
    
    # Browser state captured during execution
    browser_state = {
        # Network path: API responded with 200
        "network_response": {
            "url": "https://api.example.com/auth/login",
            "status_code": 200,
            "text": '{"token": "jwt_token_here", "user_id": 12345, "email": "user@example.com"}',
            "headers": {"content-type": "application/json"},
        },
        # Visual path: Page redirected to dashboard
        "page_text": "Welcome back! You have successfully logged in to your dashboard.",
        "url": "https://example.com/dashboard",
    }
    
    # Audit the action
    status = auditor.audit_action(browser_state, intent)
    
    print(f"✓ Login Success Flow")
    print(f"  Status: {status}")
    print(f"  Decision Reason: {auditor.get_audit_context().decision_reason}")
    assert status == PlanningStatus.SUCCESS


def example_login_flow_wrong_password():
    """Failed login due to incorrect password."""
    auditor = PlaywrightAuditor(timeout_ms=5000)
    
    intent = ActionIntent(
        action_type="submit_login",
        target_locator="#login-btn",
        parameters={"username": "user@example.com", "password": "wrong_pass"},
    )
    
    browser_state = {
        # Network path: API returns 401
        "network_response": {
            "url": "https://api.example.com/auth/login",
            "status_code": 401,
            "text": '{"error": "Unauthorized", "message": "Incorrect password provided", "code": "WRONG_PASSWORD"}',
            "headers": {"content-type": "application/json"},
        },
        # Visual path: Error message displayed
        "page_text": "Error: Incorrect password provided. Please try again.",
        "url": "https://example.com/login",
    }
    
    status = auditor.audit_action(browser_state, intent)
    error_context = auditor.get_error_context()
    
    print(f"\n✗ Login Failure (Wrong Password)")
    print(f"  Status: {status}")
    print(f"  Error Label: {error_context.get('error_label')}")
    print(f"  Recovery Suggestion: {error_context.get('missing_resource_suggestion')}")
    assert status == PlanningStatus.FAILED
    assert error_context.get("error_label") == "WRONG_PASSWORD"
    assert error_context.get("missing_resource_suggestion") == "PASSWORD_RECOVERY_TASK"


def example_login_flow_account_locked():
    """Failed due to account being locked."""
    auditor = PlaywrightAuditor(timeout_ms=5000)
    
    intent = ActionIntent(
        action_type="submit_login",
        target_locator="#login-btn",
        parameters={"username": "locked_user@example.com", "password": "any_pass"},
    )
    
    browser_state = {
        # Visual path dominates when Network path unavailable
        "page_text": "Your account has been locked due to multiple failed login attempts. Please contact support.",
        "url": "https://example.com/login",
    }
    
    status = auditor.audit_action(browser_state, intent)
    error_context = auditor.get_error_context()
    
    print(f"\n✗ Login Failure (Account Locked)")
    print(f"  Status: {status}")
    print(f"  Error Label: {error_context.get('error_label')}")
    print(f"  Recovery Suggestion: {error_context.get('missing_resource_suggestion')}")
    assert status == PlanningStatus.FAILED
    assert error_context.get("error_label") == "ACCOUNT_LOCKED"


def example_registration_flow_already_exists():
    """Registration fails because email already registered."""
    auditor = PlaywrightAuditor(timeout_ms=5000)
    
    intent = ActionIntent(
        action_type="submit_registration",
        target_locator="#signup-btn",
        parameters={"email": "existing@example.com", "password": "new_pass"},
    )
    
    browser_state = {
        "network_response": {
            "url": "https://api.example.com/auth/register",
            "status_code": 409,
            "text": '{"error": "Account already exists", "message": "This email is already registered"}',
            "headers": {},
        },
        "page_text": "This email address is already registered. Did you mean to log in instead?",
        "url": "https://example.com/signup",
    }
    
    status = auditor.audit_action(browser_state, intent)
    error_context = auditor.get_error_context()
    
    print(f"\n✗ Registration Failure (Already Exists)")
    print(f"  Status: {status}")
    print(f"  Error Label: {error_context.get('error_label')}")
    print(f"  Recovery Suggestion: {error_context.get('missing_resource_suggestion')}")
    assert status == PlanningStatus.FAILED
    assert error_context.get("error_label") == "ALREADY_EXISTS"


def example_timeout_flow():
    """Action times out with no signal response."""
    auditor = PlaywrightAuditor(timeout_ms=5000)
    
    intent = ActionIntent(
        action_type="submit_form",
        target_locator="#submit-btn",
        parameters={"field": "value"},
    )
    
    browser_state = {
        "timeout": True,  # No response within 5 seconds
    }
    
    status = auditor.audit_action(browser_state, intent)
    context = auditor.get_audit_context()
    
    print(f"\n⏱ Timeout Flow")
    print(f"  Status: {status}")
    print(f"  Decision: {context.decision_reason}")
    assert status == PlanningStatus.FAILED
    assert context.timeout_occurred


if __name__ == "__main__":
    print("PlaywrightAuditor - Dual-Channel Signal Detection Examples")
    print("=" * 60)
    
    example_login_flow_success()
    example_login_flow_wrong_password()
    example_login_flow_account_locked()
    example_registration_flow_already_exists()
    example_timeout_flow()
    
    print("\n" + "=" * 60)
    print("All examples completed successfully! ✓")
    print("\nPlaywrightAuditor Features Demonstrated:")
    print("✓ Network Path: HTTP response status/code parsing")
    print("✓ Visual Path: DOM text keyword detection")
    print("✓ Dual-path decision logic with priority handling")
    print("✓ Error classification aligned with resource labels")
    print("✓ Recovery resource suggestion generation")
    print("✓ Timeout handling for long-running operations")
    print("✓ Headless/Docker environment compatibility")
