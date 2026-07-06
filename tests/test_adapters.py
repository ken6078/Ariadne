import unittest

from agent_framework import (
    ActionSemantic,
    DOMParser,
    ElementSemantic,
    FailureTranslator,
    LLMResponseAdapter,
    ResourceMissingError,
    SemanticAnalyzer,
    WebPageAdapter,
)


class TestWebPageAdapter(unittest.TestCase):
    def test_dom_tree_to_actionable_elements_with_semantic_labels(self):
        adapter = WebPageAdapter()
        dom_tree = {
            "id": "root",
            "tag": "div",
            "children": [
                {
                    "id": "name-input",
                    "tag": "input",
                    "attributes": {"name": "username", "placeholder": "Type your name"},
                },
                {
                    "id": "submit-btn",
                    "tag": "button",
                    "text": "Submit",
                    "attributes": {"type": "submit"},
                },
            ],
        }

        elements = adapter.to_actionable_elements(dom_tree)
        by_id = {element.element_id: element for element in elements}

        self.assertIn("name-input", by_id)
        self.assertIn("submit-btn", by_id)
        self.assertEqual(by_id["name-input"].semantic, ElementSemantic.PRODUCER)
        self.assertEqual(by_id["submit-btn"].semantic, ElementSemantic.CONSUMER)

    def test_translate_playwright_error_to_resource_missing_error(self):
        adapter = WebPageAdapter()
        raw_error = Exception("Playwright TimeoutError: selector not found")

        translated = adapter.translate_tool_error(raw_error)

        self.assertIsInstance(translated, ResourceMissingError)
        self.assertEqual(translated.resource_type, "dom_element")
        self.assertIn("selector not found", str(translated))


class TestSemanticAnalyzer(unittest.TestCase):
    def test_semantic_analyzer_json_to_domain_action(self):
        analyzer = SemanticAnalyzer()
        llm_output = {
            "goal": "submit_form",
            "action": "fill",
            "target_locator": "#username",
            "params": {"value": "John"},
        }

        action = analyzer.to_action(llm_output)

        self.assertEqual(action.goal, "submit_form")
        self.assertEqual(action.action_type, "fill")
        self.assertEqual(action.target_locator, "#username")
        self.assertEqual(action.semantic, ActionSemantic.PRODUCER)


class TestDOMParser(unittest.TestCase):
    def test_dom_parser_html_to_state_node(self):
        parser = DOMParser()
        html = """
        <html><body>
          <input id='username' name='user_email' />
          <input id='password' name='password' />
          <button id='submit'>Submit</button>
        </body></html>
        """

        state = parser.parse(html=html, url="https://example.com/login")

        self.assertEqual(state.url, "https://example.com/login")
        self.assertTrue(len(state.ui_hash) > 0)
        resource_types = [resource.type for resource in state.captured_resources]
        self.assertIn("CREDENTIAL_USERNAME", resource_types)
        self.assertIn("CREDENTIAL_PASSWORD", resource_types)

    def test_dom_parser_ignores_dynamic_badge_and_counter_drift(self):
        parser = DOMParser()
        html_a = """
        <html><body>
          <nav>
            <a href="/users?page=1">Users 12</a>
            <button id="save-btn">Save (3)</button>
          </nav>
        </body></html>
        """
        html_b = """
        <html><body>
          <nav>
            <a href="/users?page=9">Users 48</a>
            <button id="save-btn">Save (9)</button>
          </nav>
        </body></html>
        """

        state_a = parser.parse(html=html_a, url="https://example.com/dashboard")
        state_b = parser.parse(html=html_b, url="https://example.com/dashboard")

        self.assertEqual(state_a.ui_hash, state_b.ui_hash)

    def test_dom_parser_detects_new_modal_controls_as_new_state(self):
        parser = DOMParser()
        base_html = """
        <html><body>
          <button id="new-post">New Post</button>
        </body></html>
        """
        modal_html = """
        <html><body>
          <button id="new-post">New Post</button>
          <form action="/posts">
            <input id="title" name="title" />
            <textarea id="body" name="body"></textarea>
            <button id="submit-post" type="submit">Create</button>
          </form>
        </body></html>
        """

        base_state = parser.parse(html=base_html, url="https://example.com/posts")
        modal_state = parser.parse(html=modal_html, url="https://example.com/posts")

        self.assertNotEqual(base_state.ui_hash, modal_state.ui_hash)

    def test_dom_parser_abstraction_signature_clusters_near_duplicate_urls(self):
        parser = DOMParser()
        html_a = """
        <html><body>
          <main>
            <a href="/user/vector/followers">Followers</a>
            <a href="/user/vector/topics">Topics</a>
            <input name="q" placeholder="Search" />
          </main>
        </body></html>
        """
        html_b = """
        <html><body>
          <main>
            <a href="/user/existing_user/followers">Followers</a>
            <a href="/user/existing_user/topics">Topics</a>
            <input name="q" placeholder="Search" />
          </main>
        </body></html>
        """

        sig_a = parser.abstraction_signature(html=html_a, url="https://example.com/user/vector")
        sig_b = parser.abstraction_signature(html=html_b, url="https://example.com/user/existing_user")

        self.assertEqual(sig_a, sig_b)


class TestFailureTranslator(unittest.TestCase):
    def test_failure_translator_to_causal_failure_signal(self):
        translator = FailureTranslator()
        signal = translator.to_failure_signal(
            Exception("Playwright Timeout: selector #submit not found"),
            failed_goal="submit_form",
        )

        self.assertEqual(signal.failed_goal, "submit_form")
        self.assertEqual(signal.missing_resource_type, "dom_element")
        self.assertIn("Timeout", signal.reason)


class TestLLMResponseAdapter(unittest.TestCase):
    def test_convert_json_to_command(self):
        adapter = LLMResponseAdapter()
        llm_output = '{"goal_id":"submit_form","action":"click","params":{"selector":"#submit"}}'

        command = adapter.to_command(llm_output)

        self.assertEqual(command.goal_id, "submit_form")
        self.assertEqual(command.action_name, "click")
        self.assertEqual(command.params["selector"], "#submit")

    def test_convert_natural_language_to_command(self):
        adapter = LLMResponseAdapter()
        command = adapter.to_command(
            "Please click the submit button now",
            default_goal_id="submit_form",
        )

        self.assertEqual(command.goal_id, "submit_form")
        self.assertEqual(command.action_name, "click")
        self.assertIn("click", command.params["target"].lower())


if __name__ == "__main__":
    unittest.main()
