"""Catalogus van de scan: blokken, hoofdregels en deelcontroles.

De indeling komt uit het document "Scanlijst iExist SEO/GEO-scan". Elk actiepunt
(`issue_type`) hangt aan één code uit die lijst: een deelcontrole ("O3.2") of, als
het document geen passende deelcontrole heeft, de hoofdregel zelf ("T5").

De catalogus wordt alleen bij het uitlezen gebruikt (mappers, router, export). Er
wordt niets van opgeslagen: een andere indeling vraagt dus geen migratie.

Nieuwe controle toevoegen: het type in `TYPE_CODES` zetten. Staat de code nog niet
in `_DOCUMENT`, dan hoort hij daar eerst bij.
"""
from __future__ import annotations

from dataclasses import dataclass

# Het document, regel voor regel:
#   "# fase N"        fase waar de volgende blokken bij horen
#   "[sleutel] Label" blok
#   "T5 Label"        hoofdregel (code zonder punt)
#   "T5.1 Label"      deelcontrole (code met punt)
_DOCUMENT = """
# fase 1
[techniek] Techniek
T1 Pagina niet bereikbaar, 4xx of 5xx
T1.1 Pagina geeft 5xx-fout of geen antwoord
T1.2 Pagina geeft 4xx-fout
T1.3 Pagina geeft time-out bij het ophalen
T1.4 Dev-hosts in de scan
T2 Redirect in de sitemap
T2.1 Sitemap-URL geeft 3xx
T3 Redirectketen, meer dan 1 stap
T3.1 Redirectketen van 2 of meer stappen
T3.2 Redirectloop
T4 Noindex-pagina in de sitemap
T4.1 Sitemap-URL met noindex
T5 Canonical wijst naar andere URL
T5.1 Canonical ontbreekt
T5.2 Canonical wijst naar 4xx, 5xx of redirect
T5.3 Canonical wijst naar een niet-canonieke pagina
T5.4 Meerdere of tegenstrijdige canonicals
T5.5 Canonical van HTTP naar HTTPS of omgekeerd
T5.6 Canonical-URL gewijzigd tussen runs
T6 Kapotte interne links
T6.1 Interne link naar 4xx
T6.2 Interne link naar 5xx
T6.3 Interne link naar een redirect
T6.4 Pagina zonder uitgaande links
T6.5 Interne nofollow-links in de pagina
T7 Backlinks naar kapotte pagina
T7.1 Verwijzende domeinen naar een 4xx- of 5xx-URL
T8 Sitemap-pagina geblokkeerd door robots.txt
T8.1 Sitemap-URL geblokkeerd voor Googlebot of Bingbot
T9 lang-attribuut ontbreekt
T9.1 lang-attribuut ontbreekt of is leeg
T9.2 lang-attribuut is ongeldig
T9.3 lang-attribuut komt niet overeen met hreflang
T10 Hreflang
T10.1 Ongeldige hreflang-code
T10.2 Geen self-reference
T10.3 Geen terugverwijzing (return tag)
T10.4 Doel van hreflang is kapot, redirect of niet-canoniek
T10.5 Meerdere pagina's voor dezelfde taal, of een pagina voor meerdere talen
T10.6 X-default ontbreekt
T10.7 Hreflang-groep niet volledig gecrawld
T11 Resources die kapot zijn
T11.1 JavaScript-bestand geeft 4xx
T11.2 Pagina met kapotte JavaScript
T11.3 CSS-bestand kapot, redirect of te groot
T11.4 Afbeelding kapot of redirect
T11.5 Resource via HTTP op een HTTPS-pagina
T12 Overige redirects
T12.1 302-redirect (tijdelijk)
T12.2 Meta refresh-redirect
T12.3 Redirect van een pagina die organisch verkeer krijgt
T12.4 Redirect naar een kapotte pagina
T12.5 Redirect-doel gewijzigd tussen runs
T13 Robots.txt technisch
T13.1 robots.txt niet bereikbaar
T13.2 robots.txt heeft een syntaxfout
T13.3 robots.txt heeft te veel redirects of een redirectloop
T13.4 robots.txt gewijzigd tussen runs
T14 Beveiliging en HTTPS
T14.1 HSTS-header ontbreekt
T14.2 X-Content-Type-Options-header ontbreekt
T14.3 X-Frame-Options-header ontbreekt
T14.4 Content-Security-Policy-header ontbreekt
T14.5 Referrer-Policy-header ontbreekt of is zwak
T14.6 HTTP geeft geen redirect naar HTTPS
T14.7 Onveilige externe links (target=_blank zonder noopener)
T14.8 Formulier op HTTP of met een onveilige formulier-URL
T15 Indexeerbaarheid en directives
T15.1 Noindex-pagina (meta robots of HTTP-header)
T15.2 Noindex-pagina ontvangt organisch verkeer
T15.3 Nofollow-pagina
T15.4 Pagina is van indexeerbaar naar niet-indexeerbaar gegaan, of andersom
T15.5 Noindex en nofollow tegelijk
T16 URL-structuur
T16.1 Dubbele slash in de URL
T16.2 Meer dan drie parameters in de URL
T16.3 Hoofdletters, underscores, spaties of niet-ASCII-tekens in de URL
T16.4 URL langer dan 115 tekens
T16.5 Interne zoekpagina's of tracking-parameters
T16.6 Gebroken bookmark (#anchor)
[on-page] On-page
O1 Title
O1.1 Title ontbreekt of is leeg
O1.2 Title korter dan 30 tekens
O1.3 Title langer dan 60 tekens
O1.4 Title dubbel over pagina's
O1.5 Meerdere title-tags op een pagina
O1.6 Title onder 200 pixels
O1.7 Title boven 561 pixels
O1.8 Title gelijk aan de H1
O1.9 Title buiten de head
O1.10 Title gewijzigd tussen runs
O1.11 Page-title en SERP-title komen niet overeen
O2 Meta description
O2.1 Meta description ontbreekt of is leeg
O2.2 Meta description korter dan 70 tekens
O2.3 Meta description korter dan 400 pixels
O2.4 Meta description langer dan 160 tekens
O2.5 Meta description dubbel over pagina's
O2.6 Meerdere meta description-tags op een pagina
O2.7 Meta description buiten de head
O2.8 Meta description gewijzigd tussen runs
O3 H1
O3.1 H1 ontbreekt (geen H1 op de pagina)
O3.2 Meerdere H1's op een pagina
O3.3 H1 dubbel over pagina's
O3.4 H1 langer dan 70 tekens
O3.5 H1 niet in volgorde in de kopstructuur
O3.6 H1 bevat een afbeelding met alt-tekst
O3.7 H1 gelijk aan de title
O3.8 H1 alleen in de gerenderde HTML, of door JavaScript aangepast
O3.9 Plaatsnaam in de H1 (lokale signalen)
O3.10 H1 gewijzigd of ontbrekend in een latere run
O4 Open Graph
O4.1 og:title, og:description of og:image ontbreekt
O4.2 Open Graph-URL wijkt af van de canonical
O4.3 X (Twitter)-card ontbreekt of is onvolledig
[content] Content
C1 Afbeeldingen
C1.1 Alt-attribuut ontbreekt
C1.2 Alt-tekst is leeg (attribuut aanwezig)
C1.3 Alt-tekst langer dan 100 tekens
C1.4 Achtergrondafbeelding zonder tekstalternatief
C1.5 Afbeelding met verkeerde afmeting
C1.6 Afbeelding zonder breedte- en hoogte-attributen
C1.7 Afbeelding groter dan 100 kB
C2 Weinig content
C2.1 Minder dan 200 woorden hoofdinhoud
C2.2 Woordaantal gewijzigd tussen runs
C2.3 Minder dan 150 woorden in de ruwe HTML
C3 Dunne of identieke content
C3.1 Exact dezelfde tekst op meerdere URL's
C3.2 Bijna-dubbele of semantisch vergelijkbare tekst
C3.3 Pagina met een hoog AI-contentniveau
C3.4 Soft 404
C3.5 Lage relevantie van de content
C4 Lorem ipsum-tekst
C4.1 Lorem ipsum-placeholdertekst op de pagina
C5 Leesbaarheid en taal
C5.1 Tekst is moeilijk leesbaar (Flesch)
C5.2 Tekst is zeer moeilijk leesbaar
C5.3 Spelfouten en grammaticafouten
[performance] Performance
P1 TTFB
P1.1 TTFB boven 800 ms
P1.2 Trage serverrespons voor AI-crawlers
P2 LCP
P2.1 LCP boven 2,5 s (matig) of boven 4 s (slecht)
P2.2 LCP-afbeelding wordt te laat gevonden
P3 CLS
P3.1 CLS boven 0,1 (matig) of 0,25 (slecht)
P3.2 Afbeeldingen zonder maatattributen veroorzaken layoutverschuiving
P4 INP
P4.1 INP boven 200 ms (veldmeting) of boven 500 ms
P5 TBT zonder velddata
P5.1 TBT boven 200 ms (matig) of boven 600 ms (slecht), alleen zonder velddata
P6 Paginagewicht
P6.1 Pagina zwaarder dan 2.667 KiB (matig) of 4.000 KiB (slecht)
P6.2 HTML-bestand te groot
P6.3 Afbeelding groter dan 100 kB
P6.4 Afbeeldingen niet geoptimaliseerd voor levering
P6.5 Tekst niet gecomprimeerd
P6.6 Document gebruikt plugins
P7 PageSpeed-audits
P7.1 CSS en JavaScript niet geminificeerd
P7.2 Ongebruikte CSS of JavaScript
P7.3 Render-blokkerende verzoeken
P7.4 Cache-levensduur te kort
P7.5 Overige PSI-audits
P8 Mobiele gebruiksvriendelijkheid
P8.1 Viewport niet ingesteld
P8.2 Tekst te klein
P8.3 Tap-doelen te klein of te dicht op elkaar
P8.4 Inhoud niet goed op schermgrootte
[ai] AI-vindbaarheid
A1 robots.txt aanwezig
A1.1 robots.txt bestaat en geeft status 200
A2 AI-bots geblokkeerd in robots.txt
A2.1 Een van de 12 user-agents is geblokkeerd
A2.2 Inconsistent beleid voor AI-trainingsbots
A3 XML-sitemap vermeld in robots.txt
A3.1 Sitemap-regel ontbreekt in robots.txt
A4 llms.txt
A4.1 /llms.txt bestaat en geeft status 200
A4.2 Inhoud van llms.txt is bruikbaar
A5 Structured data-aandeel
A5.1 Aandeel pagina's met structured data
A5.2 Schema.org-validatiefouten
A5.3 Google rich results-fouten
A5.4 Parse-fouten in structured data
A6 Organization- en WebSite-schema op de homepage
A6.1 Organization-schema op de homepage
A6.2 WebSite-schema op de homepage
A7 Content zonder JavaScript
A7.1 Homepage minder dan 150 woorden in de ruwe HTML
A7.2 Subpagina's minder dan 150 woorden in de ruwe HTML
A7.3 Links of content alleen via JavaScript
A7.4 Canonical of noindex alleen in de gerenderde HTML
A7.5 Pagina's met geblokkeerde resources of JavaScript-fouten
A8 Ahrefs AI-vindbaarheid, aanvullend
A8.1 Artikelpagina zonder Article-schema
A8.2 Artikel zonder machine-leesbare datum
A8.3 Datum gewijzigd ontbreekt of is niet bijgewerkt na een wijziging
A8.4 Content niet ververst in 12 maanden of langer
A8.5 FAQ-pagina zonder FAQPage-schema
A8.6 Categoriepagina zonder ItemList-schema
A8.7 Productpagina zonder Product-schema
A8.8 Gewijzigde pagina's niet ingediend bij IndexNow
A8.9 Langzame serverrespons voor AI-crawlers
[verrijking] Verrijking
V1 Ahrefs-data
V1.1 Domain Rating
V1.2 Verwijzende domeinen
V1.3 Backlinks totaal
V1.4 Organisch verkeer gedaald
V1.5 Top-pagina's op verkeer
V1.6 Kapotte backlinks
V2 ProRankTracker AI-zichtbaarheid
V2.1 AI-zichtbaarheid per platform

# fase 2
[sitemaps] Sitemaps
S1 sitemap_index.xml bereikbaar
S1.1 sitemap_index.xml geeft status 200
S1.2 Sitemap heeft een syntaxfout of een verkeerd formaat
S2 HTML-sitemap
S2.1 HTML-sitemap aanwezig
S3 Inhoud van de sitemap
S3.1 Sitemap groter dan 50 MB of met meer dan 50.000 URL's
S3.2 Sitemap bevat URL's buiten de scope van de site
S3.3 Pagina staat in meerdere sitemaps
S3.4 Aantal sitemap-URL's gewijzigd tussen runs
S3.5 Indexeerbare pagina staat niet in de sitemap
S3.6 Sitemap-URL geeft 4xx, 5xx, een redirect, noindex of is niet-canoniek
[schema] Schema.org
SC1 Organization of LocalBusiness
SC1.1 Organization- of LocalBusiness-schema op de homepage
SC1.2 NAP (naam, adres, telefoon) in het schema
SC1.3 KvK-nummer in het schema
SC1.4 Openingstijden in het LocalBusiness-schema
SC2 BreadcrumbList
SC2.1 BreadcrumbList op 90% of meer van de subpagina's
SC3 Service-schema
SC3.1 Service-schema op de dienstenpagina's
SC3.2 Service met areaServed op de landingspagina's
SC4 Overige types
SC4.1 Product-schema op productpagina's
SC4.2 BlogPosting of Article op artikelpagina's
SC4.3 Person-schema voor de auteur
SC4.4 FAQPage-schema
SC4.5 JobPosting-schema bij vacatures
SC5 Webshop-schema
SC5.1 Brand, ItemList en AggregateRating
[entiteit] Entiteit & vertrouwen
E1 sameAs-links
E1.1 sameAs naar LinkedIn, Facebook, Instagram, TikTok en YouTube
E1.2 sameAs naar Google Bedrijfsprofiel en Bing Places
E2 Over ons-pagina
E2.1 Over ons-pagina aanwezig
E3 KvK- en BTW-nummer
E3.1 KvK-nummer zichtbaar op de site
E3.2 BTW-nummer zichtbaar op de site
E4 Voorwaarden en privacyverklaring
E4.1 Algemene voorwaarden aanwezig en geven status 200
E4.2 Privacyverklaring aanwezig en geeft status 200
E5 Contactpagina
E5.1 Contactpagina bereikbaar
E5.2 Telefoon- of mailto-link aanwezig
E6 Auteursbio
E6.1 Auteursblok op artikelen
[crawl] Crawlbaarheid & indexatie
K1 Canonicals ontbreken of wijzen elders heen
K1.1 Canonicals ontbreken of wijzen elders heen
K2 Vervuiling in de sitemap
K2.1 Parameter-URL's in de sitemap
K2.2 Tag-, auteurs- of paginatie-URL's in de sitemap
K2.3 Verlopen vacatures in de sitemap
K2.4 Noindex-, redirect- of 4xx-URL's in de sitemap
K3 Redirects en 404's
K3.1 Redirectketens en 404's
K4 Interne links naar een 404
K4.1 Interne links naar een 404
K5 Core Web Vitals
K5.1 CWV-telling uit fase 1 op alle sitemap-URL's
K6 Klikdiepte groter dan 3
K6.1 Pagina op klikdiepte 4 of meer
K7 Paginatie
K7.1 Paginatie-links ontbreken of zijn gebroken
K8 Weespagina's
K8.1 Pagina in de sitemap zonder interne inlinks
K8.2 Weespagina met verkeer of backlinks
K9 Dunne of identieke content
K9.1 Dunne of identieke content
K10 Pagina met één dofollow interne inlink
K10.1 Pagina heeft maar één dofollow inlink
K11 Pagina met alleen nofollow interne inlinks
K11.1 Pagina heeft alleen nofollow inlinks
K12 Pagina met alleen inlinks van niet-indexeerbare pagina's
K12.1 Pagina heeft alleen inlinks van niet-indexeerbare pagina's
K13 Niet-crawlbare interne links
K13.1 Pagina's met niet-crawlbare interne outlinks
[ai-bots] AI-bots
B1 Toegang via robots.txt
B1.1 Per AI-bot toegestaan in robots.txt
B2 Toegang via CDN of firewall
B2.1 Echte verzoeken met de AI-bot user-agents krijgen 2xx, geen 403 of 429
B3 Content zonder JavaScript op dienst-, product-, blog- en over-ons-pagina's
B3.1 Subpagina's met te weinig tekst in de ruwe HTML
B4 llms.txt
B4.1 llms.txt aanwezig en bruikbaar
[lokaal] Lokaal & extern
L1 NAP per platform
L1.1 NAP gelijk op de 7 platforms
L2 Google Bedrijfsprofiel en Bing Places geclaimd
L2.1 Profielen zijn geclaimd en kloppen
L3 Bedrijvengidsen consistent
L3.1 Vermeldingen in bedrijvengidsen zijn consistent
L4 Bing Webmaster
L4.1 Bing Webmaster ingesteld
L5 IndexNow
L5.1 Gewijzigde pagina's ingediend bij IndexNow

# fase 3
[content-onpage] Content & onpage
F1 Titles en meta's na correctie opnieuw controleren
F1.1 Opnieuw controleren van title en meta description na correctie
F2 Interne links naar 4xx, 5xx of een redirect
F2.1 Interne links naar 4xx, 5xx of een redirect
F3 Meta title: maximaal 60 tekens en 580 pixels
F3.1 Title langer dan 60 tekens
F3.2 Title breder dan 580 pixels (geschat)
F4 Meta description: maximaal 160 tekens en 920 pixels
F4.1 Meta description langer dan 160 tekens of 920 pixels
F5 Minder dan 300 woorden eigen tekst
F5.1 Minder dan 300 woorden eigen tekst
F6 Koppen
F6.1 Geen H1 of meerdere H1's
F6.2 H2 ontbreekt
F6.3 H2 dubbel over pagina's
F6.4 Kopniveau wordt overgeslagen
F6.5 300 of meer woorden zonder H2
F6.6 Meerdere H2's (logische hiërarchie, informatief)
F6.7 H2 langer dan 70 tekens
F7 Scanbaarheid
F7.1 400 woorden of meer zonder lijst of tabel
F8 Antwoord-eerst
F8.1 Geen eerste alinea
F8.2 Eerste alinea langer dan 90 woorden
F9 FAQ op dienst-, landings-, product- en categoriepagina's
F9.1 FAQ-blok of FAQPage-schema ontbreekt
F10 E-E-A-T
F10.1 Geen afbeeldingen, reviews of auteur op de pagina
F11 Conversie
F11.1 Geen CTA, formulier, tel- of mailto-link
F12 Interne ankerteksten
F12.1 Interne links met generieke ankertekst
F12.2 Interne links zonder ankertekst
F12.3 Blog zonder link naar een dienstenpagina
F13 Afbeeldingen: alt-tekst en bestandsnaam
F13.1 Alt-tekst ontbreekt
F13.2 Nietszeggende bestandsnaam
F14 Lokale signalen
F14.1 Plaatsnaam in title, H1, meta description en eerste alinea
F15 Ontbrekende landingspagina's, blogs, FAQ-pagina en cases
F15.1 Ontbrekende pagina's signaleren
F16 Uniek en door een expert geschreven
F16.1 Content is uniek en door een expert geschreven
F17 AI-beoordeling van 25 pagina's
F17.1 Zoekwoord, intentie, leesbaarheid, meta's, E-E-A-T, links en alt-teksten

# fase 4
[kwartaal] Kwartaal GEO
Q1 Vergelijking met de vorige ronde
Q1.1 Verschil per URL ten opzichte van de vorige run, voor alle fase 1-regels
Q2 Nieuwe, verdwenen en kapotgegane pagina's
Q2.1 Pagina's die nieuw, verdwenen of kapot zijn sinds de vorige run
Q3 Search Console
Q3.1 Klikken met 20% gedaald
Q3.2 Sitemapfouten
Q3.3 URL-inspectie, tot 500 URL's
Q3.4 Rich results-fouten
Q4 Bing Webmaster
Q4.1 Index gedaald
Q4.2 Crawlfouten
Q4.3 Malware
Q4.4 Sitemapstatus
Q5 Schema-validatie
Q5.1 Ongeldige JSON, ontbrekende verplichte en aanbevolen velden, verdwenen types
Q6 Ahrefs-vergelijking
Q6.1 DR, verwijzende domeinen, backlinks, verkeer en zoekwoorden per periode
Q7 Posities uit de tracker
Q7.1 Top 3, top 10, gestegen en gedaald
Q8 Handmatig
Q8.1 ProRankTracker-overzicht en de maandrapportage
"""

