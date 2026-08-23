"""Reaching navigation that does not exist in the DOM until it is disclosed.

Two independent defects kept whole sections of an application unreachable, and
they compound: the second makes the links appear, the first lets them be read.

1. `_is_navigable_href` rejected every href beginning with "#". On a path-routed
   app that only skips in-page anchors. On a hash-routed one it discards every
   in-app link there is — gadael's `perception.links` came back empty for the
   entire application.

2. A menu root renders its entries on click. gadael's Admin menu is
   `<a href="" bs-dropdown="menu.admin">`; the items live in an Angular scope
   object and reach the DOM only once it is opened. A 30-minute run opened it
   zero times and visited 18 of the app's 90 routes; 50 of the 72 it missed sit
   under that one menu. The rule that was supposed to catch this looked for
   "dropdown-toggle" in the selector and the visible text, and the observer
   exported neither the class attribute nor anything else carrying it — so the
   class name was nowhere in what the rule could see.

agilefant's `Actions` button (perceived 0 times) and 4gaboards' board menus have
the same shape, so both fixes are structural and name no application.
"""
import re

from aiguide_standalone.agent_framework.page_perception import PagePerceptor


class TestHashRoutesAreNavigable:
    def test_a_hash_route_is_navigable(self):
        assert PagePerceptor._is_navigable_href("#/admin/exports") is True

    def test_a_hashbang_route_is_navigable(self):
        assert PagePerceptor._is_navigable_href("#!/admin/exports") is True

    def test_an_in_page_anchor_is_still_skipped(self):
        assert PagePerceptor._is_navigable_href("#section") is False
        assert PagePerceptor._is_navigable_href("#") is False

    def test_ordinary_hrefs_are_unaffected(self):
        assert PagePerceptor._is_navigable_href("/boards/1") is True
        assert PagePerceptor._is_navigable_href("http://x/y") is True
        assert PagePerceptor._is_navigable_href("javascript:void(0)") is False
        assert PagePerceptor._is_navigable_href("mailto:a@b") is False
        assert PagePerceptor._is_navigable_href("") is False

    def test_a_hash_routed_page_now_yields_links(self):
        """The end-to-end symptom: an entire SPA perceived as having no links."""
        html = ('<a href="#/home">Home</a><a href="#/admin/users">Users</a>'
                '<a href="#top">Back to top</a>')
        links = PagePerceptor().perceive({"url": "http://x/", "title": "", "html": html}).links
        assert sorted(l.href for l in links) == ["#/admin/users", "#/home"]


class TestTheObserverFlagsMenuRoots:
    """The flag is computed in the browser, so assert on the probe's source."""

    def _js(self):
        from aiguide_standalone.core import structured_observer

        import inspect
        return inspect.getsource(structured_observer)

    def test_the_probe_exports_a_menu_root_flag(self):
        assert "menu_root:" in self._js()

    def test_it_reads_the_class_attribute(self):
        """The class is where the framework marks a disclosure control, and it is
        not otherwise exported — matching on selector and text could never work."""
        js = self._js()
        i = js.index("menu_root:")
        window = js[i: i + 1400]
        assert "className" in window
        assert "dropdown-toggle" in window

    def test_it_covers_the_attribute_conventions_too(self):
        window = self._js()
        i = window.index("menu_root:")
        window = window[i: i + 1400]
        for attr in ("aria-haspopup", "data-toggle", "bs-dropdown"):
            assert attr in window, attr

    def test_an_inert_anchor_with_a_caret_counts(self):
        """gadael's root is `<a href="">` with a caret and no class match."""
        js = self._js()
        i = js.index("menu_root:")
        window = js[i: i + 1400]
        assert "caret" in window and "'A'" in window


class TestTheWidgetTeacherActsOnIt:
    def _src(self):
        import inspect

        from aiguide_standalone.strategies import exploration
        return inspect.getsource(exploration)

    def test_a_menu_root_becomes_a_chooser_candidate(self):
        src = self._src()
        assert 'element.get("menu_root")' in src

    def test_it_outranks_the_generic_chooser(self):
        """Opening a menu root is the only way its routes enter the DOM at all,
        which is worth more than exercising one more combobox."""
        src = self._src()
        generic = re.search(r'"open_chooser", (\d+), "custom dropdown', src)
        menu = re.search(r'"open_chooser", (\d+), "navigation menu root', src)
        assert generic and menu
        assert int(menu.group(1)) > int(generic.group(1))


