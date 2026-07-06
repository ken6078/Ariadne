import unittest

from agent_framework import (
    ActionCommand,
    ActionResult,
    BrowserPort,
    LLMPort,
    PageAnalysisRequest,
    PageAnalysisResult,
)


class StubBrowser(BrowserPort):
    def execute(self, action: ActionCommand) -> ActionResult:
        return ActionResult(
            success=True,
            observation=f"executed:{action.action_name}",
            produced_resources=[{"type": "page_opened", "data": {"goal": action.goal_id}}],
        )

    def observe_state(self) -> dict:
        return {
            "url": "https://example.com",
            "html": "<html></html>",
            "status_code": 200,
        }


class StubLLM(LLMPort):
    def analyze_page(self, request: PageAnalysisRequest) -> PageAnalysisResult:
        return PageAnalysisResult(
            summary=f"analyzed:{request.url}",
            detected_elements=[{"role": "input", "name": "name"}],
            candidate_actions=[{"action": "fill", "target": "name"}],
        )


class TestPorts(unittest.TestCase):
    def test_browser_port_contract(self):
        browser = StubBrowser()
        result = browser.execute(
            ActionCommand(goal_id="open_page", action_name="navigate", params={"url": "https://example.com"})
        )
        state = browser.observe_state()

        self.assertTrue(result.success)
        self.assertIn("executed:navigate", result.observation)
        self.assertEqual(result.produced_resources[0]["type"], "page_opened")
        self.assertEqual(state["url"], "https://example.com")

    def test_llm_port_contract(self):
        llm = StubLLM()
        result = llm.analyze_page(
            PageAnalysisRequest(
                url="https://example.com",
                html="<html></html>",
                objective="fill form",
            )
        )

        self.assertIn("analyzed:https://example.com", result.summary)
        self.assertEqual(result.detected_elements[0]["role"], "input")
        self.assertEqual(result.candidate_actions[0]["action"], "fill")


if __name__ == "__main__":
    unittest.main()
