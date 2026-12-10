"""Fase 1-extractie: woorden (totaal en hoofdinhoud), hreflang, Open Graph en de gegevens voor `facts`."""
import unittest

from app.features.launch_checklist.services.html_extract import extract_page

# skip-link 3, header 5 + nav 7, hoofdinhoud 13, zijbalk 5, voet 6 = 39 in totaal.
WITH_CHROME = """<!doctype html>
<html lang="nl"><head><title>Pagina</title>
<script>var veel = "woorden die niet tellen";</script></head>
<body>
<a class="skip-link" href="#main">Ga naar inhoud</a>
<header><div class="logo">Bedrijf Utrecht</div>
  <nav><ul><li><a href="/">Home</a></li><li><a href="/diensten/">Diensten</a></li>
  <li><a href="/over/">Over ons</a></li><li><a href="/blog/">Blog</a></li>
  <li><a href="/contact/">Contact opnemen</a></li></ul></nav>
  <span>Bel ons nu</span>
</header>
<main id="main">
  <h1>Dakgoot reinigen</h1>
  <p>Wij reinigen uw dakgoot snel, veilig en voor een vaste prijs.</p>
</main>
<aside>Lees ook onze andere artikelen</aside>
<footer>Copyright 2026 Bedrijf Utrecht alle rechten</footer>
</body></html>"""

# Header in <article> hoort bij de inhoud; <aside> en role="navigation" in <main> niet.
NESTED = """<html><body>
<main>
  <article>
    <header><h1>Titel van het artikel</h1></header>
    <p>Een twee drie vier vijf.</p>
    <aside>Gerelateerd: zes zeven acht</aside>
    <div role="navigation"><a href="/vorige/">Vorige</a> <a href="/volgende/">Volgende</a></div>
    <footer>Geschreven door Jan</footer>
  </article>
</main>
</body></html>"""

NO_STRUCTURE = """<html><body>
<div class="menu"><a href="/">Home</a> <a href="/diensten/">Diensten</a></div>
<div class="content"><h1>Welkom</h1><p>Dit is de tekst van de pagina.</p></div>
<div class="footer">Copyright 2026</div>
</body></html>"""


class WordCountTest(unittest.TestCase):
    def test_main_content_excludes_chrome(self):
        page = extract_page(WITH_CHROME)
        # Totaal blijft alle tekst in de body (incl. skip-link), zonder script/head.
        self.assertEqual(page.word_count, 3 + 2 + 7 + 3 + 2 + 11 + 5 + 6)
        # Alleen H1 + alinea; skip-link, header, nav, aside en footer tellen niet.
        self.assertEqual(page.main_word_count, 2 + 11)

    def test_nested_chrome_inside_main_content(self):
        page = extract_page(NESTED)
        self.assertEqual(page.word_count, 4 + 5 + 4 + 2 + 3)
        # header en footer binnen <article> tellen mee; aside en role=navigation niet.
        self.assertEqual(page.main_word_count, 4 + 5 + 3)

    def test_no_structure_is_none(self):
        page = extract_page(NO_STRUCTURE)
        self.assertEqual(page.word_count, 2 + 1 + 7 + 2)
        self.assertIsNone(page.main_word_count)

    def test_header_inside_article_only_is_not_structure(self):
        page = extract_page("<html><body><article><header>Kop</header><p>Tekst hier</p></article></body></html>")
        self.assertEqual(page.word_count, 3)
        self.assertIsNone(page.main_word_count)

    def test_skip_link_alone_is_not_structure(self):
        page = extract_page('<html><body><a class="sr-only" href="#c">Naar inhoud</a><p>Een twee drie</p></body></html>')
        self.assertEqual(page.word_count, 5)
        self.assertIsNone(page.main_word_count)

    def test_empty_document(self):
        page = extract_page("")
        self.assertEqual(page.word_count, 0)
        self.assertIsNone(page.main_word_count)


