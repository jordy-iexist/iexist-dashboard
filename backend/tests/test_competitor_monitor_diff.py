"""Monitoring: tekstblokken, het verschil met de 5%-drempel, title/meta, impact en samenvatting."""
import unittest
from datetime import datetime, timezone

from app.features.competitor_analysis.schemas import Heading, OnPage
from app.features.competitor_analysis.services.pipeline import FetchOutcome
from app.features.competitor_monitor.schemas import ChangeDetail, ChangeKeyword, Metric, PageSnapshot
from app.features.competitor_monitor.services.diff import change_pct, content_change, title_meta_change
from app.features.competitor_monitor.services.impact import impact_of
from app.features.competitor_monitor.services.snapshot import blocks_from_text, snapshot_from_outcome
from app.features.competitor_monitor.services.summary import summarize

THEN = datetime(2026, 11, 30, 6, 0, tzinfo=timezone.utc)
FILLER = [f"Alinea {i} over zoekmachineoptimalisatie met tien woorden erin voor de telling." for i in range(40)]


def _snap(blocks, *, title="Title", meta="Meta", words=None, h2=None, faq=0):
    return PageSnapshot(title=title, meta_description=meta, h2=h2 or [], faq_count=faq, blocks=blocks,
                        words=words if words is not None else sum(len(b.split()) for b in blocks))


class SnapshotTests(unittest.TestCase):
    def test_blocks_from_markdown(self):
        text = "# Titel\nIntro tekst\n\n## Diensten\n- SEO\n### Prijzen\n#### Klein\n…(ingekort)"
        self.assertEqual(blocks_from_text(text),
                         ["Titel", "Intro tekst", "H2  Diensten", "SEO", "H3  Prijzen", "Klein"])

    def test_blocks_maximum(self):
        self.assertEqual(len(blocks_from_text("\n".join(f"regel {i}" for i in range(1000)))), 400)

    def test_snapshot_from_outcome(self):
        onpage = OnPage(title="T", meta_description="M", h1="H1", word_count=321, has_faq=True, headings=[
            Heading(level=1, text="H1"), Heading(level=2, text="Diensten"), Heading(level=2, text="FAQ"),
            Heading(level=3, text="Wat kost SEO?"), Heading(level=3, text="Hoe lang duurt het?"),
        ])
        snap = snapshot_from_outcome(FetchOutcome(status="ok", onpage=onpage, text="## Diensten\nTekst"))
        self.assertEqual((snap.title, snap.meta_description, snap.h1, snap.words), ("T", "M", "H1", 321))
        self.assertEqual(snap.h2, ["Diensten", "FAQ"])
        self.assertEqual(snap.faq_count, 2)
        self.assertEqual(snap.blocks, ["H2  Diensten", "Tekst"])

    def test_blocked_page_has_no_snapshot(self):
        self.assertIsNone(snapshot_from_outcome(FetchOutcome(status="blocked", error="403")))


class ContentDiffTests(unittest.TestCase):
    def test_identical_is_no_change(self):
        self.assertEqual(change_pct(FILLER, FILLER), 0.0)
        self.assertIsNone(content_change(_snap(FILLER), _snap(FILLER), compared_at=THEN, min_pct=5))

    def test_below_threshold(self):
        after = list(FILLER)
        after[3] = "Een kleine aanpassing in één alinea met nieuwe woorden erin voor de telling."
        pct = change_pct(FILLER, after)
        self.assertGreater(pct, 0)
        self.assertLess(pct, 5)
        self.assertIsNone(content_change(_snap(FILLER), _snap(after), compared_at=THEN, min_pct=5))

    def test_new_section_above_threshold_with_lines_and_metrics(self):
        prices = ["Basis vanaf 500 euro per maand, met een maandelijkse rapportage en vaste contactpersoon.",
                  "Plus vanaf 900 euro per maand, met linkbuilding, contentplanning en een kwartaaloverleg.",
                  "Pro vanaf 1500 euro per maand, met alles uit Plus en een eigen strateeg voor uw bedrijf."]
        after = FILLER[:20] + ["H2  Prijzen en pakketten", *prices] + FILLER[20:]
        before = _snap(["H2  Over ons"] + FILLER, h2=["Over ons"], faq=1)
        after_snap = _snap(["H2  Over ons"] + after, h2=["Over ons", "Prijzen en pakketten"], faq=4)
        detail = content_change(before, after_snap, compared_at=THEN, min_pct=5)
        self.assertIsNotNone(detail)
        self.assertGreaterEqual(detail.change_pct, 5)
        self.assertEqual(detail.compared_at, THEN)
        self.assertEqual([(line.op, line.text, line.heading) for line in detail.lines], [
            ("context", "Over ons", True),
            ("add", "Prijzen en pakketten", True),
            *[("add", text, False) for text in prices],
        ])
        self.assertEqual((detail.h2.before, detail.h2.after), (1, 2))
        self.assertEqual((detail.faq.before, detail.faq.after), (1, 4))
        self.assertFalse(detail.lines_truncated)

    def test_removed_lines_and_truncation(self):
        before = ["H2  Oud"] + [f"oude regel {i} met wat woorden" for i in range(60)]
        after = ["H2  Oud"] + [f"nieuwe regel {i} met wat woorden" for i in range(60)]
        detail = content_change(_snap(before), _snap(after), compared_at=THEN, min_pct=5)
        self.assertEqual(len(detail.lines), 40)
        self.assertTrue(detail.lines_truncated)
        self.assertEqual(detail.lines[0].op, "context")
        self.assertIn("remove", {line.op for line in detail.lines})

    def test_threshold_from_config(self):
        after = FILLER[:37]  # 3 van de 40 alinea's weg: 7,5%
        self.assertIsNotNone(content_change(_snap(FILLER), _snap(after), compared_at=THEN))
        self.assertEqual(change_pct(FILLER, after), 7.5)
        self.assertIsNone(content_change(_snap(FILLER), _snap(after), compared_at=THEN, min_pct=10))