# Bij welke code een issue_type hoort. Fase 2-actiepunten heten `geo_<itemsleutel>`;
# hieronder staat de itemsleutel zonder dat voorvoegsel (zie `entry_for`).
TYPE_CODES: dict[str, str] = {
    # --- fase 1: techniek ---
    "fetch_error": "T1.1",
    "status_5xx": "T1.1",
    "status_4xx": "T1.2",
    "redirect_in_sitemap": "T2.1",
    "redirect_chain": "T3.1",
    "noindex_in_sitemap": "T4.1",
    "canonical_mismatch": "T5",
    "canonical_missing": "T5.1",
    "broken_links": "T6.1",
    "broken_backlinks": "T7.1",
    "robots_blocked_in_sitemap": "T8.1",
    "lang_missing": "T9.1",
    "hreflang_invalid": "T10.1",
    "hreflang_no_return": "T10.3",
    "hreflang_target_broken": "T10.4",
    "fetch_timeout": "T1.3",
    "dev_host": "T1.4",
    "redirect_loop": "T3.2",
    "canonical_multiple": "T5.4",
    "canonical_protocol": "T5.5",
    "no_outlinks": "T6.4",
    "internal_nofollow": "T6.5",
    "lang_invalid": "T9.2",
    "lang_hreflang_mismatch": "T9.3",
    "hreflang_no_self": "T10.2",
    "hreflang_conflict": "T10.5",
    "hreflang_no_x_default": "T10.6",
    "redirect_temporary": "T12.1",
    "meta_refresh": "T12.2",
    "redirect_with_traffic": "T12.3",
    "redirect_to_broken": "T12.4",
    "header_hsts_missing": "T14.1",
    "header_xcto_missing": "T14.2",
    "header_xfo_missing": "T14.3",
    "header_csp_missing": "T14.4",
    "header_referrer_policy": "T14.5",
    "unsafe_blank_links": "T14.7",
    "insecure_form": "T14.8",
    "noindex_page": "T15.1",
    "noindex_with_traffic": "T15.2",
    "nofollow_page": "T15.3",
    "noindex_nofollow": "T15.5",
    "url_double_slash": "T16.1",
    "url_many_params": "T16.2",
    "url_characters": "T16.3",
    "url_too_long": "T16.4",
    "url_search_tracking": "T16.5",
    "canonical_target_broken": "T5.2",
    "canonical_target_not_canonical": "T5.3",
    "broken_links_5xx": "T6.2",
    "links_to_redirect": "T6.3",
    "hreflang_not_crawled": "T10.7",
    "js_broken": "T11.1",
    "css_broken": "T11.3",
    "image_broken": "T11.4",
    "mixed_content": "T11.5",
    "ai_robots_unreachable": "T13.1",
    "ai_robots_syntax": "T13.2",
    "ai_robots_redirects": "T13.3",
    "ai_http_redirect": "T14.6",
    "broken_anchor": "T16.6",
    "page_js_broken": "T11.2",
    # --- fase 1: on-page ---
    "title_multiple": "O1.5",
    "title_px_short": "O1.6",
    "title_px_long": "O1.7",
    "title_equals_h1": "O1.8",
    "title_outside_head": "O1.9",
    "meta_px_short": "O2.3",
    "meta_multiple": "O2.6",
    "meta_outside_head": "O2.7",
    "h1_too_long": "O3.4",
    "h1_image_only": "O3.6",
    "h1_no_place": "O3.9",
    "og_url_mismatch": "O4.2",
    "twitter_card_incomplete": "O4.3",
    "serp_title_mismatch": "O1.11",
    "h1_multiple_rendered": "O3.2",
    "h1_rendered_only": "O3.8",
    "title_missing": "O1.1",
    "title_too_short": "O1.2",
    "title_too_long": "O1.3",
    "title_duplicate": "O1.4",
    "meta_missing": "O2.1",
    "meta_too_short": "O2.2",
    "meta_too_long": "O2.4",
    "meta_duplicate": "O2.5",
    "h1_missing": "O3.1",
    "h1_multiple": "O3.2",
    "h1_duplicate": "O3.3",
    "h1_not_first": "O3.5",
    "og_incomplete": "O4.1",
    # --- fase 1: content ---
    "images_missing_alt": "C1.1",
    "image_too_large": "C1.7",
    "thin_content": "C2.1",
    "placeholder_text": "C4.1",
    "images_empty_alt": "C1.2",
    "images_long_alt": "C1.3",
    "images_no_dimensions": "C1.6",
    "raw_html_few_words": "C2.3",
    "duplicate_content": "C3.1",
    "near_duplicate_content": "C3.2",
    "soft_404": "C3.4",
    "hard_to_read": "C5.1",
    "very_hard_to_read": "C5.2",
    "image_wrong_size": "C1.5",
    "background_image_no_alt": "C1.4",
    "ai_content_likely": "C3.3",
    "low_relevance": "C3.5",
    "spelling_errors": "C5.3",
    # --- fase 1: performance ---
    "html_too_large": "P6.2",
    "viewport_missing": "P8.1",
    "ai_bot_response_time": "P1.2",
    "psi_lcp_discovery": "P2.2",
    "psi_unsized_images": "P3.2",
    "cwv_tbt": "P5.1",
    "psi_image_delivery": "P6.4",
    "psi_text_compression": "P6.5",
    "psi_plugins": "P6.6",
    "psi_unminified": "P7.1",
    "psi_unused_code": "P7.2",
    "psi_render_blocking": "P7.3",
    "psi_cache_ttl": "P7.4",
    "psi_other": "P7.5",
    "psi_font_size": "P8.2",
    "psi_tap_targets": "P8.3",
    "psi_content_width": "P8.4",
    "mobile_small_text": "P8.2",
    "mobile_tap_targets": "P8.3",
    "mobile_content_width": "P8.4",
    "slow_response": "P1.1",
    "cwv_lcp": "P2.1",
    "cwv_cls": "P3.1",
    "cwv_inp": "P4.1",
    "cwv_page_weight": "P6.1",
    # --- fase 1: AI-vindbaarheid ---
    "ai_robots_txt": "A1.1",
    "ai_ai_bots_blocked": "A2.1",
    "ai_page_access": "A2",
    "ai_sitemap": "A3.1",
    "ai_llms_txt": "A4.1",
    "ai_schema_coverage": "A5.1",
    "ai_org_schema": "A6.1",
    "ai_website_schema": "A6.2",
    "ai_ssr_content": "A7.1",
    "ai_bots_inconsistent": "A2.2",
    "ai_llms_txt_content": "A4.2",
    "article_no_date": "A8.2",
    "article_no_modified": "A8.3",
    "content_stale": "A8.4",
    "schema_invalid": "A5.2",
    "schema_parse_error": "A5.4",
    "js_only_content": "A7.3",
    "js_changes_indexing": "A7.4",
    "js_errors": "A7.5",
    # --- fase 2 (itemsleutels) ---
    "sitemap_xml": "S1.1",
    "sitemap_syntax": "S1.2",
    "sitemap_html": "S2.1",
    "sitemap_size": "S3.1",
    "sitemap_scope": "S3.2",
    "sitemap_duplicates": "S3.3",
    "sitemap_missing_pages": "S3.5",
    "schema_organization": "SC1.1",
    "schema_org_nap": "SC1.2",
    "schema_breadcrumb": "SC2.1",
    "schema_service": "SC3.1",
    "schema_service_local": "SC3.2",
    "schema_product": "SC4.1",
    "schema_article": "SC4.2",
    "schema_person": "SC4.3",
    "schema_faq": "SC4.4",
    "schema_jobposting": "SC4.5",
    "schema_brand": "SC5.1",
    "schema_itemlist": "SC5.1",
    "schema_rating": "SC5.1",
    "sameas_linkedin": "E1.1",
    "sameas_facebook": "E1.1",
    "sameas_instagram": "E1.1",
    "sameas_tiktok": "E1.1",
    "sameas_youtube": "E1.1",
    "sameas_gmb": "E1.2",
    "sameas_bing_places": "E1.2",
    "sameas_other": "E1",
    "about_page": "E2.1",
    "trust_kvk": "E3.1",
    "trust_btw": "E3.2",
    "trust_terms": "E4.1",
    "trust_privacy": "E4.2",
    "trust_contact": "E5.1",
    "authors_bio": "E6.1",
    "canonicals": "K1.1",
    "sitemap_parameter_urls": "K2.1",
    "sitemap_archive_urls": "K2.2",
    "sitemap_expired_jobs": "K2.3",
    "sitemap_exclusions": "K2.4",
    "redirects_404": "K3.1",
    "internal_404_links": "K4.1",
    "core_web_vitals": "K5.1",
    "click_depth": "K6.1",
    "pagination": "K7.1",
    "orphan_pages": "K8.1",
    "thin_duplicate": "K9.1",
    "single_inlink": "K10.1",
    "nofollow_inlinks": "K11.1",
    "nonindexable_inlinks": "K12.1",
    "uncrawlable_links": "K13.1",
    "robots_txt": "B1",
    "ai_access_robots": "B1.1",
    "ai_access_cdn": "B2.1",
    # De homepage (B3) staat als actiepunt in fase 1 (ai_ssr_content); de subpagina's zijn B3.1.
    "ssr_content": "B3",
    "ssr_subpages": "B3.1",
    "llms_txt": "B4.1",
    "nap_linkedin": "L1.1",
    "nap_facebook": "L1.1",
    "nap_instagram": "L1.1",
    "nap_tiktok": "L1.1",
    "nap_youtube": "L1.1",
    "nap_gmb": "L1.1",
    "nap_bing_places": "L1.1",
    "gmb_claimed": "L2.1",
    "bing_places_claimed": "L2.1",
    "directories_consistent": "L3.1",
    "bing_webmaster": "L4.1",
    "indexnow": "L5.1",
    # --- fase 3 ---
    "c3_meta_fixed": "F1.1",
    "c3_redirects_404": "F2.1",
    "c3_meta_title": "F3",
    "c3_meta_description": "F4.1",
    "c3_keywords": "F5.1",
    "c3_headings": "F6",
    "c3_scannable": "F7.1",
    "c3_answer_first": "F8",
    "c3_faq": "F9.1",
    "c3_eeat": "F10.1",
    "c3_conversion": "F11.1",
    "c3_internal_links": "F12",
    "c3_images": "F13",
    "c3_local": "F14.1",
    "c3_landing_pages": "F15.1",
    "c3_blogs": "F15.1",
    "c3_other_content": "F15.1",
    "c3_unique_expert": "F16.1",
    # --- fase 4 ---
    "c4_ai_scan": "Q1.1",
    "c4_new_pages": "Q2.1",
    "c4_search_console": "Q3",
    "c4_bing_webmaster": "Q4",
    "c4_schema_validation": "Q5.1",
    "c4_proranktracker": "Q8.1",
    "c4_monthly_report": "Q8.1",
}

