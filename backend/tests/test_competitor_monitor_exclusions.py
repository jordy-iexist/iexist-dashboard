"""Monitoring: welke domeinen niet als concurrent tellen (services/exclusions.py) op in-memory SQLite."""
import unittest
from datetime import datetime, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import Base, CompetitorMonitorSettings, CustomerCompetitorOverview, CustomerWebsite
from app.features.competitor_monitor.mappers import judgments_of
from app.features.competitor_monitor.services.exclusions import (
    MANUAL_REASON,
    excluded_domains,
    monitor_excluded_check,
)
from app.features.keywords.schemas import Heatmap, Snapshot, SnapshotCompetitor, SourceInfo, Sources, Summary

CID = "klant-1"
USER = "user-1"
NOW = datetime.now(timezone.utc)


def snapshot_data(*competitors):
    ok = SourceInfo(state="ok")
    return Snapshot(
        sources=Sources(ahrefs=ok, prt=ok, claude=ok, profile=ok), heatmap=Heatmap(state="ok"),
        summary=Summary(state="skipped"), competitors=[SnapshotCompetitor(**c) for c in competitors],
    ).model_dump(mode="json")


def judgment(is_competitor, reason=None):
    return {"is_competitor": is_competitor, "reason": reason, "judged_at": NOW.isoformat()}


class ExclusionTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine, autoflush=False)
        with self.Session() as db:
            db.add(CustomerWebsite(id=CID, name="Klant", base_url="https://www.klant.nl/", domain="klant.nl",
                                   created_by=USER, created_at=NOW, updated_at=NOW))
            db.add(CustomerCompetitorOverview(
                customer_website_id=CID, status="completed", created_by=USER, created_at=NOW, updated_at=NOW,
                overrides={"manual": [], "domains": {
                    "handmatig-uit.nl": {"excluded": True},
                    "youtube.com": {"excluded": False},  # "Toch concurrent" gaat voor Claude
                    "trustoo.nl": {"type": "landelijk"},  # alleen een type: Claude beslist
                }},
                data=snapshot_data(
                    {"domain": "trustoo.nl", "origin": "ahrefs", "ai_type": "landelijk", "ai_is_aggregator": True,
                     "ai_reason": "Vergelijkt bureaus"},
                    {"domain": "bureau-a.nl", "origin": "ahrefs", "ai_type": "regio", "ai_is_aggregator": False},
                    # Zonder oordeel van Claude: dan telt het oordeel uit de Monitoring.
                    {"domain": "linkedin.com", "origin": "tracked", "ai_type": None},
                ),
            ))
            db.add(CompetitorMonitorSettings(
                customer_website_id=CID, frequency="weekly", keywords=[], created_at=NOW, updated_at=NOW,
                domain_judgments={
                    "youtube.com": judgment(False, "Videoplatform"),
                    "bureau-a.nl": judgment(False, "zou genegeerd moeten worden"),
                    "linkedin.com": judgment(False, "Sociaal netwerk"),
                    "developer.mozilla.org": judgment(False, "Documentatie"),
                    "bureau-b.nl": judgment(True, "Webbureau"),
                    "kapot.nl": {"is_competitor": "geen bool"},
                    "": judgment(False),
                },
            ))
            db.commit()

    def test_precedence_manual_then_keywords_screen_then_monitor_judgment(self):
        with self.Session() as db:
            check = monitor_excluded_check(db, db.get(CustomerWebsite, CID))
        self.assertTrue(check("handmatig-uit.nl"))  # handmatig
        self.assertFalse(check("youtube.com"))  # handmatig "toch concurrent" gaat voor het oordeel
        self.assertTrue(check("trustoo.nl"))  # Claude in Zoekwoorden › Concurrenten
        self.assertFalse(check("bureau-a.nl"))  # Zoekwoorden › Concurrenten gaat voor de Monitoring
        self.assertTrue(check("linkedin.com"))  # daar geen oordeel: dan de Monitoring
        self.assertTrue(check("developer.mozilla.org"))
        self.assertFalse(check("bureau-b.nl"))
        self.assertFalse(check("onbekend.nl"))
        self.assertFalse(check("kapot.nl"))  # onleesbaar oordeel telt niet

    def test_excluded_domains_with_source_and_reason(self):
        with self.Session() as db:
            domains = excluded_domains(db, db.get(CustomerWebsite, CID))
        self.assertEqual([(d.domain, d.source, d.reason) for d in domains], [
            ("developer.mozilla.org", "ai", "Documentatie"),
            ("handmatig-uit.nl", "manual", MANUAL_REASON),
            ("linkedin.com", "ai", "Sociaal netwerk"),
            ("trustoo.nl", "ai", "Vergelijkt bureaus"),
        ])

    def test_judgments_of_is_tolerant(self):
        with self.Session() as db:
            judgments = judgments_of(db.get(CompetitorMonitorSettings, CID))
        self.assertNotIn("kapot.nl", judgments)
        self.assertNotIn("", judgments)
        self.assertFalse(judgments["youtube.com"].is_competitor)
        self.assertEqual(judgments_of(None), {})
        self.assertEqual(judgments_of(CompetitorMonitorSettings(domain_judgments=["geen dict"])), {})


if __name__ == "__main__":
    unittest.main()
