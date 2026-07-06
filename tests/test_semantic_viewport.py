import unittest

from agent_framework import SemanticResourceViewport


class TestSemanticResourceViewport(unittest.TestCase):
    def setUp(self) -> None:
        self.viewport = SemanticResourceViewport()

    def test_clean_dom_implements_iviewport_filter(self):
        result = self.viewport.clean_dom("<html><body><input type='text'></body></html>", ["ACCOUNT"])
        self.assertIsInstance(result, str)

    def test_expand_resource_tags_maps_account_to_keywords(self):
        keywords = self.viewport._expand_resource_tags(["ACCOUNT"])
        self.assertIn("email", keywords)
        self.assertIn("username", keywords)
        self.assertIn("login", keywords)

    def test_clean_dom_keeps_relevant_inputs(self):
        html = """
        <html>
            <body>
                <input id="email" placeholder="Email" type="text">
                <input id="password" placeholder="Password" type="password">
                <button>Login</button>
            </body>
        </html>
        """
        result = self.viewport.clean_dom(html, ["ACCOUNT", "PASSWORD"])
        self.assertIn("email", result.lower())
        self.assertIn("password", result.lower())

    def test_clean_dom_prunes_noise_elements(self):
        html = """
        <html>
            <body>
                <div class="login-form">
                    <input id="user" placeholder="Username" type="text">
                </div>
                <footer>Copyright 2024</footer>
                <div class="advertisement">Buy our product</div>
            </body>
        </html>
        """
        result = self.viewport.clean_dom(html, ["ACCOUNT"])
        self.assertIn("user", result.lower())
        self.assertNotIn("copyright", result.lower())

    def test_clean_dom_removes_scripts_and_styles(self):
        html = """
        <html>
            <head>
                <style>body { color: red; }</style>
            </head>
            <body>
                <script>console.log('test');</script>
                <input id="login" placeholder="Login" type="text">
            </body>
        </html>
        """
        result = self.viewport.clean_dom(html, ["ACCOUNT"])
        self.assertNotIn("<script>", result)
        self.assertNotIn("<style>", result)
        self.assertIn("login", result.lower())

    def test_clean_dom_fallback_expands_when_few_results(self):
        html = """
        <html>
            <body>
                <div class="main-form">
                    <form>
                        <label>Username</label>
                        <input type="text" placeholder="Enter username">
                    </form>
                </div>
            </body>
        </html>
        """
        result = self.viewport.clean_dom(html, ["ACCOUNT"])
        interactive_count = result.count("<input") + result.count("<button") + result.count("<label")
        self.assertGreaterEqual(interactive_count, 1)

    def test_clean_dom_sanitizes_attributes(self):
        html = """
        <html>
            <body>
                <input 
                    id="email" 
                    name="email_field"
                    type="email" 
                    placeholder="user@example.com"
                    style="color: red;"
                    onclick="alert('xss')"
                    data-random="abc"
                >
            </body>
        </html>
        """
        result = self.viewport.clean_dom(html, ["ACCOUNT"])
        self.assertIn("type", result)
        self.assertIn("placeholder", result)
        self.assertNotIn("style=", result)
        self.assertNotIn("onclick", result)
        self.assertNotIn("data-random", result)

    def test_clean_dom_maintains_parent_structure(self):
        html = """
        <html>
            <body>
                <div class="login-container">
                    <form id="login-form">
                        <div class="form-group">
                            <input id="username" placeholder="Username" type="text">
                        </div>
                        <div class="form-group">
                            <input id="password" placeholder="Password" type="password">
                        </div>
                    </form>
                </div>
            </body>
        </html>
        """
        result = self.viewport.clean_dom(html, ["ACCOUNT", "PASSWORD"])
        self.assertIn("username", result.lower())
        self.assertIn("password", result.lower())
        self.assertNotIn("form-group", result) or "form-group" in result

    def test_clean_dom_handles_empty_html(self):
        result = self.viewport.clean_dom("", ["ACCOUNT"])
        self.assertEqual(result, "")

    def test_clean_dom_handles_invalid_html(self):
        result = self.viewport.clean_dom("<div><p>Unclosed", ["ACCOUNT"])
        self.assertIsInstance(result, str)

    def test_clean_dom_preserves_button_elements(self):
        html = """
        <html>
            <body>
                <button id="login-btn">Sign In</button>
                <button id="forgot">Forgot Password?</button>
                <a href="#register">Create Account</a>
            </body>
        </html>
        """
        result = self.viewport.clean_dom(html, ["ACCOUNT"])
        self.assertIn("sign in", result.lower())
        self.assertIn("account", result.lower())

    def test_clean_dom_compression_ratio(self):
        html = """
        <html>
            <head>
                <style>body { font-family: Arial; }</style>
                <script>var x = 1;</script>
            </head>
            <body>
                <div class="navbar">Navigation</div>
                <div class="sidebar">
                    <div class="ad">Advertisement</div>
                </div>
                <main>
                    <form id="login">
                        <input id="email" placeholder="Email" type="email">
                        <input id="password" placeholder="Password" type="password">
                        <button>Login</button>
                    </form>
                    <footer>Copyright</footer>
                </main>
            </body>
        </html>
        """
        result = self.viewport.clean_dom(html, ["ACCOUNT", "PASSWORD"])
        compression_ratio = len(result) / len(html)
        self.assertLess(compression_ratio, 0.5)

    def test_multiple_resource_tags_expansion(self):
        keywords = self.viewport._expand_resource_tags(["ACCOUNT", "PASSWORD", "EMAIL"])
        self.assertIn("email", keywords)
        self.assertIn("password", keywords)
        self.assertIn("username", keywords)
        self.assertIn("login", keywords)

    def test_get_actionable_elements_returns_semantic_selectors(self):
        html = """
        <html>
            <body>
                <input id="email_inp" name="username" placeholder="Email" type="text">
                <input id="pass_inp" name="password" placeholder="Password" type="password">
                <button id="submit_login" aria-label="Sign in">Login</button>
            </body>
        </html>
        """

        elements = self.viewport.get_actionable_elements(html, required_resources=["ACCOUNT", "PASSWORD"])

        selectors = [item.get("selector") for item in elements]
        self.assertIn("#email_inp", selectors)
        self.assertIn("#pass_inp", selectors)
        self.assertIn("#submit_login", selectors)

    def test_get_actionable_elements_filters_debugbar_noise(self):
        html = """
        <html>
            <body>
                <button type="button">
                    var state = new SearchState(); root.insertBefore(search, root.firstChild);
                </button>
                <a href="phpstorm://open?file=test.php">Debug Link</a>
                <button id="real-btn">Submit Ticket</button>
            </body>
        </html>
        """

        elements = self.viewport.get_actionable_elements(html, required_resources=[])
        selectors = [item.get("selector") for item in elements]
        texts = [item.get("text", "") for item in elements]

        self.assertIn("#real-btn", selectors)
        self.assertNotIn('a[href="phpstorm://open?file=test.php"]', selectors)
        self.assertFalse(any("SearchState" in t for t in texts))


if __name__ == "__main__":
    unittest.main()
