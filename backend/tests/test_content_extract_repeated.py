"""Herhaalde blokken (reviews, cases, sliders) in fase 3: uitlezen, secties en herschrijven.

De HTML is ingekort van https://www.iexist.nl/online-marketing-bureau-amersfoort/: twee
JetEngine-lijsten als Swiper-slider (cases en reviews), elk kaartje met een eigen H2. Vóór de
herkenning werd elk kaartje een eigen sectie in Verbeteren.
"""
import unittest
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.dependencies import require_user_id
from app.db.models import LaunchContentPage
from app.db.session import get_db
from app.features.competitor_monitor.services.snapshot import blocks_from_text
from app.features.launch_checklist.services import page_rewrite
from app.features.launch_checklist.services.content_checks import own_word_counts
from app.features.launch_checklist.services.content_extract import extract_content
from app.features.launch_checklist.services.page_sections import first_paragraph, split_sections
from tests.test_content_page_workspace import PAGE, USER, _Db

URL = "https://www.iexist.nl/online-marketing-bureau-amersfoort/"

INTRO = (
    "Ontdek de kracht van visuele verfijning en geef je merk een onderscheidende uitstraling met "
    "onze vormgevingsdiensten."
)


def _case(title: str, label: str) -> str:
    return (
        '<div class="jet-listing-grid__item swiper-slide jet-listing-dynamic-post-1">'
        '<div class="elementor-widget-container"><img src="/case.jpg" alt="">'
        f'<h2 class="elementor-heading-title elementor-size-default">{title}</h2></div>'
        f'<div class="jet-listing-dynamic-terms"><span>{label}</span></div></div>'
    )


def _review(name: str, company: str, quote: str) -> str:
    return (
        '<div class="jet-listing-grid__item swiper-slide jet-listing-dynamic-post-2">'
        f'<h2 class="elementor-heading-title">{name}</h2>'
        f'<h2 class="elementor-heading-title">{company}</h2>'
        f'<div class="elementor-star-rating" title="5/5"></div>'
        f'<blockquote><p>{quote}</p></blockquote></div>'
    )


def _slider(items: list[str]) -> str:
    return (
        '<div class="jet-listing-grid__slider swiper"><div class="jet-listing-grid__items swiper-wrapper">'
        + "".join(items) + "</div></div>"
    )


PAGE_HTML = f"""<!DOCTYPE html><html lang="nl"><head><title>Online marketing bureau Amersfoort</title></head>
<body><header><nav><a href="/">Home</a></nav></header><main>
<h1>Online marketing bureau Amersfoort</h1>
<p>{INTRO}</p>
<h2>Mis geen online kansen</h2>
<p>Als ondernemer heb je vast geen tijd je bezig te houden met online marketing. Daar heb je ons voor.</p>
<h2>Onze succesverhalen</h2>
<p>Alle projecten</p>
{_slider([_case("Nieuwe website voor Wagenpartners", "Website"),
          _case("Internationale SEO voor Nuclear Shields", "SEO"),
          _case("Nieuwe Shopify webshop voor Casabarista", "Webshop")])}
<h2>Onze klanten aan het woord</h2>
{_slider([_review("Martine Janson", "Huisartsenpraktijk Dieleman",
                  "Ik ben tevreden over de goede communicatie, het meedenken en vooral snelle service."),
          _review("Nelieke Komen", "Nelieke Life Coaching",
                  "Heel blij met de nieuwe look and feel van mijn website. Prima samenwerking.")])}
<h2>Vormgeving gericht op jouw wensen!</h2>
<p>Bij iExist begrijpen we het belang van een sterke visuele identiteit voor jouw merk.</p>
</main><footer><p>iExist</p></footer></body></html>"""


def _extract(html: str):
    return extract_content(html, URL, "iexist.nl")


