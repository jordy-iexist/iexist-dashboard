"""De feiten per kaart voor het voorstel (features/proposals/services/sources).

In-memory SQLite met echte brondata; de kaarten komen uit de echte adapters van de werkvoorraad
(`collect`, `group_from`), zodat `ref` per item precies is zoals het bord hem vult. Geen netwerk.
"""
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import (
    Base,
    CompetitorAnalysis,
    CompetitorAnalysisAction,
    CompetitorAnalysisKeyword,
    CustomerWebsite,
    LaunchContentPage,
    LaunchContentSuggestion,
    LaunchScan,
    LaunchScanIssue,
    LaunchScanPage,
    WorkItem,
)
from app.features.proposals.services import sources
from app.features.proposals.services.sources import MAX_EXAMPLES, card_facts, collect_facts
from app.features.work_queue.services.sources_analysis import analysis_adapter
from app.features.work_queue.services.sources_scan import scan_adapter
from app.features.work_queue.services.sources_search_console import group_from
from app.features.work_queue.services.sources_site_changes import site_changes_adapter

USER = "user-1"
NOW = datetime.now(timezone.utc)
BASE = "https://klant.nl/"


def _at(days):
    return NOW - timedelta(days=days)


class _Base(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine, autoflush=False)
        self.db = self.Session()
        self.addCleanup(self.db.close)
        self.customer = str(uuid.uuid4())
        self.add(CustomerWebsite(id=self.customer, name="Klant A", base_url=BASE, domain="klant.nl",
                                 created_by=USER, created_at=NOW, updated_at=NOW))

    def add(self, *rows):
        self.db.add_all(rows)
        self.db.commit()

    def add_scan(self, phase=1, days=10):
        scan_id = str(uuid.uuid4())
        self.add(LaunchScan(id=scan_id, customer_website_id=self.customer, phase=phase, status="completed",
                            base_url=BASE, created_by=USER, created_at=_at(days), updated_at=_at(days),
                            completed_at=_at(days)))
        return scan_id

    def add_issue(self, scan_id, url, *, status="open", days=10, details=None, description="Te lang.",
                  recommendation="Kort de titel in.", issue_type="title_too_long"):
        issue_id = str(uuid.uuid4())
        self.add(LaunchScanIssue(
            id=issue_id, scan_id=scan_id, issue_type=issue_type, category="on-page", severity="middel",
            title="Title te lang", description=description, recommendation=recommendation, url=url,
            details=details, status=status, created_at=_at(days), updated_at=_at(days)))
        return issue_id

    def card_from(self, group):
        card = WorkItem(
            id=str(uuid.uuid4()), customer_website_id=self.customer, source=group.source,
            group_key=group.group_key, active_key=group.group_key, status="voorstel", kind=group.kind,
            title=group.title, severity=group.severity, item_count=len(group.items),
            items=[item.as_dict() for item in group.items], position=1.0, created_at=NOW, updated_at=NOW)
        self.add(card)
        return card


class ScanFactsTest(_Base):
    def test_issue_facts_current_value_and_three_examples(self):
        scan = self.add_scan()
        for index in range(5):
            self.add_issue(scan, f"https://klant.nl/p{index}",
                           details={"title": f"Een veel te lange titel nummer {index}", "length": 72 + index})
        [group] = scan_adapter.collect(self.db, {self.customer})
        facts = card_facts(self.db, self.card_from(group))

        self.assertEqual((facts.source, facts.kind, facts.item_count), ("scan", "content", 5))
        self.assertEqual(dict(facts.facts), {"probleem": "Title te lang", "omschrijving": "Te lang.",
                                             "advies": "Kort de titel in."})
        self.assertEqual(len(facts.examples), MAX_EXAMPLES)
        first = facts.examples[0]
        self.assertEqual(first.label, "/p0")
        self.assertEqual(dict(first.facts), {"huidige paginatitel": "Een veel te lange titel nummer 0",
                                             "lengte in tekens": "72"})

    def test_newest_open_row_wins_over_older_rows(self):
        old_scan = self.add_scan(days=30)
        self.add_issue(old_scan, "https://klant.nl/a", days=30, description="Oud.", details={"title": "Oude titel"})
        new_scan = self.add_scan(days=5)
        self.add_issue(new_scan, "https://klant.nl/a", days=5, description="Nieuw.", details={"title": "Nieuwe titel"})
        [group] = scan_adapter.collect(self.db, {self.customer})
        facts = card_facts(self.db, self.card_from(group))
        self.assertEqual(dict(facts.facts)["omschrijving"], "Nieuw.")
        self.assertEqual(dict(facts.examples[0].facts)["huidige paginatitel"], "Nieuwe titel")

    def test_source_rows_gone_fall_back_to_title_and_kind(self):
        scan = self.add_scan()
        issue = self.add_issue(scan, "https://klant.nl/a")
        [group] = scan_adapter.collect(self.db, {self.customer})
        card = self.card_from(group)
        self.db.delete(self.db.get(LaunchScanIssue, issue))
        self.db.commit()
        facts = card_facts(self.db, card)
        self.assertEqual((facts.title, facts.kind, facts.facts, facts.examples), ("Title te lang", "content", [], []))


