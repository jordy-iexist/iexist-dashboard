from celery import Celery
from celery.schedules import crontab
from kombu import Queue

from app.core.config import settings, validate_required_secrets

validate_required_secrets(settings)

celery_app = Celery(
    "worker",
    broker=settings.redis_url,
    backend=settings.redis_url,
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="Europe/Amsterdam",
    enable_utc=True,
    task_track_started=True,
    task_acks_late=True,
    # Voorkom dat een vastgelopen taak (bv. hangende crawl of API-call) een
    # worker-slot oneindig bezet houdt; soft limit geeft de taak de kans om
    # de jobstatus nog op "failed" te zetten.
    task_soft_time_limit=1500,
    task_time_limit=1800,
    worker_prefetch_multiplier=1,
    worker_concurrency=settings.worker_concurrency,
    task_default_queue="default",
    task_queues=(
        Queue("default"),
        Queue("blog_generation"),
        Queue("image_generation"),
        Queue("audit"),
        # Browsercontrole na de nulmeting (Chromium): eigen rij, zodat hij scans in `audit` niet ophoudt.
        Queue("browser"),
    ),
    task_routes={
        "app.worker.tasks.generate_blog_task": {"queue": "blog_generation"},
        "app.worker.tasks.generate_blog_image_task": {"queue": "image_generation"},
        "app.worker.tasks.scan_website_keywords_task": {"queue": "blog_generation"},
        "app.worker.tasks.run_website_meta_optimization_task": {"queue": "blog_generation"},
        "app.worker.tasks.run_website_audit_task": {"queue": "audit"},
        "app.worker.tasks.run_launch_scan_task": {"queue": "audit"},
        "app.worker.tasks.run_geo_scan_task": {"queue": "audit"},
        "app.worker.tasks.run_content_scan_task": {"queue": "audit"},
        "app.worker.tasks.run_content_analysis_task": {"queue": "audit"},
        "app.worker.tasks.run_quarterly_scan_task": {"queue": "audit"},
        "app.worker.tasks.run_golive_scan_task": {"queue": "audit"},
        # Browsercontrole in stukken van ~40 pagina's; elk stuk plant het volgende in.
        "app.worker.tasks.run_browser_check_task": {"queue": "browser"},
        # AI-beoordeling van gekozen pagina's (nulmeting): korte Claude-aanroepen in stukken van drie
        # pagina's, niet achter lange scans in `audit`.
        "app.worker.tasks.run_ai_review_task": {"queue": "default"},
        "app.worker.tasks.run_sitemap_monitor_dispatch_task": {"queue": "audit"},
        "app.worker.tasks.run_sitemap_monitor_task": {"queue": "audit"},
        "app.worker.tasks.run_competitor_analysis_task": {"queue": "audit"},
        # Content brief: twee korte Claude-aanroepen, niet achter lange scans in `audit`.
        "app.worker.tasks.run_content_brief_task": {"queue": "default"},
        # Maandrapport: cijfers ophalen en één Claude-aanroep.
        "app.worker.tasks.run_monthly_report_task": {"queue": "default"},
        # Zoekwoorden › Concurrenten: een paar Ahrefs-aanroepen en drie Claude-aanroepen per klant.
        "app.worker.tasks.refresh_keyword_competitors_task": {"queue": "default"},
        # Zoekwoorden › Content gap: een handvol Ahrefs-aanroepen per klant, geen AI.
        "app.worker.tasks.run_content_gap_task": {"queue": "default"},
        # AI-zichtbaarheid: een GET per prompt naar ProRankTracker, geen AI.
        "app.worker.tasks.run_ai_visibility_task": {"queue": "default"},
        "app.worker.tasks.run_ai_visibility_weekly_task": {"queue": "default"},
        # Werkvoorraad Search Console: per klant een paar seconden Google, niet achter scans in `audit`.
        "app.worker.tasks.run_work_queue_gsc_dispatch_task": {"queue": "default"},
        "app.worker.tasks.run_work_queue_gsc_task": {"queue": "default"},
        # Bureau-overzicht: posities van alle klanten, een paar GET's per klant naar ProRankTracker.
        "agency_overview.refresh_rank_snapshots": {"queue": "default"},
        # Posities: één klant terugvullen uit de PRT-geschiedenis (een handvol GET's).
        "customers.backfill_positions": {"queue": "default"},
        # Google-updates: de feed, een paar Claude-aanroepen en Search Console per klant.
        "google_updates.refresh": {"queue": "default"},
        # Monitoring: per klant tot ±500 pagina's ophalen (lang, zoals de concurrentieanalyse);
        # de ronde zelf start alleen de runs.
        "app.worker.tasks.run_competitor_monitor_task": {"queue": "audit"},
        "app.worker.tasks.run_competitor_monitor_dispatch_task": {"queue": "default"},
        # Voorstel voor de klant: één Claude-aanroep, niet achter lange scans in `audit`.
        "app.worker.tasks.write_proposal_task": {"queue": "default"},
        # Fase 3 › pagina: top 10 vergelijken (DataForSEO pollt met retries, tien pagina's lezen en één
        # Claude-aanroep) en secties herschrijven (één Claude-aanroep per sectie).
        "app.worker.tasks.run_page_insights_task": {"queue": "default"},
        "app.worker.tasks.run_page_rewrite_task": {"queue": "default"},
        # Automatische scans: de planner start alleen de scans (die lopen in hun eigen rij).
        "app.worker.tasks.run_scan_schedules_dispatch_task": {"queue": "default"},
        # Posities: voorstellen (bewaarde data, Search Console en één Claude-aanroep) en de controles
        # via DataForSEO (posten + pollen met retries) en Ahrefs (een paar aanroepen per klant).
        "app.worker.tasks.run_keyword_suggestions_task": {"queue": "default"},
        "app.worker.tasks.run_rank_tracking_dataforseo_task": {"queue": "default"},
        "app.worker.tasks.run_rank_tracking_dataforseo_dispatch_task": {"queue": "default"},
        "app.worker.tasks.run_rank_tracking_ahrefs_task": {"queue": "default"},
        "app.worker.tasks.run_rank_tracking_ahrefs_dispatch_task": {"queue": "default"},
    },
    # Celery beat (service `beat`, precies één instantie). Tijden in `timezone` hierboven.
    beat_schedule={
        # Dagelijkse sitemap-monitor: na de pg_dump van 03:00. De dispatcher kijkt zelf
        # naar SITEMAP_MONITOR_ENABLED (noodrem) en de schakelaar per klant.
        "sitemap-monitor-dagelijks": {
            "task": "app.worker.tasks.run_sitemap_monitor_dispatch_task",
            "schedule": crontab(hour=settings.sitemap_monitor_hour, minute=0),
        },
        # Wekelijkse Search Console-ronde van de werkvoorraad (standaard maandag 06:00). De
        # dispatcher kijkt zelf naar WORK_QUEUE_GSC_ENABLED (noodrem).
        "werkvoorraad-search-console-wekelijks": {
            "task": "app.worker.tasks.run_work_queue_gsc_dispatch_task",
            "schedule": crontab(
                day_of_week=settings.work_queue_gsc_weekday,
                hour=settings.work_queue_gsc_hour,
                minute=0,
            ),
        },
        # Wekelijkse meting van de AI-zichtbaarheid (standaard maandag 05:00). De taak kijkt
        # zelf naar AI_VISIBILITY_WEEKLY_ENABLED (noodrem) en of ProRankTracker gekoppeld is.
        "ai-zichtbaarheid-wekelijks": {
            "task": "app.worker.tasks.run_ai_visibility_weekly_task",
            "schedule": crontab(
                day_of_week=settings.ai_visibility_weekly_weekday,
                hour=settings.ai_visibility_weekly_hour,
                minute=0,
            ),
        },
        # Dagelijkse momentopname van de posities voor het bureau-overzicht (07:00). De taak
        # kijkt zelf naar AGENCY_RANKINGS_ENABLED (noodrem).
        "bureau-overzicht-posities-dagelijks": {
            "task": "agency_overview.refresh_rank_snapshots",
            "schedule": crontab(hour=7, minute=0),
        },
        # Dagelijkse ronde van Google-updates (06:30): feed ophalen, samenvatten en klikken meten.
        # De taak kijkt zelf naar GOOGLE_UPDATES_ENABLED (noodrem).
        "google-updates-dagelijks": {
            "task": "google_updates.refresh",
            "schedule": crontab(hour=6, minute=30),
        },
        # Concurrentmonitoring (standaard maandag 06:00): start de runs van de klanten op
        # Wekelijks (elke maandag) of Maandelijks (eerste maandag). De taak kijkt zelf naar
        # COMPETITOR_MONITOR_ENABLED (noodrem) en of DataForSEO gekoppeld is.
        "concurrentmonitoring-wekelijks": {
            "task": "app.worker.tasks.run_competitor_monitor_dispatch_task",
            "schedule": crontab(
                day_of_week=settings.competitor_monitor_weekday,
                hour=settings.competitor_monitor_hour,
                minute=0,
            ),
        },
        # Automatische scans per klant: elk kwartier kijkt de planner welke geplande scans aan de
        # beurt zijn en of eerder gestarte runs klaar zijn. De taak kijkt zelf naar
        # SCAN_SCHEDULES_ENABLED (noodrem) en de schakelaars per klant en per scan.
        # Posities: wekelijkse controle van de zoekwoorden die via DataForSEO gevolgd worden
        # (standaard maandag 06:00). De taak kijkt zelf naar RANK_TRACKING_DATAFORSEO_ENABLED
        # (noodrem) en of DataForSEO gekoppeld is.
        "posities-dataforseo-wekelijks": {
            "task": "app.worker.tasks.run_rank_tracking_dataforseo_dispatch_task",
            "schedule": crontab(
                day_of_week=settings.rank_tracking_dataforseo_weekday,
                hour=settings.rank_tracking_dataforseo_hour,
                minute=0,
            ),
        },
        # Posities: maandelijkse controle van de zoekwoorden die via Ahrefs gevolgd worden
        # (standaard de 1e van de maand 06:00). Noodrem RANK_TRACKING_AHREFS_ENABLED.
        "posities-ahrefs-maandelijks": {
            "task": "app.worker.tasks.run_rank_tracking_ahrefs_dispatch_task",
            "schedule": crontab(
                day_of_month=settings.rank_tracking_ahrefs_day,
                hour=settings.rank_tracking_ahrefs_hour,
                minute=0,
            ),
        },
        "automatische-scans-elk-kwartier": {
            "task": "app.worker.tasks.run_scan_schedules_dispatch_task",
            "schedule": crontab(minute="*/15"),
        },
    },
)

celery_app.autodiscover_tasks([
    "app.worker",
    "app.features.blogs.worker",
    "app.features.seo_tracker.worker",
    "app.features.seo_meta.worker",
    "app.features.website_audit.worker",
    "app.features.launch_checklist.worker",
    "app.features.competitor_analysis.worker",
    "app.features.monthly_report.worker",
    "app.features.keywords.worker",
    "app.features.work_queue.worker",
    "app.features.agency_overview.worker",
    "app.features.customers.worker",
    "app.features.google_updates.worker",
    "app.features.competitor_monitor.worker",
    "app.features.proposals.worker",
    "app.features.scan_schedules.worker",
    "app.features.rank_tracking.worker",
])
