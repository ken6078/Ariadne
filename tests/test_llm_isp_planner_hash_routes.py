from aiguide_standalone.core.llm_service import LLMISPPlanner


def test_llm_isp_planner_preserves_spa_hash_routes():
    planner = LLMISPPlanner(llm_service=None)

    planner.record_page_visit(
        url="http://localhost:3201/#/admin/users",
        title="Users",
        fields=[{"semantic_role": "EMAIL", "html_type": "text", "label_text": "Email"}],
        visible_text="Users",
        step=1,
        background=False,
    )
    planner.record_page_visit(
        url="http://localhost:3201/#/admin/invitation-edit",
        title="Invitation",
        fields=[{"semantic_role": "EMAIL", "html_type": "textarea", "label_text": "Emails"}],
        visible_text="Invitation",
        step=2,
        background=False,
    )

    assert len(planner._page_forms) == 2
    keys = set(planner._page_forms)
    assert any(key.endswith("#/admin/users") for key in keys)
    assert any(key.endswith("#/admin/invitation-edit") for key in keys)
