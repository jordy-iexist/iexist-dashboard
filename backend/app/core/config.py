from pathlib import Path

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent.parent
PRIMARY_ENV_FILE = BASE_DIR / ".env"
FALLBACK_ENV_FILE = BASE_DIR / ".env.example"
ENV_FILE = PRIMARY_ENV_FILE if PRIMARY_ENV_FILE.exists() else FALLBACK_ENV_FILE


class Settings(BaseSettings):
    database_url: str = Field(
        default="postgresql+psycopg://app:app@localhost:5432/csv_blog_generator",
        validation_alias="DATABASE_URL",
    )
    postgrest_url: str = Field(
        default="http://localhost:3001",
        validation_alias="POSTGREST_URL",
    )
    postgrest_timeout_seconds: float = Field(
        default=20.0,
        validation_alias="POSTGREST_TIMEOUT_SECONDS",
    )
    jwt_secret_key: str = Field(
        default="",
        validation_alias="JWT_SECRET_KEY",
    )
    jwt_algorithm: str = Field(default="HS256", validation_alias="JWT_ALGORITHM")
    jwt_access_token_expire_minutes: int = Field(
        default=60 * 24,
        validation_alias=AliasChoices(
            "JWT_ACCESS_TOKEN_EXPIRE_MINUTES",
            "JWT_ACCESS_TOKEN_EXPIRES_MINUTES",
        ),
    )
    jwt_refresh_token_expires_days: int = Field(
        default=30,
        validation_alias="JWT_REFRESH_TOKEN_EXPIRES_DAYS",
    )
    backend_public_url: str = Field(
        default="http://127.0.0.1:8000",
        validation_alias=AliasChoices("BACKEND_PUBLIC_URL", "MEDIA_BASE_URL"),
    )
    storage_root: str = Field(
        default=str(BASE_DIR / "media"),
        validation_alias=AliasChoices("STORAGE_ROOT", "MEDIA_ROOT"),
    )
    storage_signing_secret: str = Field(
        default="",
        validation_alias="STORAGE_SIGNING_SECRET",
    )
    cors_allowed_origins: str = Field(
        default="http://localhost:3000,https://app.blogdrip.com",
        validation_alias=AliasChoices("CORS_ALLOWED_ORIGINS", "CORS_ORIGINS"),
    )
    openai_api_key: str = Field(
        default="",
        validation_alias="OPENAI_API_KEY",
    )
    redis_url: str = Field(
        default="redis://localhost:6379/0", validation_alias="REDIS_URL"
    )
    worker_concurrency: int = Field(default=3, validation_alias="WORKER_CONCURRENCY")
    wordpress_credentials_key: str = Field(
        default="",
        validation_alias="WORDPRESS_CREDENTIALS_KEY",
    )
    wordpress_request_timeout_seconds: float = Field(
        default=20.0,
        validation_alias="WORDPRESS_REQUEST_TIMEOUT_SECONDS",
    )
    blog_images_bucket: str = Field(
        default="blog-images",
        validation_alias="BLOG_IMAGES_BUCKET",
    )
    blog_image_max_size_bytes: int = Field(
        default=5 * 1024 * 1024,
        validation_alias="BLOG_IMAGE_MAX_SIZE_BYTES",
    )
    blog_image_signed_url_ttl_seconds: int = Field(
        default=3600,
        validation_alias="BLOG_IMAGE_SIGNED_URL_TTL_SECONDS",
    )
    openai_image_model: str = Field(
        default="gpt-image-2.5-sunburst",
        validation_alias="OPENAI_IMAGE_MODEL",
    )
    openai_image_responses_model: str = Field(
        default="gpt-5",
        validation_alias="OPENAI_IMAGE_RESPONSES_MODEL",
    )
    openai_image_size: str = Field(
        default="2048x1152",
        validation_alias="OPENAI_IMAGE_SIZE",
    )
    openai_image_quality: str = Field(
        default="auto",
        validation_alias="OPENAI_IMAGE_QUALITY",
    )
    openai_image_output_format: str = Field(
        default="jpeg",
        validation_alias="OPENAI_IMAGE_OUTPUT_FORMAT",
    )
    openai_image_output_compression: int = Field(
        default=80,
        ge=0,
        le=100,
        validation_alias="OPENAI_IMAGE_OUTPUT_COMPRESSION",
    )
    serpapi_api_key: str = Field(
        default="",
        validation_alias="SERPAPI_API_KEY",
    )
    serpapi_timeout_seconds: float = Field(
        default=20.0,
        validation_alias="SERPAPI_TIMEOUT_SECONDS",
    )
    serpapi_results_depth: int = Field(
        default=20,
        ge=1,
        le=100,
        validation_alias="SERPAPI_RESULTS_DEPTH",
    )
    serpapi_max_requests_per_scan: int = Field(
        default=25,
        ge=1,
        validation_alias="SERPAPI_MAX_REQUESTS_PER_SCAN",
    )
    seo_meta_max_pages_per_run: int = Field(
        default=50,
        ge=1,
        le=500,
        validation_alias="SEO_META_MAX_PAGES_PER_RUN",
    )
    seo_meta_http_timeout_seconds: float = Field(
        default=15.0,
        validation_alias="SEO_META_HTTP_TIMEOUT_SECONDS",
    )
    seo_meta_crawl_max_depth: int = Field(
        default=2,
        ge=0,
        le=5,
        validation_alias="SEO_META_CRAWL_MAX_DEPTH",
    )
    seo_meta_crawl_max_pages: int = Field(
        default=200,
        ge=1,
        le=1000,
        validation_alias="SEO_META_CRAWL_MAX_PAGES",
    )
    seo_meta_title_max_chars: int = Field(
        default=60,
        ge=20,
        le=120,
        validation_alias="SEO_META_TITLE_MAX_CHARS",
    )
    seo_meta_description_max_chars: int = Field(
        default=160,
        ge=50,
        le=320,
        validation_alias="SEO_META_DESCRIPTION_MAX_CHARS",
    )

    pagespeed_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("PAGESPEED_API_KEY", "GOOGLE_PAGESPEED_API_KEY"),
    )
    # Grens per AI-aanroep in de livegang-scans (agentstappen en paginatype-classificatie).
    # De SDK-standaard is 600 s per poging met 2 herhalingen: ~30 min zonder levensteken,
    # precies de grens waarop de herstelcheck een scan als vastgelopen afbreekt
    # (scan_recovery.STALE_SCAN_AFTER). Met deze waarden duurt één aanroep hooguit
    # ~(1 + retries) × timeout = 10 min, ruim daaronder.
    # Niet lager: de aanroepen streamen niet, dus de read-timeout is de hele generatietijd,
    # en de grootste rapportagent schrijft tot 9.000 tokens plus reasoning. Een rapport van
    # iets meer dan 3 min zou bij 180 s twee keer afbreken en dan helemaal ontbreken.
    # Blog- en landingspaginageneratie houden de SDK-standaard.
    # De oude env-namen (LAUNCH_SCAN_OPENAI_*) blijven werken als alias.
    launch_scan_ai_timeout_seconds: float = Field(
        default=300.0,
        ge=30,
        le=600,
        validation_alias=AliasChoices(
            "LAUNCH_SCAN_AI_TIMEOUT_SECONDS", "LAUNCH_SCAN_OPENAI_TIMEOUT_SECONDS"
        ),
    )
    launch_scan_ai_max_retries: int = Field(
        default=1,
        ge=0,
        le=3,
        validation_alias=AliasChoices(
            "LAUNCH_SCAN_AI_MAX_RETRIES", "LAUNCH_SCAN_OPENAI_MAX_RETRIES"
        ),
    )
    launch_scan_http_concurrency: int = Field(
        default=4,
        ge=1,
        le=50,
        validation_alias="LAUNCH_SCAN_HTTP_CONCURRENCY",
    )
    launch_scan_psi_concurrency: int = Field(
        default=4,
        ge=1,
        le=10,
        validation_alias="LAUNCH_SCAN_PSI_CONCURRENCY",
    )
    # Livegangscan: eigen testdomeinen van het bureau, komma-gescheiden (bijv.
    # "iexist-dev.nl,klanten.iexist.nl"). Een verwijzing naar zo'n domein of een
    # subdomein ervan geldt als restant van de testomgeving (gl_staging_refs).
    launch_golive_test_domains: str = Field(
        default="",
        validation_alias="LAUNCH_GOLIVE_TEST_DOMAINS",
    )

    # Livegang fase 3 (content & onpage): AI-analyse per geselecteerde pagina.
    launch_content_max_pages_per_analysis: int = Field(
        default=25,
        ge=1,
        le=200,
        validation_alias="LAUNCH_CONTENT_MAX_PAGES_PER_ANALYSIS",
    )
    launch_content_ai_concurrency: int = Field(
        default=3,
        ge=1,
        le=10,
        validation_alias="LAUNCH_CONTENT_AI_CONCURRENCY",
    )
    # Maximaal aantal afbeeldingen per pagina dat het model bekijkt (alt-teksten).
    launch_content_max_images_per_page: int = Field(
        default=6,
        ge=0,
        le=20,
        validation_alias="LAUNCH_CONTENT_MAX_IMAGES_PER_PAGE",
    )

    # SEO/GEO-scan: browsercontrole na de nulmeting (eigen taak op de wachtrij `browser`). Laadt
    # elke indexeerbare pagina in Chromium (mobiel) en kijkt wat er pas ná JavaScript staat.
    # Uit = de nulmeting zet de controle op 'skipped'.
    launch_scan_browser_check_enabled: bool = Field(
        default=True,
        validation_alias="LAUNCH_SCAN_BROWSER_CHECK_ENABLED",
    )
    # Pagina's per taak; daarna plant de taak zichzelf opnieuw in voor het volgende stuk. Met
    # hooguit ~20 s per pagina blijft een stuk van 40 ruim binnen de tijdslimiet (1500 s).
    launch_scan_browser_chunk: int = Field(
        default=40,
        ge=1,
        le=60,
        validation_alias="LAUNCH_SCAN_BROWSER_CHUNK",
    )
    launch_scan_browser_max_pages: int = Field(
        default=2000,
        ge=1,
        le=20000,
        validation_alias="LAUNCH_SCAN_BROWSER_MAX_PAGES",
    )

    # Livegang: dagelijkse sitemap-monitor (Celery beat). Vergelijkt per klant de sitemap
    # met de vorige stand en scant alleen nieuwe en gewijzigde pagina's.
    # Globale noodrem; per klant staat er daarnaast een eigen schakelaar.
    sitemap_monitor_enabled: bool = Field(
        default=True,
        validation_alias="SITEMAP_MONITOR_ENABLED",
    )
    # Uur (Europe/Amsterdam) waarop de dagelijkse run start; na de pg_dump van 03:00.
    sitemap_monitor_hour: int = Field(
        default=5,
        ge=0,
        le=23,
        validation_alias="SITEMAP_MONITOR_HOUR",
    )
    # Ruim eigen maximum voor het ophalen van de sitemap. Niet de max_pages van de
    # nulmeting: een afgekapte lijst geeft valse "nieuwe" pagina's als de volgorde verschuift.
    sitemap_monitor_max_urls: int = Field(
        default=20000,
        ge=1,
        le=200000,
        validation_alias="SITEMAP_MONITOR_MAX_URLS",
    )
    # Plafond op het aantal nieuwe/gewijzigde pagina's dat per run wordt gescand;
    # de rest komt de volgende dag aan de beurt.
    sitemap_monitor_max_pages_per_run: int = Field(
        default=40,
        ge=1,
        le=500,
        validation_alias="SITEMAP_MONITOR_MAX_PAGES_PER_RUN",
    )

    # Werkvoorraad: wekelijkse Search Console-ronde (Celery beat) die per klant de kaart
    # "Title & meta herschrijven" bijwerkt. Globale noodrem.
    work_queue_gsc_enabled: bool = Field(
        default=True,
        validation_alias="WORK_QUEUE_GSC_ENABLED",
    )
    # Dag van de week zoals celery `crontab(day_of_week=...)`: 0 = zondag, 1 = maandag.
    work_queue_gsc_weekday: int = Field(
        default=1,
        ge=0,
        le=6,
        validation_alias="WORK_QUEUE_GSC_WEEKDAY",
    )
    # Uur (Europe/Amsterdam) waarop de wekelijkse ronde start; na de sitemap-monitor.
    work_queue_gsc_hour: int = Field(
        default=6,
        ge=0,
        le=23,
        validation_alias="WORK_QUEUE_GSC_HOUR",
    )

    # AI-zichtbaarheid: wekelijkse meting (Celery beat) van alle klanten waarvan de site in de
    # AI-tracking van ProRankTracker staat. Globale noodrem; de knop Vernieuwen werkt ook als
    # deze uit staat.
    ai_visibility_weekly_enabled: bool = Field(
        default=True,
        validation_alias="AI_VISIBILITY_WEEKLY_ENABLED",
    )
    # Dag van de week zoals celery `crontab(day_of_week=...)`: 0 = zondag, 1 = maandag.
    ai_visibility_weekly_weekday: int = Field(
        default=1,
        ge=0,
        le=6,
        validation_alias="AI_VISIBILITY_WEEKLY_WEEKDAY",
    )
    # Uur (Europe/Amsterdam) waarop de wekelijkse meting start; vóór de werkvoorraad-ronde.
    ai_visibility_weekly_hour: int = Field(
        default=5,
        ge=0,
        le=23,
        validation_alias="AI_VISIBILITY_WEEKLY_HOUR",
    )

    # Bureau-overzicht: dagelijkse momentopname van de ProRankTracker-posities per klant
    # (Celery beat, 07:00 Europe/Amsterdam). Globale noodrem; de knop "Posities vernieuwen"
    # werkt ook als deze uit staat.
    agency_rankings_enabled: bool = Field(
        default=True,
        validation_alias="AGENCY_RANKINGS_ENABLED",
    )

    # Google-updates: dagelijks ophalen van de statusfeed van Google Search, samenvatten en klikken
    # meten (Celery beat, 06:30 Europe/Amsterdam). Globale noodrem; de knoppen "Nu ophalen" en
    # "Klikken meten" werken ook als deze uit staat.
    google_updates_enabled: bool = Field(
        default=True,
        validation_alias="GOOGLE_UPDATES_ENABLED",
    )
    # Timeout voor het ophalen van de feed (incidents.json).
    google_updates_timeout_seconds: float = Field(
        default=20.0,
        validation_alias="GOOGLE_UPDATES_TIMEOUT_SECONDS",
    )

    # Concurrentmonitoring: wekelijkse ronde (Celery beat) die de klanten met frequentie
    # "weekly" (elke maandag) of "monthly" (eerste maandag van de maand) controleert. Globale
    # noodrem; de knop "Nu controleren" werkt ook als deze uit staat.
    competitor_monitor_enabled: bool = Field(
        default=True,
        validation_alias="COMPETITOR_MONITOR_ENABLED",
    )
    # Dag van de week zoals celery `crontab(day_of_week=...)`: 0 = zondag, 1 = maandag.
    competitor_monitor_weekday: int = Field(
        default=1,
        ge=0,
        le=6,
        validation_alias="COMPETITOR_MONITOR_WEEKDAY",
    )
    # Uur (Europe/Amsterdam) waarop de ronde start.
    competitor_monitor_hour: int = Field(
        default=6,
        ge=0,
        le=23,
        validation_alias="COMPETITOR_MONITOR_HOUR",
    )
    # Hooguit zoveel gevolgde zoekwoorden per klant.
    competitor_monitor_max_keywords: int = Field(
        default=50,
        ge=1,
        le=100,
        validation_alias="COMPETITOR_MONITOR_MAX_KEYWORDS",
    )
    # Een pagina telt als inhoudelijk gewijzigd vanaf dit percentage tekstverschil.
    competitor_monitor_min_change_pct: float = Field(
        default=5.0,
        ge=0,
        le=100,
        validation_alias="COMPETITOR_MONITOR_MIN_CHANGE_PCT",
    )

    # Posities › zoekwoorden volgen via DataForSEO (features/rank_tracking): wekelijkse controle
    # (Celery beat, standaard maandag 06:00) van de zoekwoorden met tracker "dataforseo". Globale
    # noodrem; de eerste controle direct na toevoegen gebeurt ook als deze uit staat.
    rank_tracking_dataforseo_enabled: bool = Field(
        default=True, validation_alias="RANK_TRACKING_DATAFORSEO_ENABLED"
    )
    # Dag van de week zoals celery `crontab(day_of_week=...)`: 0 = zondag, 1 = maandag.
    rank_tracking_dataforseo_weekday: int = Field(
        default=1, ge=0, le=6, validation_alias="RANK_TRACKING_DATAFORSEO_WEEKDAY"
    )
    rank_tracking_dataforseo_hour: int = Field(
        default=6, ge=0, le=23, validation_alias="RANK_TRACKING_DATAFORSEO_HOUR"
    )
    # Plafond: hooguit zoveel zoekopdrachten per wekelijkse ronde (alle klanten samen) en per
    # losse controle na toevoegen.
    rank_tracking_dataforseo_max_keywords: int = Field(
        default=500, ge=1, le=10_000, validation_alias="RANK_TRACKING_DATAFORSEO_MAX_KEYWORDS"
    )
    # Hoe diep DataForSEO zoekt (10–100 resultaten). Elke 10 resultaten extra kost een extra
    # zoekopdracht. Sinds 2026-12-16 toont Google zonder inloggen nog maximaal 30 resultaten, dus
    # meer vragen levert niets op (en kost wel). Het plafond blijft 100, zodat het terug kan als
    # Google dat terugdraait.
    rank_tracking_dataforseo_depth: int = Field(
        default=30, ge=10, le=100, validation_alias="RANK_TRACKING_DATAFORSEO_DEPTH"
    )
    # Prijs per zoekopdracht van 10 resultaten in de standaardwachtrij, met resolve_poisoned_results
    # (zie services/dataforseo/client.py). Omgerekend met AHREFS_USD_EUR_RATE.
    rank_tracking_dataforseo_price_usd: float = Field(
        default=0.0012, ge=0, le=1, validation_alias="RANK_TRACKING_DATAFORSEO_PRICE_USD"
    )
    # Posities › zoekwoorden volgen via Ahrefs: maandelijkse controle (Celery beat, standaard de 1e
    # van de maand 06:30) met site-explorer/organic-keywords. Noodrem en unit-plafond per ronde.
    rank_tracking_ahrefs_enabled: bool = Field(
        default=True, validation_alias="RANK_TRACKING_AHREFS_ENABLED"
    )
    rank_tracking_ahrefs_day: int = Field(
        default=1, ge=1, le=28, validation_alias="RANK_TRACKING_AHREFS_DAY"
    )
    rank_tracking_ahrefs_hour: int = Field(
        default=6, ge=0, le=23, validation_alias="RANK_TRACKING_AHREFS_HOUR"
    )
    rank_tracking_ahrefs_max_units: int = Field(
        default=5000, ge=50, le=100_000, validation_alias="RANK_TRACKING_AHREFS_MAX_UNITS"
    )
    # Posities › Voorstellen: hooguit zoveel voorstellen gaan naar Claude (en worden bewaard).
    rank_tracking_suggestions_max: int = Field(
        default=60, ge=5, le=200, validation_alias="RANK_TRACKING_SUGGESTIONS_MAX"
    )

    # Automatische scans per klant (features/scan_schedules): de planner draait elk kwartier
    # (Celery beat) en start de scans die aan de beurt zijn. Globale noodrem; per klant en per
    # scan staan er daarnaast eigen schakelaars (standaard uit).
    scan_schedules_enabled: bool = Field(
        default=True,
        validation_alias="SCAN_SCHEDULES_ENABLED",
    )

    # Monday.com: actiepunten en checklistpunten uit de livegang doorzetten.
    monday_api_token: str = Field(default="", validation_alias="MONDAY_API_TOKEN")
    monday_api_version: str = Field(
        default="2026-10", validation_alias="MONDAY_API_VERSION"
    )
    monday_folder_name: str = Field(
        default="Website checklist scan", validation_alias="MONDAY_FOLDER_NAME"
    )
    # Optioneel: vaste map-id, dan wordt er niet op naam gezocht.
    monday_folder_id: str = Field(default="", validation_alias="MONDAY_FOLDER_ID")
    monday_request_timeout_seconds: float = Field(
        default=20.0, validation_alias="MONDAY_REQUEST_TIMEOUT_SECONDS"
    )
    # Optioneel: basis-URL van het dashboard, voor een link terug in Monday.
    dashboard_public_url: str = Field(
        default="", validation_alias="DASHBOARD_PUBLIC_URL"
    )

    # DataForSEO SERP API (Concurrentmonitoring: de top 10 per zoekwoord). Basic auth. Let op:
    # de login is de API-login van DataForSEO (een code uit het dashboard), niet het e-mailadres
    # van het account.
    dataforseo_login: str = Field(default="", validation_alias="DATAFORSEO_LOGIN")
    dataforseo_password: str = Field(default="", validation_alias="DATAFORSEO_PASSWORD")
    dataforseo_request_timeout_seconds: float = Field(
        default=30.0, validation_alias="DATAFORSEO_REQUEST_TIMEOUT_SECONDS"
    )

    # Ahrefs API v3 (livegang): verkeer, backlinks en zoekwoorden per URL.
    ahrefs_api_key: str = Field(default="", validation_alias="AHREFS_API_KEY")
    ahrefs_country: str = Field(default="nl", validation_alias="AHREFS_COUNTRY")
    # Rijen per request; het Standard-abonnement staat maximaal 250 toe.
    ahrefs_top_pages_limit: int = Field(
        default=200, ge=0, le=1000, validation_alias="AHREFS_TOP_PAGES_LIMIT"
    )
    ahrefs_backlink_pages_limit: int = Field(
        default=200, ge=0, le=1000, validation_alias="AHREFS_BACKLINK_PAGES_LIMIT"
    )
    ahrefs_broken_backlinks_limit: int = Field(
        default=100, ge=0, le=1000, validation_alias="AHREFS_BROKEN_BACKLINKS_LIMIT"
    )
    # Een herscan binnen deze termijn neemt de Ahrefs-data van de vorige scan over (0 units).
    ahrefs_snapshot_ttl_days: int = Field(
        default=7, ge=0, le=90, validation_alias="AHREFS_SNAPSHOT_TTL_DAYS"
    )
    # Vanaf deze waarden telt een pagina als "met waarde": actiepunten wegen dan zwaarder.
    ahrefs_value_min_traffic: int = Field(
        default=50, ge=1, validation_alias="AHREFS_VALUE_MIN_TRAFFIC"
    )
    ahrefs_value_min_refdomains: int = Field(
        default=5, ge=1, validation_alias="AHREFS_VALUE_MIN_REFDOMAINS"
    )
    # Tot en met deze positie wordt het Ahrefs-topzoekwoord het vaste focuszoekwoord (fase 3).
    ahrefs_keyword_max_position: int = Field(
        default=20, ge=1, le=100, validation_alias="AHREFS_KEYWORD_MAX_POSITION"
    )
    # Quick wins op het klantdashboard (positie 4–20): rijen per ophaalactie (24 units per rij)
    # en hoe lang de bewaarde stand geldig blijft. TTL 0 = alleen verversen via de knop.
    ahrefs_quick_wins_limit: int = Field(
        default=50, ge=1, le=200, validation_alias="AHREFS_QUICK_WINS_LIMIT"
    )
    ahrefs_quick_wins_ttl_days: int = Field(
        default=30, ge=0, le=365, validation_alias="AHREFS_QUICK_WINS_TTL_DAYS"
    )
    ahrefs_request_timeout_seconds: float = Field(
        default=30.0, validation_alias="AHREFS_REQUEST_TIMEOUT_SECONDS"
    )
    # Zoekwoorden › Concurrenten: hoe lang een momentopname geldig blijft (TTL 0 = alleen
    # verversen via de knop), het unit-plafond per verversing en het aantal top 10-zoekwoorden
    # dat per domein wordt opgehaald (2 units per rij).
    ahrefs_competitors_ttl_days: int = Field(
        default=30, ge=0, le=365, validation_alias="AHREFS_COMPETITORS_TTL_DAYS"
    )
    ahrefs_competitors_max_units: int = Field(
        default=5000, ge=500, le=100_000, validation_alias="AHREFS_COMPETITORS_MAX_UNITS"
    )
    ahrefs_competitors_keywords_per_domain: int = Field(
        default=150, ge=10, le=1000, validation_alias="AHREFS_COMPETITORS_KEYWORDS_PER_DOMAIN"
    )
    # Zoekwoorden › Content gap: unit-plafond per run (circa 39 units per uitgewerkt zoekwoord).
    ahrefs_content_gap_max_units: int = Field(
        default=5000, ge=500, le=100_000, validation_alias="AHREFS_CONTENT_GAP_MAX_UNITS"
    )
    # Zoekwoorden › Zoekwoordkansen: unit-plafond per run, het aantal rijen uit organic-keywords
    # (positie 1–50, 24 units per rij) en de koers voor de CPC (Ahrefs geeft dollarcent).
    ahrefs_opportunities_max_units: int = Field(
        default=5000, ge=500, le=100_000, validation_alias="AHREFS_OPPORTUNITIES_MAX_UNITS"
    )
    ahrefs_opportunities_keyword_limit: int = Field(
        default=100, ge=10, le=1000, validation_alias="AHREFS_OPPORTUNITIES_KEYWORD_LIMIT"
    )
    ahrefs_usd_eur_rate: float = Field(
        default=0.92, gt=0, le=10, validation_alias="AHREFS_USD_EUR_RATE"
    )
    # Zoekwoorden › Zoekwoorddetail: unit-plafond per opgehaald zoekwoord (overview met
    # maandhistorie ±92, SERP ±25 per rij, zo nodig de DR van de klant 50).
    ahrefs_keyword_detail_max_units: int = Field(
        default=1500, ge=200, le=20_000, validation_alias="AHREFS_KEYWORD_DETAIL_MAX_UNITS"
    )
    # Zoekwoorden › Zoekwoordonderzoek: unit-plafond per run (diensten-ideeën hoogstens de helft,
    # daarna DR, posities en volume/KD/intentie van zoekwoorden zonder cijfers).
    ahrefs_research_max_units: int = Field(
        default=6000, ge=500, le=100_000, validation_alias="AHREFS_RESEARCH_MAX_UNITS"
    )
    # Zoekwoorden › Themakaart: unit-plafond per run (klant + vijf concurrenten × 150 zoekwoorden
    # × 14 units = 12.600).
    ahrefs_theme_map_max_units: int = Field(
        default=13500, ge=500, le=100_000, validation_alias="AHREFS_THEME_MAP_MAX_UNITS"
    )
    # Clusters: unit-plafond per run (top 10-SERP per gevolgd zoekwoord, ±90 units per zoekwoord;
    # SERP's jonger dan 30 dagen uit de vorige run worden hergebruikt en kosten niets).
    ahrefs_clusters_max_units: int = Field(
        default=6000, ge=500, le=100_000, validation_alias="AHREFS_CLUSTERS_MAX_UNITS"
    )

    # Claude (Anthropic) voor alle tekst-AI: één bureausleutel. Het model per functie staat in
    # Instellingen › Bureau › AI-modellen (app/services/ai_models.py). Niet verplicht: zonder
    # sleutel melden de AI-functies "niet ingesteld".
    anthropic_api_key: str = Field(default="", validation_alias="ANTHROPIC_API_KEY")
    # Grens per aanroep (de aanroepen streamen niet: dit is de hele generatietijd).
    anthropic_timeout_seconds: float = Field(
        default=300.0, ge=30, le=600, validation_alias="ANTHROPIC_TIMEOUT_SECONDS"
    )

    # Concurrentieanalyse per klant: maximaal aantal zoekwoorden per analyse.
    competitor_analysis_max_keywords: int = Field(
        default=10, ge=1, le=50, validation_alias="COMPETITOR_ANALYSIS_MAX_KEYWORDS"
    )
    # Hard budget voor de PageSpeed-metingen; wat dan niet af is krijgt "niet op tijd gemeten".
    competitor_analysis_vitals_budget_seconds: int = Field(
        default=480,
        ge=30,
        le=1200,
        validation_alias="COMPETITOR_ANALYSIS_VITALS_BUDGET_SECONDS",
    )
    # Tijd per zoekwoord voor de eigen Google-poging ("Mensen vragen ook", AI Overview).
    competitor_analysis_google_timeout_seconds: float = Field(
        default=25.0,
        ge=5,
        le=120,
        validation_alias="COMPETITOR_ANALYSIS_GOOGLE_TIMEOUT_SECONDS",
    )

    # ProRankTracker AI Tracking (livegang fase 1, 2 en 4): AI-zichtbaarheid per site.
    # Alleen-lezen: URL's en prompts worden in ProRankTracker zelf beheerd.
    proranktracker_api_token: str = Field(
        default="", validation_alias="PRORANKTRACKER_API_X_TOKEN"
    )
    proranktracker_request_timeout_seconds: float = Field(
        default=30.0, validation_alias="PRORANKTRACKER_REQUEST_TIMEOUT_SECONDS"
    )
    # Posities › zoekwoorden toevoegen: met akkoord direct in ProRankTracker zetten (POST, kost
    # termen). Uit (false): het zoekwoord krijgt status "in afwachting" en de specialist zet het
    # zelf in PRT.
    proranktracker_add_terms_enabled: bool = Field(
        default=True, validation_alias="PRORANKTRACKER_ADD_TERMS_ENABLED"
    )

    # Google Search Console (livegang fase 4): één Google-account met alle klanten als
    # property. Het refresh token komt uit scripts/gsc_authorize.py.
    gsc_client_id: str = Field(default="", validation_alias="GSC_CLIENT_ID")
    gsc_client_secret: str = Field(default="", validation_alias="GSC_CLIENT_SECRET")
    gsc_refresh_token: str = Field(default="", validation_alias="GSC_REFRESH_TOKEN")
    gsc_request_timeout_seconds: float = Field(
        default=30.0, validation_alias="GSC_REQUEST_TIMEOUT_SECONDS"
    )
    # Lengte van de meetperiode; de vergelijking is de even lange periode ervoor.
    gsc_period_days: int = Field(
        default=90, ge=7, le=180, validation_alias="GSC_PERIOD_DAYS"
    )
    # Search Console loopt enkele dagen achter: de periode eindigt zoveel dagen terug.
    gsc_data_lag_days: int = Field(
        default=3, ge=0, le=14, validation_alias="GSC_DATA_LAG_DAYS"
    )
    # Rijen per rapport (zoekopdrachten en pagina's).
    gsc_row_limit: int = Field(
        default=250, ge=10, le=5000, validation_alias="GSC_ROW_LIMIT"
    )
    # URL-inspecties per scan (quotum: 2000 per dag en 600 per minuut per property).
    gsc_inspect_max_urls: int = Field(
        default=500, ge=0, le=2000, validation_alias="GSC_INSPECT_MAX_URLS"
    )
    # Gelijktijdige URL-inspecties; elke thread heeft een eigen verbinding. Eén inspectie
    # duurt ongeveer 7 seconden: 8 tegelijk is ruim 60 per minuut, 500 pagina's in ±7,5 minuut.
    gsc_inspect_workers: int = Field(
        default=8, ge=1, le=16, validation_alias="GSC_INSPECT_WORKERS"
    )
    # Na zoveel seconden stopt de URL-inspectie; de rest blijft ongecontroleerd.
    gsc_inspect_max_seconds: int = Field(
        default=600, ge=30, le=1800, validation_alias="GSC_INSPECT_MAX_SECONDS"
    )
    # Vanaf deze daling in klikken (%) geeft de checklist een waarschuwing.
    gsc_clicks_drop_warn_pct: int = Field(
        default=20, ge=1, le=100, validation_alias="GSC_CLICKS_DROP_WARN_PCT"
    )

    # Bing Webmaster Tools (livegang fase 4): één Bing-account met alle klantsites.
    # Koppelen gaat via OAuth (knop bij fase 4); het token staat versleuteld in de database.
    bing_client_id: str = Field(default="", validation_alias="BING_CLIENT_ID")
    bing_client_secret: str = Field(default="", validation_alias="BING_CLIENT_SECRET")
    # Moet exact gelijk zijn aan de redirect-URI van de OAuth-client bij Bing. Bing
    # accepteert geen localhost: ook lokaal staat hier de productie-URL.
    bing_webmaster_redirect_uri: str = Field(
        default="", validation_alias="BING_WEBMASTER_REDIRECT_URI"
    )
    # Alleen voor lokaal testen: met een API-key slaat de client OAuth over. De key
    # heeft lees- én schrijfrechten, dus niet zetten in productie.
    bing_webmaster_api_key: str = Field(
        default="", validation_alias="BING_WEBMASTER_API_KEY"
    )
    bing_webmaster_request_timeout_seconds: float = Field(
        default=30.0, validation_alias="BING_WEBMASTER_REQUEST_TIMEOUT_SECONDS"
    )

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    @property
    def launch_golive_test_domain_list(self) -> list[str]:
        return [
            item.strip().lower().lstrip(".")
            for item in self.launch_golive_test_domains.split(",")
            if item.strip()
        ]

    @property
    def cors_origin_list(self) -> list[str]:
        return [
            item.strip()
            for item in self.cors_allowed_origins.split(",")
            if item.strip()
        ] or ["http://localhost:3000"]


_INSECURE_SECRET_VALUES = {
    "",
    "change-me",
    "change-me-in-production",
    "change-me-storage-secret",
}


def validate_required_secrets(s: "Settings") -> None:
    problems: list[str] = []
    if s.jwt_secret_key.strip() in _INSECURE_SECRET_VALUES:
        problems.append("JWT_SECRET_KEY")
    if s.storage_signing_secret.strip() in _INSECURE_SECRET_VALUES:
        problems.append("STORAGE_SIGNING_SECRET")
    if problems:
        raise RuntimeError(
            "Onveilige of ontbrekende secrets: "
            + ", ".join(problems)
            + ". Zet deze env-vars in backend/.env (genereer met: openssl rand -hex 32)."
        )


settings = Settings()

__all__ = ["Settings", "settings", "validate_required_secrets"]
