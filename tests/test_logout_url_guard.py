import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.classifiers import is_logout_url  # noqa: E402


def test_query_param_logout_is_caught():
    # agilefant self-logout loop source: token skip-lists (matched on text/selector)
    # miss this because the target is a query param.
    assert is_logout_url("http://localhost:3204/agilefant/login.jsp?logout=1")
    assert is_logout_url("/app?action=logout")
    assert is_logout_url("/site?do=logoff")


def test_path_and_framework_logout_is_caught():
    assert is_logout_url("/logout")
    assert is_logout_url("/auth/signout")
    assert is_logout_url("https://x/account/sign-out")
    assert is_logout_url("/j_spring_security_logout")
    assert is_logout_url("/user/log-out")


def test_login_and_unrelated_urls_are_not_logout():
    # login must NOT be treated as logout (needed for auth)
    assert not is_logout_url("http://localhost:3204/agilefant/login.jsp")
    assert not is_logout_url("/login")
    assert not is_logout_url("/dashboard")
    assert not is_logout_url("/blog/out-there")   # "log/out" across a slug, not logout
    assert not is_logout_url("/catalogout")       # no boundary before 'logout'
    assert not is_logout_url("")
