from aiguide_standalone.core.bdd_workflow_planner import plan_bdd_workflows


def test_bdd_workflow_planner_generates_scenario_from_graph_and_form_controls():
    graph_context = {
        "current_url": "http://localhost:3201/#/admin/invitation-edit",
        "current_family": "/admin/invitation-edit",
        "loop_risk": "low",
        "productive_families": [
            {"url": "http://localhost:3201/#/admin/right-edit", "family": "/admin/right-edit"},
            {"url": "http://localhost:3201/#/admin/users", "family": "/admin/users"},
        ],
        "frontier_hints": [
            {
                "url": "http://localhost:3201/#/admin/rights/abc123def456",
                "family": "/admin/rights/:token",
                "max_element_count": 10,
            }
        ],
    }
    structured_snapshot = {
        "page_type": "GENERIC_FORM",
        "element_count": 2,
        "elements": [
            {
                "selector": "#emails",
                "tag": "textarea",
                "text": "",
                "disabled": False,
            },
            {
                "selector": "form button:nth-of-type(1)",
                "tag": "button",
                "text": "Send invitations",
                "disabled": False,
            },
        ],
    }

    plans = plan_bdd_workflows(
        graph_context=graph_context,
        structured_snapshot=structured_snapshot,
        current_url="http://localhost:3201/#/admin/invitation-edit",
    )

    assert plans
    first = plans[0].to_dict()
    assert "scenario" in first
    assert first["given"]
    assert first["when"]
    assert first["then"]
    assert first["testcase_steps"]
    assert first["next_actions"]
    assert any(action["kind"] == "bdd_commit" for action in first["next_actions"])
    assert any(step.get("expected_signal") for step in first["testcase_steps"])


def test_bdd_workflow_planner_uses_frontier_when_no_commit_control_exists():
    graph_context = {
        "current_url": "http://localhost:3201/#/home",
        "current_family": "/home",
        "frontier_hints": [
            {
                "url": "http://localhost:3201/#/account/requests",
                "family": "/account/requests",
                "max_element_count": 12,
            }
        ],
    }

    plans = plan_bdd_workflows(
        graph_context=graph_context,
        structured_snapshot={"page_type": "GENERIC", "elements": []},
        current_url="http://localhost:3201/#/home",
        enable_logic_templates=False,
    )

    assert plans
    actions = plans[0].to_dict()["next_actions"]
    assert actions[0]["kind"] == "bdd_frontier"
    assert actions[0]["action_name"] == "navigate"
    assert plans[0].to_dict()["testcase_steps"][0]["target"] == actions[0]["target"]


def test_bdd_logic_templates_guess_account_request_task_from_role_and_frontier():
    graph_context = {
        "current_url": "http://localhost:3201/#/account/requests",
        "current_family": "/account/requests",
        "frontier_hints": [
            {
                "url": "http://localhost:3201/#/account/requests/absence-edit",
                "family": "/account/requests/absence-edit",
                "max_element_count": 10,
            }
        ],
    }

    plans = plan_bdd_workflows(
        graph_context=graph_context,
        structured_snapshot={"page_type": "GENERIC", "elements": []},
        current_url="http://localhost:3201/#/account/requests",
        current_role="account",
    )

    assert plans
    first = plans[0].to_dict()
    assert "account request" in first["scenario"].lower()
    assert "unfinished request" in first["motivation"].lower()
    assert first["next_actions"][0]["kind"] == "bdd_logic_frontier"
    assert first["next_actions"][0]["target"].endswith("#/account/requests/absence-edit")


def test_bdd_logic_templates_add_dependency_motivation_for_account_absence_form():
    structured_snapshot = {
        "page_type": "GENERIC_FORM",
        "elements": [
            {"selector": "#adbsenceBeginDate", "tag": "input", "id": "adbsenceBeginDate"},
            {"selector": "#absenceBeginHour", "tag": "input", "id": "absenceBeginHour"},
            {"selector": "#adbsenceEndDate", "tag": "input", "id": "adbsenceEndDate"},
            {"selector": "#absenceEndHour", "tag": "input", "id": "absenceEndHour"},
            {"selector": "button.continue", "tag": "button", "text": "Continue"},
        ],
    }

    plans = plan_bdd_workflows(
        graph_context={"current_family": "/account/requests/absence-edit"},
        structured_snapshot=structured_snapshot,
        current_url="http://localhost:3201/#/account/requests/absence-edit",
        current_role="account",
    )

    assert plans
    first = plans[0].to_dict()
    assert first["feature"] == "Account absence request"
    assert "date/hour dependencies" in first["motivation"]
    assert first["next_actions"][0]["kind"] == "bdd_logic_commit"
    assert first["next_actions"][0]["target"] == "button.continue"


def test_bdd_logic_templates_can_be_disabled_for_ablation():
    plans = plan_bdd_workflows(
        graph_context={
            "current_url": "http://localhost:3201/#/account/requests",
            "frontier_hints": [
                {"url": "http://localhost:3201/#/account/requests/absence-edit", "family": "/account/requests/absence-edit"}
            ],
        },
        structured_snapshot={"page_type": "GENERIC", "elements": []},
        current_url="http://localhost:3201/#/account/requests",
        current_role="account",
        enable_logic_templates=False,
    )

    assert plans
    assert all(action["kind"] != "bdd_logic_frontier" for plan in plans for action in plan.to_dict()["next_actions"])