class HeadMetadataTest(unittest.TestCase):
    HTML = """<html lang="nl-NL"><head>
<link rel="alternate" hreflang="nl" href="https://x.nl/">
<link rel="alternate" hreflang="en" href="https://x.nl/en/">
<link rel="alternate" hreflang="x-default" href="https://x.nl/">
<link rel="alternate" type="application/rss+xml" href="https://x.nl/feed/">
<link rel="alternate" hreflang="de">
<meta property="og:title" content="  Eerste   titel ">
<meta property="og:title" content="Tweede titel">
<meta property="og:image" content="https://x.nl/og.jpg">
<meta property="og:description" content="">
<meta name="twitter:card" content="summary">
</head><body><p>Tekst</p></body></html>"""

    def test_hreflang(self):
        page = extract_page(self.HTML)
        self.assertEqual(page.lang, "nl-NL")
        # Alleen alternates mét hreflang én href.
        self.assertEqual(page.hreflang, [
            {"lang": "nl", "href": "https://x.nl/"},
            {"lang": "en", "href": "https://x.nl/en/"},
            {"lang": "x-default", "href": "https://x.nl/"},
        ])

    def test_open_graph(self):
        page = extract_page(self.HTML)
        # Eerste waarde wint, witruimte opgeschoond, lege waarden en niet-og: overgeslagen.
        self.assertEqual(page.open_graph, {"og:title": "Eerste titel", "og:image": "https://x.nl/og.jpg"})

    def test_no_head_metadata(self):
        page = extract_page("<html><body><p>Tekst</p></body></html>")
        self.assertEqual((page.hreflang, page.open_graph, page.lang), ([], {}, None))


class HeadingLevelsTest(unittest.TestCase):
    def test_menu_heading_before_h1_is_ignored(self):
        page = extract_page("""<html><body>
<header><nav><h3>Menu</h3><a href="/">Home</a></nav></header>
<main><h1>Titel</h1><h2>Sectie</h2><h3>Onderdeel</h3></main>
<footer><h4>Contact</h4></footer>
</body></html>""")
        self.assertEqual(page.heading_levels, [1, 2, 3])
        # Bestaande lijsten blijven gelijk.
        self.assertEqual((page.h1, page.h2), (["Titel"], ["Sectie"]))

    def test_h1_in_header_outside_main_counts(self):
        page = extract_page("""<html><body>
<header><h1>Paginatitel</h1><h2>Slogan</h2></header>
<main><h2>Inhoud</h2></main>
</body></html>""")
        self.assertEqual(page.heading_levels, [1, 2])
        self.assertEqual(page.h1, ["Paginatitel"])

    def test_header_inside_article_counts_as_content(self):
        page = extract_page("<html><body><article><header><h2>Kop</h2></header><h3>Sub</h3></article></body></html>")
        self.assertEqual(page.heading_levels, [2, 3])

    def test_capped(self):
        page = extract_page("<html><body>" + "<h2>x</h2>" * 80 + "</body></html>")
        self.assertEqual(len(page.heading_levels), 60)


class PlaceholderTextTest(unittest.TestCase):
    def test_lorem_ipsum_in_script_is_ignored(self):
        page = extract_page("""<html><head><title>Pagina</title></head><body>
<script>/* Lorem ipsum dolor sit amet, uit een thema */ var x = 1;</script>
<style>.a::after { content: "lorem ipsum"; }</style>
<p>Gewone tekst.</p></body></html>""")
        self.assertIsNone(page.placeholder_text)

    def test_lorem_ipsum_in_paragraph(self):
        lead = "Welkom bij ons bedrijf. " * 10
        page = extract_page(f"<html><body><p>{lead}  LOREM\n  Ipsum dolor sit amet, consectetur adipiscing elit. "
                            + "Sed do eiusmod tempor. " * 10 + "</p></body></html>")
        self.assertIsNotNone(page.placeholder_text)
        self.assertIn("LOREM Ipsum dolor", page.placeholder_text)
        self.assertLessEqual(len(page.placeholder_text), 160)
        self.assertNotIn("  ", page.placeholder_text)

    def test_word_inside_other_word_is_no_match(self):
        page = extract_page("<html><body><p>Doloremipsum en xlorem ipsumx</p></body></html>")
        self.assertIsNone(page.placeholder_text)