class AnalysisFactsTest(_Base):
    def test_keyword_and_actions(self):
        analysis_id, keyword_id = str(uuid.uuid4()), str(uuid.uuid4())
        self.add(CompetitorAnalysis(id=analysis_id, customer_website_id=self.customer, created_by=USER,
                                    status="completed", country="nl", warnings=[], modules=[],
                                    created_at=_at(10), updated_at=_at(10)))
        self.add(CompetitorAnalysisKeyword(
            id=keyword_id, analysis_id=analysis_id, keyword="seo bureau", keyword_key="seo bureau",
            target_url="https://klant.nl/seo/", own_position=14, volume=1300,
            status="completed", ai_state="ok", created_at=_at(10), updated_at=_at(10)))
        for order in range(4):
            self.add(CompetitorAnalysisAction(
                id=str(uuid.uuid4()), keyword_id=keyword_id, analysis_id=analysis_id, sort_order=order,
                title=f"Punt {order}", description=f"Uitleg {order}", impact="middel", done=False,
                created_at=NOW, updated_at=NOW))
        [group] = analysis_adapter.collect(self.db, {self.customer})
        facts = card_facts(self.db, self.card_from(group))
        self.assertEqual(dict(facts.facts), {"zoekwoord": "seo bureau", "huidige positie in Google": "14",
                                             "zoekopdrachten per maand": "1.300", "doelpagina": "/seo/"})
        self.assertEqual([(e.label, e.facts) for e in facts.examples],
                         [(f"Punt {i}", [("uitleg", f"Uitleg {i}")]) for i in range(3)])
        self.assertEqual(facts.item_count, 4)


class SearchConsoleFactsTest(_Base):
    def rows(self, count=1):
        return [{"page": f"https://klant.nl/dienst{i}/", "query": f"zoekterm {i}", "missed_clicks": 40 + i,
                 "position": 4.4, "impressions": 2400, "clicks": 12, "advice_code": "improve_snippet"}
                for i in range(count)]

    def test_numbers_from_ref_and_title_meta_from_scan_page(self):
        scan = self.add_scan(phase=1)
        self.add(LaunchScanPage(id=str(uuid.uuid4()), scan_id=scan, url="https://www.klant.nl/dienst0",
                                path="/dienst0", title="Dienst | Klant", meta_description="Wij doen het.",
                                in_sitemap=True, created_at=_at(10)))
        card = self.card_from(group_from(self.customer, self.rows(4)))
        facts = card_facts(self.db, card)
        self.assertEqual(len(facts.examples), MAX_EXAMPLES)
        first = dict(facts.examples[0].facts)
        self.assertEqual(facts.examples[0].label, "/dienst0/")
        self.assertEqual(first["zoekopdracht"], "zoekterm 0")
        self.assertEqual((first["gemiddelde positie"], first["vertoningen in 28 dagen"],
                          first["klikken in 28 dagen"], first["gemiste klikken (schatting)"]),
                         ("4,4", "2.400", "12", "40"))
        self.assertEqual(first["advies"], "Maak de title en meta description aantrekkelijker.")
        self.assertEqual((first["huidige paginatitel"], first["huidige meta description"]),
                         ("Dienst | Klant", "Wij doen het."))
        # Zonder scanpagina: geen title en meta.
        self.assertNotIn("huidige paginatitel", dict(facts.examples[1].facts))


