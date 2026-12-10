"""Sitebrede controles van ronde 3 in ai_checks.py: robots.txt (T13.1–T13.3), http→https (T14.6)
en de responstijd voor AI-crawlers (P1.2). Alle verzoeken gaan naar een nagebootst transport."""
import unittest
from unittest.mock import patch

import httpx

from app.features.launch_checklist.services import ai_checks, bot_access, golive_probes
from app.features.launch_checklist.services.ai_checks import (
    UNSCORED_CHECKS,
    bot_response_time_check,
    follow_redirects,
    http_redirect_check,
    robots_redirects_check,
    robots_syntax_check,
    robots_syntax_problems,
    robots_unreachable_check,
    run_ai_checks,
    site_checks,
)
from app.features.launch_checklist.services.issues import generate_issues
from tests.test_ai_checks import BASE, SITEMAPS, home, llms_response

ORIGIN = "https://www.klant.nl"
NEW_KEYS = {"robots_unreachable", "robots_syntax", "robots_redirects", "http_redirect", "bot_response_time"}


def redirect(location, status=301):
    return httpx.Response(status, headers={"location": location})


def ok(text="ok", content_type="text/plain"):
    return httpx.Response(200, headers={"content-type": content_type}, text=text)


class FakeSite:
    """Nagebootste site: {url: response of callable(request)}; telt de verzoeken."""

    def __init__(self, routes):
        self.routes = routes
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        route = self.routes.get(str(request.url))
        if route is None:
            return httpx.Response(404, text="niet gevonden")
        return route(request) if callable(route) else route

    @property
    def transport(self):
        return httpx.MockTransport(self)


def safe():
    """Alle URL's als veilig behandelen (geen DNS-opvraag in tests)."""
    return (
        patch.object(ai_checks, "is_safe_external_url", return_value=True),
        patch.object(golive_probes, "is_safe_external_url", return_value=True),
        patch.object(bot_access, "is_safe_external_url", return_value=True),
    )


def with_client(site, run):
    p1, p2, p3 = safe()
    with p1, p2, p3, golive_probes.new_client(site.transport) as client:
        return run(client)


HEALTHY = {
    f"{ORIGIN}/robots.txt": ok("User-agent: *\nDisallow: /wp-admin/\n"),
    "http://www.klant.nl/": redirect(f"{ORIGIN}/"),
    f"{ORIGIN}/": ok("<html><body>Home</body></html>", "text/html"),
}


def by_key(checks):
    return {c["key"]: c for c in checks}


class RobotsUnreachableTest(unittest.TestCase):
    def test_5xx_is_error_with_crawl_warning(self):
        check = robots_unreachable_check(503, {"status": 503, "chain": []})
        self.assertEqual(check["status"], "error")
        self.assertIn("stilleggen", check["message"])
        self.assertEqual(check["details"], {"status": 503})

    def test_no_answer_is_error(self):
        check = robots_unreachable_check(None, {"status": None, "error": "ConnectTimeout", "chain": []})
        self.assertEqual((check["status"], check["details"]), ("error", {"status": None, "error": "ConnectTimeout"}))
        # Gaf de discovery geen antwoord maar de eigen proef wel, dan telt de proef.
        self.assertEqual(robots_unreachable_check(None, {"status": 200, "chain": []})["status"], "ok")

    def test_404_and_200_are_ok(self):
        for status in (200, 404):
            self.assertEqual(robots_unreachable_check(status, None)["status"], "ok", status)

    def test_redirect_loop_is_left_to_robots_redirects(self):
        self.assertIsNone(robots_unreachable_check(None, {"loop": True, "chain": [{}]}))

    def test_issue_replaces_robots_missing(self):
        checks = [
            {"key": "robots_txt", "label": "robots.txt", "status": "warning", "message": "Geen robots.txt gevonden (status 500)."},
            robots_unreachable_check(500, None),
        ]
        issues = {i["issue_type"]: i for i in generate_issues([], {"checks": checks})}
        self.assertNotIn("ai_robots_txt", issues)
        issue = issues["ai_robots_unreachable"]
        self.assertEqual((issue["severity"], issue["category"]), ("hoog", "techniek"))
        self.assertIn("200", issue["recommendation"])
        # Zonder fout blijft het gewone punt 'robots.txt ontbreekt'.
        checks[1] = robots_unreachable_check(404, None)
        self.assertIn("ai_robots_txt", {i["issue_type"] for i in generate_issues([], {"checks": checks})})