class ImageUrlsTest(unittest.TestCase):
    def test_lazy_src_before_src_and_data_urls_skipped(self):
        page = extract_page("""<html><body>
<img src="data:image/gif;base64,R0lGOD" data-src="/echt.jpg" alt="">
<img src="/gewoon.png" alt="">
<img src="data:image/svg+xml,%3Csvg%3E" alt="">
<img data-lazy-src="/lazy.webp" src="/klein.webp" alt="">
<img src="" alt="">
<img src="/gewoon.png" alt="">
<picture><source srcset="/bron.avif"><img src="/fallback.jpg" srcset="/groot.jpg 2x" alt=""></picture>
</body></html>""")
        self.assertEqual(page.image_urls, ["/echt.jpg", "/gewoon.png", "/lazy.webp", "/fallback.jpg"])
        # De tellingen blijven per <img>.
        self.assertEqual(page.images_total, 7)

    def test_capped(self):
        page = extract_page("<html><body>" + "".join(f'<img src="/{i}.jpg">' for i in range(80)) + "</body></html>")
        self.assertEqual(len(page.image_urls), 60)


# --- ronde 2: extra gegevens voor `facts` -------------------------------------------

class TitleAndMetaCountTest(unittest.TestCase):
    def test_title_in_svg_does_not_count(self):
        page = extract_page("""<html><head><title>Pagina</title></head><body>
<svg viewBox="0 0 10 10"><title>Pijl</title><path d="M0 0"/></svg>
<p>Tekst</p></body></html>""")
        self.assertEqual((page.title_count, page.title_in_body), (1, False))
        self.assertEqual(page.title, "Pagina")

    def test_self_closing_svg_does_not_hide_later_title(self):
        page = extract_page("<html><head><title>A</title></head><body><svg/><title>B</title></body></html>")
        self.assertEqual((page.title_count, page.title_in_body), (2, True))

    def test_title_and_meta_description_in_body(self):
        page = extract_page("""<html><head><title>Pagina</title>
<meta name="description" content="Kop"></head><body>
<title>Tweede</title><meta name="description" content="Body"></body></html>""")
        self.assertEqual((page.title_count, page.title_in_body), (2, True))
        self.assertEqual((page.meta_description_count, page.meta_description_in_body), (2, True))
        # Bestaand veld: eerste description.
        self.assertEqual(page.meta_description, "Kop")

    def test_head_ends_at_body_without_closing_tag(self):
        page = extract_page("<html><head><title>A</title><body><meta name='description' content='x'></body></html>")
        self.assertEqual((page.title_in_body, page.meta_description_in_body), (False, True))

    def test_document_without_head_tag(self):
        # De <head> mag ontbreken: wat vóór <body> staat, hoort bij de head.
        page = extract_page("<title>A</title><meta name=description content=x><p>Tekst</p>")
        self.assertEqual((page.title_count, page.title_in_body), (1, False))
        self.assertEqual((page.meta_description_count, page.meta_description_in_body), (1, False))

    def test_nothing(self):
        page = extract_page("<html><body><p>Tekst</p></body></html>")
        self.assertEqual((page.title_count, page.meta_description_count, page.canonical_count), (0, 0, 0))
        self.assertEqual((page.title_in_body, page.meta_description_in_body), (False, False))


class CanonicalAndHeadTagsTest(unittest.TestCase):
    def test_two_canonicals(self):
        page = extract_page("""<html><head>
<link rel="canonical" href="https://x.nl/a/">
<link rel="canonical" href="/b/">
<link rel="canonical" href="https://x.nl/a/">
</head><body></body></html>""")
        self.assertEqual(page.canonical_count, 3)
        self.assertEqual(page.canonicals, ["https://x.nl/a/", "/b/"])
        self.assertEqual(page.canonical, "https://x.nl/a/")

    def test_canonicals_capped(self):
        page = extract_page("".join(f'<link rel="canonical" href="/{i}">' for i in range(8)))
        self.assertEqual((page.canonical_count, len(page.canonicals)), (8, 5))

    def test_meta_refresh_with_url(self):
        page = extract_page('<head><meta http-equiv="Refresh" content="0; URL=https://x.nl/nieuw/"></head>')
        self.assertEqual(page.meta_refresh, "0; URL=https://x.nl/nieuw/")

    def test_meta_refresh_without_url_is_ignored(self):
        page = extract_page('<head><meta http-equiv="refresh" content="300"></head>')
        self.assertIsNone(page.meta_refresh)

    def test_viewport(self):
        page = extract_page('<head><meta name="viewport" content="width=device-width,  initial-scale=1"></head>')
        self.assertEqual(page.viewport, "width=device-width, initial-scale=1")
        self.assertIsNone(extract_page("<head></head>").viewport)

    def test_twitter_via_name_and_property(self):
        page = extract_page("""<head>
<meta name="twitter:card" content="summary_large_image">
<meta property="twitter:title" content="Titel">
<meta name="twitter:description" content="">
<meta name="twitter:image" content="https://x.nl/a.jpg">
<meta name="twitter:image" content="https://x.nl/b.jpg">
<meta name="twitter:site" content="@x">
</head>""")
        self.assertEqual(page.twitter, {
            "twitter:card": "summary_large_image", "twitter:title": "Titel", "twitter:image": "https://x.nl/a.jpg",
        })