class ExtractRepeatedTest(unittest.TestCase):
    def setUp(self):
        self.extract = _extract(PAGE_HTML)

    def test_card_headings_not_in_headings(self):
        self.assertEqual(
            [(h["level"], h["text"]) for h in self.extract.headings],
            [(1, "Online marketing bureau Amersfoort"), (2, "Mis geen online kansen"), (2, "Onze succesverhalen"),
             (2, "Onze klanten aan het woord"), (2, "Vormgeving gericht op jouw wensen!")],
        )

    def test_body_text_marks_repeated_lines(self):
        body = self.extract.body_text
        self.assertIn(
            "## Onze succesverhalen\nAlle projecten\n» ## Nieuwe website voor Wagenpartners\n» Website\n»\n"
            "» ## Internationale SEO voor Nuclear Shields\n» SEO\n»\n» ## Nieuwe Shopify webshop voor Casabarista\n"
            "» Webshop\n## Onze klanten aan het woord\n» ## Martine Janson\n» ## Huisartsenpraktijk Dieleman\n",
            body,
        )
        # Tekst na de slider is weer gewone tekst.
        self.assertIn("## Vormgeving gericht op jouw wensen!\nBij iExist", body)

    def test_word_count_and_signals_include_repeated_text(self):
        plain = _extract(PAGE_HTML.replace("jet-listing-grid__item swiper-slide", "kaartje"))
        self.assertEqual(self.extract.word_count, plain.word_count)
        self.assertEqual(self.extract.signals, plain.signals)
        self.assertEqual(self.extract.signals["blockquotes"], 2)
        self.assertEqual(self.extract.links, plain.links)
        self.assertEqual(self.extract.images, plain.images)
        # Zonder herkenning tellen de kaartjes wel als koppen.
        self.assertEqual(len(plain.headings), 12)

    def test_first_paragraph_not_from_slider(self):
        self.assertEqual(self.extract.first_paragraph, INTRO)
        only_reviews = (
            "<main><h1>Reviews</h1>"
            + _slider([_review("A", "B", "Een lange review over de samenwerking die ruim zestig tekens telt, echt waar."),
                       _review("C", "D", "Nog een review.")])
            + "</main>"
        )
        self.assertEqual(_extract(only_reviews).first_paragraph,
                         "Een lange review over de samenwerking die ruim zestig tekens telt, echt waar.")

    def test_single_item_is_not_repeated(self):
        html = "<main><h1>Kop</h1><h2>Review</h2>" + _slider([_review("Jan", "Bedrijf", "Top bureau.")]) + "</main>"
        extract = _extract(html)
        self.assertNotIn("»", extract.body_text)
        self.assertEqual([h["text"] for h in extract.headings], ["Kop", "Review", "Jan", "Bedrijf"])

    def test_whole_class_word_only(self):
        html = ('<main><h1>Kop</h1><div><div class="swiper-slide-active"><h2>A</h2></div>'
                '<div class="swiper-slide-active"><h2>B</h2></div></div></main>')
        self.assertEqual([h["text"] for h in _extract(html).headings], ["Kop", "A", "B"])

    def test_h1_inside_slider_stays_heading(self):
        html = ('<main><div class="slides"><div class="swiper-slide"><h1>Hoofdkop</h1><p>Welkom</p></div>'
                '<div class="swiper-slide"><h2>Tweede slide</h2></div></div><h2>Diensten</h2><p>Tekst</p></main>')
        extract = _extract(html)
        self.assertEqual([h["text"] for h in extract.headings], ["Hoofdkop", "Diensten"])
        self.assertTrue(extract.body_text.startswith("# Hoofdkop\n» Welkom\n»\n» ## Tweede slide\n## Diensten"))

    def test_unclosed_and_self_closing_elements(self):
        # Niet-gesloten <li>/<p> in de items, een <div/> en een <br>: na de lijst is alles weer gewoon.
        html = ('<main><h1>Blog</h1><ul class="wp-block-post-template">'
                '<li class="wp-block-post post-1"><h3>Bericht een</h3><p>Samenvatting een<br>'
                '<li class="wp-block-post post-2"><h3>Bericht twee</h3><div class="x"/><p>Samenvatting twee'
                '</ul><h2>Na de lijst</h2><p>Gewone tekst</p></main>')
        extract = _extract(html)
        self.assertEqual([h["text"] for h in extract.headings], ["Blog", "Na de lijst"])
        self.assertEqual(
            extract.body_text,
            "# Blog\n» ### Bericht een\n» Samenvatting een\n»\n» ### Bericht twee\n» Samenvatting twee\n"
            "## Na de lijst\nGewone tekst",
        )