class RobotsSyntaxTest(unittest.TestCase):
    def test_problems_with_line_numbers(self):
        robots = (
            "# commentaar\n"
            "Disallow: /tmp/\n"            # 2: vóór de eerste User-agent
            "User-agent: *\n"
            "Disallow /wp-admin/\n"        # 4: geen dubbele punt
            "Noindex: /oud/\n"             # 5: onbekend veld
            "\n"
            "Allow: /wp-admin/admin-ajax.php  # ok\n"
            "Sitemap: https://www.klant.nl/sitemap.xml\n"
            "Crawl-delay: 5\n"
            "Content-Signal: search=yes, ai-train=no\n"
        )
        problems = robots_syntax_problems(robots)
        self.assertEqual([(p["line"], p["problem"]) for p in problems], [
            (2, "Disallow vóór de eerste User-agent"),
            (4, "geen dubbele punt"),
            (5, "onbekend veld 'noindex'"),
        ])
        check = robots_syntax_check(robots, 200, None)
        self.assertEqual(check["status"], "warning")
        self.assertIn("regel 2, 4, 5", check["message"])
        self.assertEqual(check["details"]["count"], 3)

    def test_valid_file(self):
        check = robots_syntax_check("User-agent: *\nDisallow:\n\nUser-agent: GPTBot\nDisallow: /\n", 200, None)
        self.assertEqual((check["status"], check["details"]["problems"]), ("ok", []))

    def test_html_instead_of_text(self):
        # De discovery bewaart geen HTML: status 200 zonder tekst.
        self.assertTrue(robots_syntax_check(None, 200, None)["details"]["html"])
        self.assertEqual(robots_syntax_check("<!DOCTYPE html><html><head>", 200, None)["status"], "warning")

    def test_no_robots_no_check(self):
        for status in (None, 404, 500):
            self.assertIsNone(robots_syntax_check(None, status, None), status)


class RobotsRedirectsTest(unittest.TestCase):
    def probe(self, routes):
        site = FakeSite(routes)
        return with_client(site, lambda c: follow_redirects(c, f"{ORIGIN}/robots.txt")), site

    def test_no_redirect_is_ok(self):
        probe, _site = self.probe(HEALTHY)
        check = robots_redirects_check(probe, ORIGIN)
        self.assertEqual((check["status"], check["details"]["hops"]), ("ok", 0))

    def test_loop_is_error(self):
        probe, site = self.probe({f"{ORIGIN}/robots.txt": redirect(f"{ORIGIN}/robots"),
                                  f"{ORIGIN}/robots": redirect(f"{ORIGIN}/robots.txt")})
        check = robots_redirects_check(probe, ORIGIN)
        self.assertEqual(check["status"], "error")
        self.assertIn("redirectloop", check["message"])
        self.assertEqual(len(site.requests), 2)

    def test_more_than_five_redirects_is_error(self):
        routes = {f"{ORIGIN}/robots.txt": redirect(f"{ORIGIN}/r1")}
        for i in range(1, 10):
            routes[f"{ORIGIN}/r{i}"] = redirect(f"{ORIGIN}/r{i + 1}")
        probe, site = self.probe(routes)
        check = robots_redirects_check(probe, ORIGIN)
        self.assertEqual(check["status"], "error")
        self.assertEqual(check["details"]["hops"], 6)
        self.assertEqual(len(site.requests), 6)
        # Vijf redirects mag nog.
        routes[f"{ORIGIN}/r5"] = ok("User-agent: *\n")
        probe, _ = self.probe(routes)
        self.assertEqual(robots_redirects_check(probe, ORIGIN)["status"], "ok")

    def test_other_domain_is_warning(self):
        probe, _ = self.probe({f"{ORIGIN}/robots.txt": redirect("https://cdn.anderdomein.nl/robots.txt"),
                               "https://cdn.anderdomein.nl/robots.txt": ok("User-agent: *\n")})
        check = robots_redirects_check(probe, ORIGIN)
        self.assertEqual(check["status"], "warning")
        self.assertIn("anderdomein.nl", check["message"])
        # http → https op hetzelfde domein is geen ander domein.
        probe, _ = self.probe({f"{ORIGIN}/robots.txt": redirect("https://klant.nl/robots.txt"),
                               "https://klant.nl/robots.txt": ok("User-agent: *\n")})
        self.assertEqual(robots_redirects_check(probe, ORIGIN)["status"], "ok")

    def test_no_answer_no_check(self):
        self.assertIsNone(robots_redirects_check({"chain": [], "error": "ConnectError"}, ORIGIN))
        self.assertIsNone(robots_redirects_check(None, ORIGIN))