class H1ImageTest(unittest.TestCase):
    def test_h1_with_only_an_image(self):
        page = extract_page('<body><h1><a href="/"><img src="/logo.svg" alt="Bakkerij  Jansen"></a></h1></body>')
        self.assertEqual((page.h1_alt_only, page.h1_img_alt), (True, "Bakkerij Jansen"))
        self.assertEqual(page.h1, [""])

    def test_h1_with_text_and_image(self):
        page = extract_page('<body><h1><img src="/i.png" alt="Icoon"> Dakgoot reinigen</h1></body>')
        self.assertEqual((page.h1_alt_only, page.h1_img_alt), (False, None))

    def test_h1_image_without_alt(self):
        page = extract_page('<body><h1><img src="/i.png" alt=""></h1></body>')
        self.assertEqual((page.h1_alt_only, page.h1_img_alt), (False, None))

    def test_only_first_h1_counts(self):
        page = extract_page('<body><h1>Titel</h1><h1><img src="/i.png" alt="Logo"></h1></body>')
        self.assertEqual((page.h1_alt_only, page.h1_img_alt), (False, None))


class ImageFactsTest(unittest.TestCase):
    def test_empty_long_alt_and_dimensions(self):
        long_alt = "Een hele lange beschrijving van de afbeelding " * 4
        page = extract_page(f"""<body>
<img src="/a.jpg" alt="" width="10" height="10">
<img src="/b.jpg" alt="  " width="10">
<img src="/c.jpg" alt="{long_alt}" width="10" height="10">
<img src="/d.jpg" alt="{long_alt}" height="10">
<img src="/e.jpg">
<img src="data:image/gif;base64,R0lGOD" alt="">
<img src="data:image/gif;base64,R0lGOD" data-src="/f.jpg" alt="Foto">
</body>""")
        self.assertEqual(page.images_empty_alt, 3)
        self.assertEqual(page.images_long_alt_count, 2)
        self.assertEqual(len(page.images_long_alt), 1)  # zelfde tekst één keer
        self.assertLessEqual(len(page.images_long_alt[0]), 160)
        self.assertTrue(page.images_long_alt[0].startswith("Een hele lange beschrijving"))
        # b (geen height), d (geen width), e (niets), lazy f; de data:-afbeelding niet.
        self.assertEqual(page.images_no_dimensions, 4)
        # Bestaande telling ongewijzigd: alleen e mist het alt-attribuut.
        self.assertEqual(page.images_missing_alt, 1)

    def test_alt_of_exactly_100_chars_is_not_long(self):
        page = extract_page(f'<img src="/a.jpg" alt="{"x" * 100}">')
        self.assertEqual(page.images_long_alt_count, 0)


class RawLinkDataTest(unittest.TestCase):
    def test_link_attrs_only_for_nofollow_or_target(self):
        page = extract_page("""<body>
<a href="/a">gewoon</a>
<a href="/b" rel="NoFollow">nofollow</a>
<a href="https://ext.nl/" target="_blank" rel="noopener">extern</a>
<a target="_blank">zonder href</a>
</body>""")
        self.assertEqual(page.link_attrs, [("/b", "nofollow", ""), ("https://ext.nl/", "noopener", "_blank")])

    def test_forms_and_assets(self):
        page = extract_page("""<head><link rel="stylesheet" href="/s.css"><script src="/a.js"></script>
<script>var x = 1;</script></head><body>
<form action="http://x.nl/post"></form><form></form>
<img src="/i.jpg"><img src="/i.jpg"></body>""")
        self.assertEqual(page.form_actions, ["http://x.nl/post"])
        self.assertEqual(page.asset_urls, ["/s.css", "/a.js", "/i.jpg"])