class SectionsWithBlocksTest(unittest.TestCase):
    def setUp(self):
        self.sections = split_sections(_extract(PAGE_HTML).body_text)

    def test_blocks_follow_their_section(self):
        self.assertEqual(
            [(s.kind, s.key, s.items) for s in self.sections],
            [("intro", "intro", 0), ("h2", "1-mis-geen-online-kansen", 0), ("h2", "2-onze-succesverhalen", 0),
             ("block", "2-onze-succesverhalen-blok", 3),
             # Alleen reviews onder de kop: de sectie zelf vervalt, het blok blijft.
             ("block", "3-onze-klanten-aan-het-woord-blok", 2),
             ("h2", "4-vormgeving-gericht-op-jouw-wensen", 0)],
        )
        cases, reviews = (s for s in self.sections if s.kind == "block")
        self.assertEqual(self.sections[2].text, "Alle projecten")
        self.assertEqual(cases.heading, "Onze succesverhalen")
        self.assertTrue(cases.text.startswith("## Nieuwe website voor Wagenpartners\nWebsite\n\n## Internationale"))
        self.assertEqual(reviews.heading, "Onze klanten aan het woord")
        self.assertNotIn("»", reviews.text)

    def test_intro_and_whole_blocks(self):
        intro = split_sections("# Kop\nWelkom\n» Review een\n»\n» Review twee\n## Daarna\nTekst")
        self.assertEqual([(s.key, s.kind, s.text, s.items) for s in intro][:2],
                         [("intro", "intro", "Welkom", 0), ("intro-blok", "block", "Review een\n\nReview twee", 2)])
        whole = split_sections("Tekst\n» ### A\n» a\n»\n» ### B")
        self.assertEqual([(s.key, s.kind, s.items) for s in whole], [("whole", "whole", 0), ("whole-blok", "block", 2)])

    def test_keys_unchanged_without_repeated_lines(self):
        body = "# Kop\nIntro\n## Een\nTekst\n## Twee\nMeer"
        self.assertEqual([s.key for s in split_sections(body)], ["intro", "1-een", "2-twee"])

    def test_first_paragraph_skips_repeated_lines(self):
        quote = "Een review die ruim zestig tekens telt zodat hij als alinea zou kunnen gelden."
        own = "De eigen eerste alinea van de pagina, ook ruim zestig tekens lang om mee te tellen."
        self.assertEqual(first_paragraph(f"# Kop\n» {quote}\n»\n» kort\n{own}"), own)
        self.assertEqual(first_paragraph(f"# Kop\n» ## Naam\n» {quote}"), quote)


class RewriteGuardTest(unittest.TestCase):
    def setUp(self):
        self.sections = split_sections(_extract(PAGE_HTML).body_text)

    def test_all_skips_blocks(self):
        keys = [item.key for item in page_rewrite.plan_rewrite(self.sections, {}, "all")]
        self.assertTrue(keys)
        self.assertFalse([key for key in keys if key.endswith("-blok")])

    def test_block_key_rejected(self):
        with self.assertRaises(page_rewrite.RewriteError) as ctx:
            page_rewrite.plan_rewrite(self.sections, {}, ["2-onze-succesverhalen-blok"])
        self.assertEqual(ctx.exception.message, page_rewrite.MESSAGES["block_section"])


class RouterBlockTest(_Db):
    def setUp(self):
        super().setUp()
        from app.features.launch_checklist.content_page_router import router

        with self.Session() as db:
            db.get(LaunchContentPage, PAGE).body_text = _extract(PAGE_HTML).body_text
            db.commit()
        app = FastAPI()
        app.include_router(router)

        def override_db():
            with self.Session() as db:
                yield db

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[require_user_id] = lambda: USER
        self.client = TestClient(app)
        self.base = f"/api/launch-checklist/content-pages/{PAGE}"

    def test_sections_and_rewrite_guard(self):
        data = self.client.get(f"{self.base}/sections").json()
        blocks = [s for s in data["sections"] if s["kind"] == "block"]
        self.assertEqual([(b["key"], b["items"], b["suggestion"]) for b in blocks],
                         [("2-onze-succesverhalen-blok", 3, None), ("3-onze-klanten-aan-het-woord-blok", 2, None)])
        self.assertIsNone(data["sections"][0]["items"])
        task = Mock()
        with patch("app.worker.tasks.run_page_rewrite_task", task):
            bad = self.client.post(f"{self.base}/rewrite", json={"section_keys": ["3-onze-klanten-aan-het-woord-blok"]})
            self.assertEqual(bad.status_code, 400)
            self.assertEqual(bad.json()["detail"], page_rewrite.MESSAGES["block_section"])
            task.delay.assert_not_called()
            ok = self.client.post(f"{self.base}/rewrite", json={"section_keys": "all"})
            self.assertEqual(ok.status_code, 200, ok.text)
        # intro, 1 en 4; niet de blokken en niet sectie 2 ("Alle projecten": te kort voor "all").
        self.assertEqual(ok.json()["job"]["total"], 3)


class ConsumersTest(unittest.TestCase):
    def test_snapshot_blocks_without_marker(self):
        text = "## Reviews\n» ## Jan\n» - Snel\n»\n» Prima bureau\n## Daarna"
        self.assertEqual(blocks_from_text(text), ["H2  Reviews", "Jan", "Snel", "Prima bureau", "H2  Daarna"])

    def test_site_wide_lines_with_marker(self):
        pages = [
            type("P", (), {"id": str(i), "page_type": t, "word_count": 10,
                           "body_text": f"Eigen tekst {i}\n» - Snel en goed\n» ## Jan Jansen"})()
            for i, t in enumerate(["home", "dienst", "blog", "overig", "landing"])
        ]
        # "Snel en goed" + "Jan Jansen": 5 woorden site-breed (zonder "»", "-" en "##").
        self.assertEqual(own_word_counts(pages)["0"], (5, 5))


if __name__ == "__main__":
    unittest.main()