GEO_PREFIX = "geo_"
FALLBACK_GROUP = "X"
FALLBACK_SECTION = "overig"


@dataclass(frozen=True)
class CatalogEntry:
    code: str           # "O3.2", of "O3" als het type aan de hoofdregel zelf hangt
    label: str          # tekst van de deelcontrole uit het document
    group: str          # code van de hoofdregel, "O3"
    group_label: str    # "H1"
    section: str        # sleutel van het blok, "on-page"
    section_label: str  # "On-page"
    phase: int          # fase uit het document (0 = buiten het document)
    rank: int           # plaats in het document, om op te sorteren


def _parse() -> tuple[dict[str, CatalogEntry], list[tuple[str, str, int]]]:
    entries: dict[str, CatalogEntry] = {}
    sections: list[tuple[str, str, int]] = []
    phase = 0
    section = section_label = ""
    group = group_label = ""
    for rank, raw in enumerate(_DOCUMENT.splitlines()):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            phase = int(line.split()[-1])
            continue
        if line.startswith("["):
            key, _, label = line[1:].partition("]")
            section, section_label = key.strip(), label.strip()
            sections.append((section, section_label, phase))
            continue
        code, _, label = line.partition(" ")
        if "." not in code:
            group, group_label = code, label.strip()
        entries[code] = CatalogEntry(
            code=code, label=label.strip(), group=group, group_label=group_label,
            section=section, section_label=section_label, phase=phase, rank=rank,
        )
    return entries, sections


