from fastapi import APIRouter

from app.features.agency_overview.router import router as agency_overview_router
from app.features.ai_visibility.router import router as ai_visibility_router
from app.features.auth.router import router as auth_router
from app.features.blogs.router import router as blogs_router
from app.features.competitor_analysis.brief_router import router as competitor_analysis_brief_router
from app.features.competitor_analysis.router import router as competitor_analysis_router
from app.features.competitor_monitor.router import router as competitor_monitor_router
from app.features.customers.positions_router import router as customer_positions_router
from app.features.customers.router import router as customers_router
from app.features.customers.sheet_router import router as customer_sheet_router
from app.features.google_updates.router import router as google_updates_router
from app.features.keywords.client_router import router as keywords_client_router
from app.features.keywords.cluster_router import router as keywords_cluster_router
from app.features.keywords.detail_router import router as keywords_detail_router
from app.features.keywords.gap_router import router as keywords_gap_router
from app.features.keywords.opportunity_router import router as keywords_opportunity_router
from app.features.keywords.potential_router import router as keywords_potential_router
from app.features.keywords.research_router import router as keywords_research_router
from app.features.keywords.router import router as keywords_router
from app.features.keywords.steps_router import router as keywords_steps_router
from app.features.keywords.theme_router import router as keywords_theme_router
from app.features.landing_pages.router import router as landing_pages_router
from app.features.launch_checklist.analytics_router import router as launch_checklist_analytics_router
from app.features.launch_checklist.content_page_router import router as launch_checklist_content_page_router
from app.features.launch_checklist.fix_prompt_router import router as launch_checklist_fix_prompt_router
from app.features.launch_checklist.router import router as launch_checklist_router
from app.features.launch_checklist.schema_markup_router import router as launch_checklist_schema_markup_router
from app.features.monthly_report.public_router import router as monthly_report_public_router
from app.features.monthly_report.router import router as monthly_report_router
from app.features.proposals.public_router import router as proposals_public_router
from app.features.proposals.router import router as proposals_router
from app.features.rank_tracking.router import router as rank_tracking_router
from app.features.scan_schedules.notifications_router import router as notifications_router
from app.features.scan_schedules.router import router as scan_schedules_router
from app.features.settings.router import router as settings_router
from app.features.site_changes.router import router as site_changes_router
from app.features.seo_tracker.router import router as seo_tracker_router
from app.features.seo_meta.router import router as seo_meta_router
from app.features.website_audit.router import router as website_audit_router
from app.features.werkwijze.router import router as werkwijze_router
from app.features.work_queue.router import router as work_queue_router

router = APIRouter()
router.include_router(auth_router)
router.include_router(blogs_router)
router.include_router(customers_router)
router.include_router(customer_positions_router)
router.include_router(rank_tracking_router)
router.include_router(customer_sheet_router)
router.include_router(landing_pages_router)
router.include_router(settings_router)
router.include_router(seo_tracker_router)
router.include_router(seo_meta_router)
router.include_router(website_audit_router)
router.include_router(launch_checklist_router)
router.include_router(launch_checklist_analytics_router)
router.include_router(launch_checklist_content_page_router)
router.include_router(launch_checklist_fix_prompt_router)
router.include_router(launch_checklist_schema_markup_router)
router.include_router(site_changes_router)
router.include_router(competitor_analysis_router)
router.include_router(competitor_analysis_brief_router)
router.include_router(competitor_monitor_router)
router.include_router(monthly_report_router)
router.include_router(monthly_report_public_router)
router.include_router(work_queue_router)
router.include_router(proposals_router)
router.include_router(proposals_public_router)
router.include_router(agency_overview_router)
router.include_router(google_updates_router)
router.include_router(keywords_router)
router.include_router(keywords_gap_router)
router.include_router(keywords_opportunity_router)
router.include_router(keywords_potential_router)
router.include_router(keywords_detail_router)
router.include_router(keywords_research_router)
router.include_router(keywords_client_router)
router.include_router(keywords_theme_router)
router.include_router(keywords_cluster_router)
router.include_router(keywords_steps_router)
router.include_router(werkwijze_router)
router.include_router(ai_visibility_router)
router.include_router(scan_schedules_router)
router.include_router(notifications_router)