class DatesTest(unittest.TestCase):
    def test_jsonld_graph(self):
        page = extract_page("""<head><script type="application/ld+json">
{"@context": "https://schema.org", "@graph": [
  {"@type": "Organization", "name": "X"},
  {"@type": "Article", "datePublished": "2026-01-02T10:00:00+01:00", "dateModified": "2026-03-04"}
]}</script></head><body></body>""")
        self.assertEqual(page.jsonld_dates, {"published": "2026-01-02T10:00:00+01:00", "modified": "2026-03-04"})

    def test_nested_review_dates_are_ignored(self):
        page = extract_page("""<script type="application/ld+json">
{"@type": "Product", "review": {"@type": "Review", "datePublished": "2020-01-01"}}</script>""")
        self.assertEqual(page.jsonld_dates, {})


class MainTextTest(unittest.TestCase):
    def test_chrome_excluded_and_blocks_separated(self):
        page = extract_page(WITH_CHROME)
        lines = [line.strip() for line in page.main_text.split("\n") if line.strip()]
        self.assertEqual(lines, ["Dakgoot reinigen", "Wij reinigen uw dakgoot snel, veilig en voor een vaste prijs."])

    def test_no_structure_uses_all_text(self):
        page = extract_page(NO_STRUCTURE)
        for word in ("Home", "Welkom", "Copyright"):
            self.assertIn(word, page.main_text)

    def test_inline_tags_do_not_split_words_and_source_newlines_are_spaces(self):
        page = extract_page("<p>Dak<b>goot</b> reinigen\nis  nodig.</p><script>var x;</script>")
        self.assertEqual(" ".join(page.main_text.split()), "Dakgoot reinigen is nodig.")
        self.assertNotIn("\n", page.main_text.strip())

    def test_capped(self):
        page = extract_page("<p>" + "woord " * 20000 + "</p>")
        self.assertLessEqual(len(page.main_text), 60_000)


class Round3RawDataTest(unittest.TestCase):
    """Ronde 3: ruwe gegevens voor broken_anchors, mixed_content, de resource-ronde en schema."""

    HTML = """<html><head>
<link rel="stylesheet" href="/thema.css"><link rel="preload" href="/font.woff2" as="font">
<link rel="alternate stylesheet" href="http://www.klant.nl/oud.css">
<script src="/app.js"></script><script src="/app.js"></script><script>var inline;</script>
<script type="application/ld+json">{"@type": "Organization", "name": "Klant"}</script>
<script type="application/ld+json">{kapot</script>
</head><body>
<section id="diensten"><a name="oud-anker">x</a><div name="geen-anker"></div></section>
<img src="http://www.klant.nl/a.jpg" data-src="/lazy.jpg"><img src="data:image/gif;base64,R0lGOD">
<iframe src="http://www.youtube.com/embed/x"></iframe>
<video src="/film.mp4"><source src="http://cdn.klant.nl/film.webm"></video>
<a href="http://www.klant.nl/link-telt-niet">gewone link</a>
</body></html>"""

    def test_anchor_ids(self):
        page = extract_page(self.HTML)
        self.assertEqual(page.anchor_ids, {"diensten", "oud-anker"})

    def test_scripts_and_stylesheets(self):
        page = extract_page(self.HTML)
        self.assertEqual(page.script_urls, ["/app.js"])
        self.assertEqual(page.stylesheet_urls, ["/thema.css", "http://www.klant.nl/oud.css"])

    def test_embed_urls_without_links_and_data_urls(self):
        page = extract_page(self.HTML)
        self.assertEqual(page.embed_urls, [
            "/thema.css", "http://www.klant.nl/oud.css", "/app.js", "http://www.klant.nl/a.jpg",
            "http://www.youtube.com/embed/x", "/film.mp4", "http://cdn.klant.nl/film.webm",
        ])

    def test_jsonld_blocks_raw(self):
        page = extract_page(self.HTML)
        self.assertEqual(page.jsonld_blocks, ['{"@type": "Organization", "name": "Klant"}', "{kapot"])
        self.assertEqual(page.schema_types, ["Organization"])  # bestaand gedrag blijft


if __name__ == "__main__":
    unittest.main()