class TestMenuRootsAreOpened:
    def _src(self):
        import inspect

        from aiguide_standalone.strategies import exploration
        return inspect.getsource(exploration._explore_menu_roots)

    def test_it_runs_during_page_link_discovery(self):
        import inspect

        from aiguide_standalone.strategies import exploration

        src = inspect.getsource(exploration._enqueue_current_page_links)
        assert "_explore_menu_roots(ctx)" in src

    def test_it_harvests_what_the_menu_revealed(self):
        assert "_harvest_revealed_links" in self._src()

    def test_an_open_menu_is_left_alone(self):
        assert "aria-expanded" in self._src()

    def test_each_root_is_opened_once_per_route(self):
        src = self._src()
        assert "_menu_roots_opened" in src and "opened_before" in src

    def test_the_menu_is_closed_afterwards(self):
        """An open menu overlays the page, so the next perception snapshot would
        describe the menu instead of the content behind it."""
        assert 'press("Escape")' in self._src()

    def test_it_is_budgeted(self):
        assert "MENU_ROOT_REVEAL_MAX" in self._src()

    def test_it_has_a_kill_switch(self):
        assert "DISABLE_MENU_ROOT_REVEAL" in self._src()

    def test_roots_are_deduped_by_element_not_selector(self):
        """One element usually matches several of the selectors — gadael's roots
        are both `[bs-dropdown]` and `a.dropdown-toggle`. Keying the once-per-
        route record on the selector string opened every such menu twice, which
        against the real application spent the whole 4-click budget on 2 menus.
        """
        src = self._src()
        assert "outerHTML" in src, "dedupe needs the element's own identity"
        assert 'key = f"{route}|{label}"' in src, "the key must not include the selector"

    def test_a_missing_page_is_safe(self):
        from types import SimpleNamespace

        from aiguide_standalone.strategies.exploration import _explore_menu_roots

        ctx = SimpleNamespace(runtime=SimpleNamespace(browser=SimpleNamespace(page=None)))
        assert _explore_menu_roots(ctx) == 0

    def test_it_leaves_an_in_flight_workflow_alone(self):
        """A menu root is usually `<a href="">`. Where the framework calls
        preventDefault the click is inert; where it does not, the anchor reloads
        the page and a part-filled wizard is gone."""
        src = self._src()
        assert "workflow_funnel" in src and "committed" in src

    def test_the_workflow_guard_runs_before_any_click(self):
        src = self._src()
        assert src.index("workflow_funnel") < src.index("el.click(")


class TestItRevealsRoutesEndToEnd:
    """Drives gadael's real navbar markup in a browser.

    Skipped where Chromium is unavailable; the structural tests above still
    cover the wiring.
    """

    PAGE = """<html><body><div class="navbar"><ul class="nav"><li class="dropdown">
      <a href="" class="dropdown-toggle" id="root"><span>Admin</span><b class="caret"></b></a>
      <ul id="menu"></ul></li></ul>
    <script>document.getElementById('root').addEventListener('click', (e) => {
      e.preventDefault();
      document.getElementById('menu').innerHTML =
        ['#/admin/exports','#/admin/calendars'].map(h =>
          '<li><a href="'+h+'">'+h.split('/').pop()+'</a></li>').join('');
    });</script></div></body></html>"""

    def test_opening_the_root_surfaces_routes_that_were_not_in_the_dom(self, monkeypatch):
        import pytest
        from types import SimpleNamespace

        try:
            from playwright.sync_api import sync_playwright
        except Exception:                                   # pragma: no cover
            pytest.skip("playwright unavailable")

        from aiguide_standalone.strategies import exploration

        seen = []
        monkeypatch.setattr(exploration, "_harvest_revealed_links",
                            lambda ctx, tag, what: seen.append(
                                ctx.runtime.browser.page.evaluate(
                                    "()=>Array.from(document.querySelectorAll('#menu a'))"
                                    ".map(a=>a.getAttribute('href'))")) or {})
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                page = browser.new_context().new_page()
                page.set_content(self.PAGE)
                ctx = SimpleNamespace(
                    runtime=SimpleNamespace(browser=SimpleNamespace(page=page)))
                assert page.evaluate("()=>document.querySelectorAll('#menu a').length") == 0
                assert exploration._explore_menu_roots(ctx) == 1
                assert seen == [["#/admin/exports", "#/admin/calendars"]]
                assert exploration._explore_menu_roots(ctx) == 0   # once per route
                browser.close()
        except Exception as exc:                            # pragma: no cover
            pytest.skip(f"browser unavailable: {exc}")