class TitleMetaTests(unittest.TestCase):
    def test_title_change_only(self):
        detail = title_meta_change(_snap([], title="Oud"), _snap([], title="Nieuw  "), compared_at=THEN)
        self.assertEqual((detail.title_before, detail.title_after), ("Oud", "Nieuw"))
        self.assertIsNone(detail.meta_before)
        self.assertIsNone(detail.meta_after)

    def test_meta_change_and_whitespace(self):
        self.assertIsNone(title_meta_change(_snap([], title="A  b"), _snap([], title="A b"), compared_at=THEN))
        detail = title_meta_change(_snap([], meta="oud"), _snap([], meta="nieuw"), compared_at=THEN)
        self.assertEqual((detail.meta_before, detail.meta_after), ("oud", "nieuw"))
        self.assertIsNone(detail.title_after)


def _kw(position, customer_position=None, keyword="seo bureau"):
    return ChangeKeyword(keyword=keyword, position=position, customer_position=customer_position)


class ImpactTests(unittest.TestCase):
    def test_top3_is_high(self):
        self.assertEqual(impact_of("title_meta", [_kw(3, 1)]), "hoog")

    def test_above_customer_with_big_change_is_high(self):
        self.assertEqual(impact_of("content", [_kw(6, 8)], change_pct=25), "hoog")
        self.assertEqual(impact_of("content", [_kw(6, 8)], change_pct=10), "middel")

    def test_customer_outside_top10_counts_as_below(self):
        self.assertEqual(impact_of("content", [_kw(9, None)], change_pct=30), "hoog")
        self.assertEqual(impact_of("content", [_kw(9, None)], change_pct=6), "middel")

    def test_below_customer_is_low(self):
        self.assertEqual(impact_of("content", [_kw(7, 4)], change_pct=60), "laag")

    def test_new_competitor_in_top5_is_high(self):
        self.assertEqual(impact_of("new_competitor", [_kw(5, 2)]), "hoog")
        self.assertEqual(impact_of("new_competitor", [_kw(8, 2)]), "laag")
        self.assertEqual(impact_of("new_competitor", [_kw(8, None)]), "middel")

    def test_title_in_top10_is_medium(self):
        self.assertEqual(impact_of("title_meta", [_kw(9, 2)]), "middel")


class SummaryTests(unittest.TestCase):
    def test_content(self):
        detail = ChangeDetail(change_pct=30, words=Metric(before=1510, after=2150), faq=Metric(before=1, after=4),
                              lines=[{"op": "add", "text": "Prijzen en pakketten", "heading": True}])
        text = summarize("content", url="https://a.nl/", domain="a.nl", detail=detail, keywords=[_kw(1)])
        self.assertEqual(text, "Pagina flink aangepast: +640 woorden, nieuwe sectie “Prijzen en pakketten”, "
                               "3 extra FAQ’s. Staat op #1 voor “seo bureau”.")

    def test_title(self):
        detail = ChangeDetail(title_before="Oud", title_after="SEO bureau | Nu 20% korting")
        text = summarize("title_meta", url="https://a.nl/", domain="a.nl", detail=detail, keywords=[_kw(2)])
        self.assertEqual(text, "Title gewijzigd naar “SEO bureau | Nu 20% korting”. Staat op #2 voor “seo bureau”.")

    def test_new_page_and_new_competitor(self):
        known = ChangeDetail(known_domain=True)
        self.assertEqual(
            summarize("new_competitor", url="https://a.nl/blog/seo-prijzen", domain="a.nl", detail=known,
                      keywords=[_kw(8, keyword="seo kosten")]),
            "Nieuwe pagina /blog/seo-prijzen – rankt al op #8 voor “seo kosten”.")
        new = ChangeDetail(known_domain=False, opportunity=True)
        text = summarize("new_competitor", url="https://b.nl/", domain="b.nl", detail=new, keywords=[_kw(4)])
        self.assertTrue(text.startswith("Nieuwe concurrent b.nl – rankt al op #4"))
        self.assertIn("contentkans", text)


if __name__ == "__main__":
    unittest.main()