ENTRIES, SECTIONS = _parse()
FALLBACK = CatalogEntry(
    code=FALLBACK_GROUP, label="Overig", group=FALLBACK_GROUP, group_label="Overig",
    section=FALLBACK_SECTION, section_label="Overig", phase=0, rank=10**6,
)


def code_for(issue_type: str) -> str | None:
    """Code uit het document voor een issue_type of checklistsleutel; None als die er niet is."""
    key = str(issue_type or "")
    code = TYPE_CODES.get(key)
    if code is None and key.startswith(GEO_PREFIX):
        code = TYPE_CODES.get(key[len(GEO_PREFIX):])
    return code


def entry_for(issue_type: str) -> CatalogEntry:
    """Plek van een issue_type in de catalogus; onbekende types vallen onder "Overig"."""
    return ENTRIES.get(code_for(issue_type) or "", FALLBACK)


def code_label(entry: CatalogEntry) -> str | None:
    """Tekst van de controle bij de code van `entry`, voor naast de code in de UI.

    Bij een type op een hoofdregel zelf ("T5") is dat de tekst van de hoofdregel; onder
    "Overig" (X) None, want daar hoort geen controle uit het document bij.
    """
    return None if entry.code == FALLBACK_GROUP else entry.label


def types_in_group(group: str, issue_types: list[str] | None = None) -> list[str]:
    """Alle issue_types van één hoofdregel (bijv. "O3").

    `issue_types`: de types waaruit gekozen wordt (standaard alles in `TYPE_CODES`).
    Geef de types van een scan mee om ook `geo_…`-types te vinden.
    """
    pool = list(TYPE_CODES) if issue_types is None else issue_types
    return [t for t in pool if entry_for(t).group == group]