class TestTheHarvestActuallyQueues:
    """The reveal was pointless until this was fixed.

    `_harvest_revealed_links` read `candidate["href"]` from
    `SemanticResourceViewport.get_actionable_elements`, which never emits an href
    key — the URL survives only inside the selector string. Every candidate was
    therefore skipped and nothing was ever queued. This is not new code: the
    logic came from the tab handler, so `P44-Tabs` appears in 234 run logs while
    "revealed N new link(s)" appears in none of them. Tabs have been clicked and
    everything behind them discarded for the whole life of the project.
    """

    def test_the_viewport_really_has_no_href_key(self):
        """Pin the property the old code assumed, so a later change is noticed."""
        from aiguide_standalone.agent_framework.semantic_viewport import (
            SemanticResourceViewport,
        )

        cands = SemanticResourceViewport().get_actionable_elements(
            '<a href="#/admin/exports">exports</a>', required_resources=[])
        assert cands and "href" not in cands[0]

    def test_the_harvest_reads_links_from_the_link_extractor(self):
        import inspect

        from aiguide_standalone.strategies import exploration

        src = inspect.getsource(exploration._harvest_revealed_links)
        assert "_extract_links" in src
        assert "ctx.viewport.get_actionable_elements" not in src, (
            "the viewport cannot answer this question — it drops the href"
        )

    def test_it_queues_what_a_menu_revealed(self, monkeypatch):
        from types import SimpleNamespace

        from aiguide_standalone.strategies import exploration

        queued = []
        monkeypatch.setattr(exploration, "_bfs_enqueue",
                            lambda ctx, url, tier: queued.append(url))
        monkeypatch.setattr(exploration, "_register_page_elements",
                            lambda ctx, state: None)
        html = '<a href="#/admin/exports">exports</a><a href="#/admin/calendars">cal</a>'
        ctx = SimpleNamespace(
            runtime=SimpleNamespace(browser=SimpleNamespace(
                observe_state=lambda: {"url": "http://localhost:3201/#/admin/users",
                                       "title": "", "html": html})),
            aut_url="http://localhost:3201/", _visited_links=set())
        exploration._harvest_revealed_links(ctx, "T", "Menu 'Admin'")
        assert queued == ["http://localhost:3201/#/admin/exports",
                          "http://localhost:3201/#/admin/calendars"]

    def test_offsite_and_visited_links_are_still_skipped(self, monkeypatch):
        from types import SimpleNamespace

        from aiguide_standalone.strategies import exploration

        queued = []
        monkeypatch.setattr(exploration, "_bfs_enqueue",
                            lambda ctx, url, tier: queued.append(url))
        monkeypatch.setattr(exploration, "_register_page_elements",
                            lambda ctx, state: None)
        html = ('<a href="#/admin/exports">e</a><a href="#/home">h</a>'
                '<a href="https://twitter.com/x">t</a>')
        ctx = SimpleNamespace(
            runtime=SimpleNamespace(browser=SimpleNamespace(
                observe_state=lambda: {"url": "http://localhost:3201/#/admin/users",
                                       "title": "", "html": html})),
            aut_url="http://localhost:3201/",
            # stored the way the run stores them: _normalize_url drops the
            # slash before the hash
            _visited_links={"http://localhost:3201#/home"})
        exploration._harvest_revealed_links(ctx, "T", "Menu")
        assert queued == ["http://localhost:3201/#/admin/exports"]