class HttpRedirectTest(unittest.TestCase):
    def check(self, routes):
        site = FakeSite(routes)
        result = with_client(site, lambda c: golive_probes.follow(c, "http://www.klant.nl/"))
        return http_redirect_check(result, "www.klant.nl")

    def test_redirect_to_https_is_ok(self):
        self.assertEqual(self.check(HEALTHY)["status"], "ok")
        # Via http://klant.nl/ naar https: ook goed.
        routes = {"http://www.klant.nl/": redirect("http://klant.nl/"), "http://klant.nl/": redirect(f"{ORIGIN}/"),
                  f"{ORIGIN}/": ok()}
        self.assertEqual(self.check(routes)["status"], "ok")

    def test_http_page_without_redirect_is_error(self):
        check = self.check({"http://www.klant.nl/": ok("<html></html>", "text/html")})
        self.assertEqual(check["status"], "error")
        self.assertEqual(check["details"]["final_status"], 200)
        issue = generate_issues([], {"checks": [check]})[0]
        self.assertEqual((issue["issue_type"], issue["severity"], issue["category"]), ("ai_http_redirect", "hoog", "techniek"))
        self.assertIn("301", issue["recommendation"])

    def test_redirect_to_other_http_is_error(self):
        check = self.check({"http://www.klant.nl/": redirect("http://klant.nl/"), "http://klant.nl/": ok()})
        self.assertEqual(check["status"], "error")

    def test_no_answer_is_warning(self):
        def refuse(request):
            raise httpx.ConnectError("geweigerd", request=request)

        self.assertEqual(self.check({"http://www.klant.nl/": refuse})["status"], "warning")