class SiteChangesFactsTest(_Base):
    def page_card(self, suggestions=1, issues=0):
        scan = self.add_scan(phase=3)
        page = str(uuid.uuid4())
        self.add(LaunchContentPage(id=page, scan_id=scan, url="https://klant.nl/seo/", path="/seo/",
                                   title="SEO", created_at=_at(10)))
        for index in range(suggestions):
            self.add(LaunchContentSuggestion(
                id=str(uuid.uuid4()), scan_id=scan, customer_website_id=self.customer, content_page_id=page,
                item_key="c3_meta_title", agent="content", title=f"Meta title herschrijven {index}",
                current_value=f"Oud {index}", proposed_value=f"Nieuwe titel {index} | Klant", rationale="Duidelijker.",
                status="open", created_at=_at(10), updated_at=_at(10)))
        for index in range(issues):
            self.add_issue(scan, "https://klant.nl/seo/", issue_type=f"c3_{['faq', 'local', 'eeat'][index]}",
                           description="Er staat geen FAQ.", recommendation="Voeg een FAQ toe.",
                           details={"evidence": ["Geen vragen gevonden"]})
        [group] = site_changes_adapter.collect(self.db, {self.customer})
        return self.card_from(group)

    def test_all_points_with_texts_and_advice(self):
        card = self.page_card(suggestions=1, issues=1)
        facts = card_facts(self.db, card)
        self.assertEqual(dict(facts.facts), {"pagina": "/seo/"})
        self.assertEqual(facts.examples, [])
        self.assertEqual(facts.item_count, 2)
        scan_point, suggestion = facts.points
        self.assertEqual((scan_point.group, suggestion.group), ("scan", "suggestion"))
        self.assertEqual(dict(scan_point.facts)["soort"], "verbeterpunt uit onze controle")
        self.assertEqual(dict(scan_point.facts)["probleem"], "Er staat geen FAQ.")
        self.assertEqual(dict(scan_point.facts)["advies"], "Voeg een FAQ toe.")
        self.assertEqual(dict(scan_point.facts)["bevinding"], "Geen vragen gevonden")
        self.assertEqual(suggestion.label, "Meta title herschrijven 0")
        self.assertEqual(dict(suggestion.facts)["huidige tekst"], "Oud 0")
        self.assertEqual(dict(suggestion.facts)["voorgestelde tekst"], "Nieuwe titel 0 | Klant")
        self.assertEqual(dict(suggestion.facts)["waarom"], "Duidelijker.")

    def test_only_chosen_points_and_no_example_limit(self):
        card = self.page_card(suggestions=6, issues=2)
        keys = [item["key"] for item in card.items]
        self.assertEqual(len(card_facts(self.db, card).points), 8)  # MAX_EXAMPLES geldt hier niet
        chosen = [keys[0], keys[3]]
        facts = card_facts(self.db, card, chosen)
        self.assertEqual([point.key for point in facts.points], chosen)
        self.assertEqual(facts.item_count, 2)
        # Via collect_facts met de gekozen punten als vijfde waarde.
        result = collect_facts(self.db, [("x", card, card.title, card.kind, [keys[1]])])
        self.assertEqual([point.key for point in result["x"].points], [keys[1]])

    def test_point_gone_from_source_keeps_card_title(self):
        card = self.page_card(suggestions=1)
        self.db.query(LaunchContentSuggestion).delete()
        self.db.commit()
        [point] = card_facts(self.db, card).points
        self.assertEqual((point.label, point.group), ("Meta title herschrijven 0", "suggestion"))


class ManualAndFallbackTest(_Base):
    def test_manual_task(self):
        card = WorkItem(id=str(uuid.uuid4()), customer_website_id=self.customer, source="manual", status="voorstel",
                        kind="links", title="Vermeldingen in bedrijvengidsen", severity="middel", item_count=0,
                        items=[], note="Telefoonboek en KvK", position=1.0, created_at=NOW, updated_at=NOW)
        self.add(card)
        facts = card_facts(self.db, card)
        self.assertEqual((facts.source, facts.kind, facts.title), ("manual", "links", "Vermeldingen in bedrijvengidsen"))
        self.assertEqual(facts.facts, [("notitie", "Telefoonboek en KvK")])

    def test_missing_card_and_error_fall_back(self):
        card = WorkItem(id=str(uuid.uuid4()), customer_website_id=self.customer, source="scan", status="voorstel",
                        kind="techniek", title="Kapotte links", severity="middel", item_count=2, items=[],
                        position=1.0, created_at=NOW, updated_at=NOW)
        self.add(card)
        with patch.object(sources, "card_facts", side_effect=RuntimeError("stuk")), \
                self.assertLogs(sources.logger, level="ERROR"):
            result = collect_facts(self.db, [("a", None, "Weg", "ctr"), ("b", card, "Kapotte links", "techniek")])
        self.assertEqual((result["a"].title, result["a"].kind, result["a"].facts), ("Weg", "ctr", []))
        self.assertEqual((result["b"].title, result["b"].kind, result["b"].examples), ("Kapotte links", "techniek", []))


if __name__ == "__main__":
    unittest.main()
