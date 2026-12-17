from app.features.agency_overview.worker.tasks import refresh_rank_snapshots_task
from app.features.ai_visibility.worker.refresh import run_ai_visibility_task
from app.features.ai_visibility.worker.weekly import run_ai_visibility_weekly_task
from app.features.blogs.worker.blog_generation import generate_blog_task
from app.features.blogs.worker.image_generation import (
    enqueue_blog_image_generation,
    generate_blog_image_task,
)
from app.features.blogs.worker.wordpress_publish import publish_blog_to_wordpress_task
from app.features.competitor_analysis.worker.analysis import run_competitor_analysis_task
from app.features.competitor_analysis.worker.brief import run_content_brief_task
from app.features.customers.worker.backfill import backfill_positions_task
from app.features.competitor_monitor.worker.run import (
    run_competitor_monitor_dispatch_task,
    run_competitor_monitor_task,
)
from app.features.google_updates.worker.tasks import refresh_google_updates_task
from app.features.launch_checklist.worker.ai_review import run_ai_review_task
from app.features.launch_checklist.worker.browser_check import run_browser_check_task
from app.features.launch_checklist.worker.content_scan import (
    run_content_analysis_task,
    run_content_scan_task,
)
from app.features.launch_checklist.worker.geo_scan import run_geo_scan_task
from app.features.launch_checklist.worker.golive_scan import run_golive_scan_task
from app.features.launch_checklist.worker.launch_scan import run_launch_scan_task
from app.features.launch_checklist.worker.page_insights import run_page_insights_task, run_page_rewrite_task
from app.features.launch_checklist.worker.quarterly_scan import run_quarterly_scan_task
from app.features.launch_checklist.worker.sitemap_monitor import (
    run_sitemap_monitor_dispatch_task,
    run_sitemap_monitor_task,
)
from app.features.keywords.worker.clusters import run_keyword_clusters_task
from app.features.keywords.worker.gap import run_content_gap_task
from app.features.keywords.worker.keyword_detail import run_keyword_detail_task
from app.features.keywords.worker.opportunities import run_keyword_opportunities_task
from app.features.keywords.worker.refresh import refresh_keyword_competitors_task
from app.features.keywords.worker.research import run_keyword_research_task
from app.features.keywords.worker.research_client import write_research_client_texts_task
from app.features.keywords.worker.theme_map import run_keyword_theme_map_task
from app.features.landing_pages.worker.landing_page_generation import generate_landing_page_task
from app.features.monthly_report.worker.report import run_monthly_report_task
from app.features.proposals.worker.write import write_proposal_task
from app.features.rank_tracking.worker.tasks import (
    run_keyword_suggestions_task,
    run_rank_tracking_ahrefs_dispatch_task,
    run_rank_tracking_ahrefs_task,
    run_rank_tracking_dataforseo_dispatch_task,
    run_rank_tracking_dataforseo_task,
)
from app.features.scan_schedules.worker.dispatch import run_scan_schedules_dispatch_task
from app.features.seo_meta.worker.seo_meta import run_website_meta_optimization_task
from app.features.seo_tracker.worker.seo_scans import scan_website_keywords_task
from app.features.website_audit.worker.website_audit import run_website_audit_task
from app.features.work_queue.worker.search_console import (
    run_work_queue_gsc_dispatch_task,
    run_work_queue_gsc_task,
)

__all__ = [
    "backfill_positions_task",
    "run_keyword_suggestions_task",
    "run_rank_tracking_ahrefs_dispatch_task",
    "run_rank_tracking_ahrefs_task",
    "run_rank_tracking_dataforseo_dispatch_task",
    "run_rank_tracking_dataforseo_task",
    "enqueue_blog_image_generation",
    "generate_blog_image_task",
    "generate_blog_task",
    "generate_landing_page_task",
    "publish_blog_to_wordpress_task",
    "refresh_google_updates_task",
    "refresh_keyword_competitors_task",
    "refresh_rank_snapshots_task",
    "run_ai_visibility_task",
    "run_ai_review_task",
    "run_ai_visibility_weekly_task",
    "run_browser_check_task",
    "run_competitor_analysis_task",
    "run_competitor_monitor_dispatch_task",
    "run_competitor_monitor_task",
    "run_content_analysis_task",
    "run_content_brief_task",
    "run_content_gap_task",
    "run_content_scan_task",
    "run_geo_scan_task",
    "run_golive_scan_task",
    "run_keyword_clusters_task",
    "run_keyword_detail_task",
    "run_keyword_opportunities_task",
    "run_keyword_research_task",
    "run_keyword_theme_map_task",
    "run_launch_scan_task",
    "run_monthly_report_task",
    "run_page_insights_task",
    "run_page_rewrite_task",
    "run_quarterly_scan_task",
    "run_scan_schedules_dispatch_task",
    "run_sitemap_monitor_dispatch_task",
    "run_sitemap_monitor_task",
    "run_website_meta_optimization_task",
    "run_website_audit_task",
    "run_work_queue_gsc_dispatch_task",
    "run_work_queue_gsc_task",
    "scan_website_keywords_task",
    "write_proposal_task",
    "write_research_client_texts_task",
]