class BotResponseTimeTest(unittest.TestCase):
    def measurement(self, browser, **bots):
        return {"url": f"{ORIGIN}/", "browser_ms": browser,
                "bots": [{"bot": bot, "status": 200, "ttfb_ms": ms} for bot, ms in bots.items()]}

    def test_slow_bot(self):
        check = bot_response_time_check(self.measurement(300, GPTBot=350, ClaudeBot=950))
        self.assertEqual(check["status"], "warning")
        self.assertEqual(check["details"]["slow"], ["ClaudeBot"])
        self.assertEqual(check["details"]["browser_ms"], 300)
        self.assertIn("ClaudeBot 950 ms", check["message"])
        issue = generate_issues([], {"checks": [check]})[0]
        self.assertEqual((issue["issue_type"], issue["severity"], issue["category"]),
                         ("ai_bot_response_time", "middel", "performance"))

    def test_more_than_twice_the_browser(self):
        check = bot_response_time_check(self.measurement(200, PerplexityBot=650))
        self.assertEqual((check["status"], check["details"]["slow"]), ("warning", ["PerplexityBot"]))

    def test_fast_or_noise_is_ok(self):
        self.assertEqual(bot_response_time_check(self.measurement(300, GPTBot=500, ClaudeBot=550))["status"], "ok")
        # Twee keer zo lang, maar maar 60 ms verschil: meetruis.
        self.assertEqual(bot_response_time_check(self.measurement(40, GPTBot=100))["status"], "ok")

    def test_nothing_to_compare(self):
        self.assertIsNone(bot_response_time_check(None))
        self.assertIsNone(bot_response_time_check(self.measurement(None, GPTBot=900)))
        self.assertIsNone(bot_response_time_check({"browser_ms": 100, "bots": [{"bot": "GPTBot", "ttfb_ms": None}]}))

    def test_measurement_uses_five_requests_and_skips_blocked_bots(self):
        def home_page(request):
            if "ClaudeBot" in request.headers.get("user-agent", ""):
                return httpx.Response(403, text="geblokkeerd")
            return ok("<html></html>", "text/html")

        site = FakeSite({f"{ORIGIN}/": home_page})
        with patch.object(bot_access, "is_safe_external_url", return_value=True):
            result = bot_access.measure_response_times(f"{ORIGIN}/", transport=site.transport)
        self.assertEqual(len(site.requests), 5)
        self.assertIsInstance(result["browser_ms"], int)
        bots = {b["bot"]: b for b in result["bots"]}
        self.assertEqual(set(bots), set(bot_access.TIMING_BOTS))
        self.assertIsNone(bots["ClaudeBot"]["ttfb_ms"])
        self.assertEqual(bots["ClaudeBot"]["status"], 403)
        self.assertIsInstance(bots["GPTBot" if "GPTBot" in bots else "OAI-SearchBot"]["ttfb_ms"], int)


class SiteChecksTest(unittest.TestCase):
    def run_site(self, routes, **kw):
        site = FakeSite(routes)
        p1, p2, p3 = safe()
        with p1, p2, p3:
            checks = site_checks(BASE, transport=site.transport, **{"robots_txt": "User-agent: *\n", "robots_status": 200, **kw})
        return by_key(checks), site

    def test_healthy_site(self):
        checks, site = self.run_site(HEALTHY)
        self.assertEqual({k: c["status"] for k, c in checks.items()}, {k: "ok" for k in NEW_KEYS})
        self.assertLessEqual(len(site.requests), 15)

    def test_failing_probe_does_not_break_the_scan(self):
        def crash(_request):
            raise RuntimeError("onverwacht")

        with self.assertLogs(ai_checks.logger, level="WARNING") as logs:
            checks, _ = self.run_site({f"{ORIGIN}/robots.txt": crash, "http://www.klant.nl/": crash,
                                       f"{ORIGIN}/": crash}, robots_txt=None, robots_status=None)
        self.assertEqual(len(logs.output), 3)
        # Alleen wat zonder proef te zeggen is: robots.txt gaf de scan geen antwoord.
        self.assertEqual(set(checks), {"robots_unreachable"})
        self.assertEqual(checks["robots_unreachable"]["status"], "error")

    def test_run_ai_checks_adds_them_outside_the_score(self):
        site = FakeSite({**HEALTHY, "http://www.klant.nl/": ok("<html></html>", "text/html")})
        original = ai_checks.site_checks

        def with_transport(*args, **kwargs):
            return original(*args, transport=site.transport, **kwargs)

        def run(site_checks_patch):
            p1, p2, p3 = safe()
            with p1, p2, p3, patch.object(ai_checks, "site_checks", **site_checks_patch), \
                    patch.object(ai_checks.httpx, "get", side_effect=llms_response("missing")):
                return run_ai_checks(base_url=BASE, robots_txt="User-agent: *\n", robots_status=200,
                                     sitemaps=SITEMAPS, records=[home()])

        result = run({"side_effect": with_transport})
        without = run({"return_value": []})
        self.assertTrue(NEW_KEYS <= {c["key"] for c in result["checks"]})
        self.assertEqual(by_key(result["checks"])["http_redirect"]["status"], "error")
        self.assertEqual(result["score"], without["score"])
        self.assertTrue(NEW_KEYS <= UNSCORED_CHECKS)
        issues = {i["issue_type"] for i in generate_issues([], result)}
        self.assertIn("ai_http_redirect", issues)


if __name__ == "__main__":
    unittest.main()
