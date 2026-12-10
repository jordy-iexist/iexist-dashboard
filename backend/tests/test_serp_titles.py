"""`facts["serp_title"]` (services/serp_titles.py): titels uit opgeslagen SERP's, op in-memory SQLite."""
import unittest
from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import (
    Base,
    CompetitorAnalysis,
    CompetitorAnalysisKeyword,
    CompetitorAnalysisPage,
    CompetitorMonitorRun,
    CustomerWebsite,
)
from app.features.launch_checklist.services.inventory import PageRecord, fill_from_html
from app.features.launch_checklist.services.serp_titles import apply_serp_titles, load_serp_titles

CID = "klant-1"
OTHER = "klant-2"
USER = "user-1"
BASE = "https://www.klant.nl/"
NOW = datetime.now(timezone.utc)


def serp(keyword, rows):
    return {"keyword": keyword, "customer_position": None, "customer_url": None,
            "results": [{"position": p, "url": u, "domain": d, "title": t} for p, u, d, t in rows]}


class SerpTitlesTest(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine, autoflush=False)
        with self.Session() as db:
            for cid, domain in ((CID, "klant.nl"), (OTHER, "ander.nl")):
                db.add(CustomerWebsite(id=cid, name=cid, base_url=f"https://www.{domain}/", domain=domain,
                                       created_by=USER, created_at=NOW, updated_at=NOW))
            db.commit()

    def add_run(self, run_id, days_ago, keywords, customer=CID):
        started = NOW - timedelta(days=days_ago)
        with self.Session() as db:
            db.add(CompetitorMonitorRun(id=run_id, customer_website_id=customer, status="done", trigger="manual",
                                        keywords=keywords, started_at=started, updated_at=started))
            db.commit()

    def add_analysis(self, analysis_id, days_ago, keyword, pages):
        created = NOW - timedelta(days=days_ago)
        with self.Session() as db:
            db.add(CompetitorAnalysis(id=analysis_id, customer_website_id=CID, created_by=USER, status="completed",
                                      country="nl", created_at=created, updated_at=created))
            db.add(CompetitorAnalysisKeyword(id=f"{analysis_id}-kw", analysis_id=analysis_id, keyword=keyword,
                                             keyword_key=keyword, created_at=created, updated_at=created))
            for i, (url, title, position) in enumerate(pages):
                db.add(CompetitorAnalysisPage(id=f"{analysis_id}-p{i}", keyword_id=f"{analysis_id}-kw",
                                              analysis_id=analysis_id, url=url, url_key=url, serp_title=title,
                                              position=position, created_at=created, updated_at=created))
            db.commit()

    def load(self, customer=CID, base=BASE):
        with self.Session() as db:
            return load_serp_titles(db, customer, base)

    def test_nothing_stored(self):
        self.assertEqual(self.load(), {})

    def test_monitoring_newest_run_best_position(self):
        self.add_run("oud", 14, [serp("dakgoot", [(1, "https://www.klant.nl/oud/", "klant.nl", "Oude titel")])])
        self.add_run("mislukt", 1, [])
        self.add_run("nieuw", 7, [
            serp("dakgoot reinigen", [(4, "https://www.klant.nl/dakgoot/", "www.klant.nl", "Dakgoot | Klant"),
                                      (1, "https://www.concurrent.nl/", "concurrent.nl", "Concurrent")]),
            serp("dakgoot", [(2, "https://www.klant.nl/dakgoot", "www.klant.nl", "Dakgoot  reinigen | Klant")]),
        ])
        self.add_run("andere-klant", 0, [serp("x", [(1, "https://www.klant.nl/x/", "klant.nl", "Niet van ons")])],
                     customer=OTHER)
        titles = self.load()
        self.assertEqual(titles, {"www.klant.nl/dakgoot": {
            "title": "Dakgoot reinigen | Klant", "source": "dataforseo", "keyword": "dakgoot"}})

    def test_analysis_fills_gaps_newest_analysis_wins(self):
        self.add_run("run", 3, [serp("dakgoot", [(3, "https://www.klant.nl/dakgoot/", "klant.nl", "Monitoring")])])
        self.add_analysis("a-oud", 20, "goot", [("https://www.klant.nl/goot/", "Oud", 1)])
        self.add_analysis("a-nieuw", 2, "dakgoot prijs", [
            ("https://www.klant.nl/goot/", "Goot | Klant", 6),
            ("https://www.klant.nl/dakgoot/", "Ahrefs-titel", 2),
            ("https://www.concurrent.nl/", "Concurrent", 1),
        ])
        titles = self.load()
        self.assertEqual(titles["www.klant.nl/dakgoot"]["source"], "dataforseo")
        self.assertEqual(titles["www.klant.nl/goot"],
                         {"title": "Goot | Klant", "source": "ahrefs", "keyword": "dakgoot prijs"})
        self.assertNotIn("www.concurrent.nl", titles)

    def test_apply_to_parsed_pages_only(self):
        self.add_run("run", 1, [serp("dakgoot", [(2, "https://www.klant.nl/dakgoot/", "klant.nl", "Dakgoot")])])
        parsed = PageRecord(url="https://www.klant.nl/dakgoot", path="/dakgoot", in_sitemap=True, status_code=200,
                            final_url="https://www.klant.nl/dakgoot", final_status=200, content_type="text/html")
        fill_from_html(parsed, "<h1>Dakgoot</h1>", "klant.nl")
        other = PageRecord(url=BASE, path="/", in_sitemap=True, status_code=200, final_url=BASE, final_status=200,
                           content_type="text/html")
        fill_from_html(other, "<h1>Home</h1>", "klant.nl")
        pdf = PageRecord(url="https://www.klant.nl/dakgoot/", path="/dakgoot/", in_sitemap=True,
                         content_type="application/pdf")
        self.assertEqual(apply_serp_titles([parsed, other, pdf], self.load()), 1)
        self.assertEqual(parsed.facts["serp_title"], {"title": "Dakgoot", "source": "dataforseo", "keyword": "dakgoot"})
        self.assertIsNone(other.facts["serp_title"])
        self.assertEqual(pdf.facts, {})


if __name__ == "__main__":
    unittest.main()
