"use client";

import * as React from "react";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import {
  LayoutDashboard,
  Settings,
  BarChart3,
  LogOut,
  FileText,
  Upload,
  ChevronDown,
  ClipboardList,
  Search,
  ListChecks,
  Swords,
  ChartLine,
  ChevronLeft,
  ChevronRight,
  List,
  Gauge,
  ListTodo,
  FilePen,
  CalendarRange,
  Activity,
  ClipboardCheck,
  MousePointerClick,
  Building2,
  FileChartColumn,
  Kanban,
  LayoutGrid,
  TextSearch,
  Users,
  Puzzle,
  Lightbulb,
  BadgeEuro,
  FileSearch,
  Telescope,
  Map as MapIcon,
  Network,
  Sparkles,
  Megaphone,
  Binoculars,
  History,
  Wrench,
  Plug,
  Hammer,
  Send,
  Route,
  type LucideIcon,
} from "lucide-react";

import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarHeader,
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarMenu,
  SidebarMenuAction,
  SidebarMenuBadge,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarMenuSub,
  SidebarMenuSubButton,
  SidebarMenuSubItem,
  SidebarRail,
  SidebarTrigger,
  useSidebar,
} from "@/components/ui/sidebar";
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible";
import { type AuthUser } from "@/lib/auth-types";
import { cn } from "@/lib/utils";
import {
  customerHref,
  customerIdFromLocation,
  persistActiveCustomer,
  readTabCustomerId,
  sectionFromPathname,
  subscribeTabCustomer,
  writeActiveCustomerCookie,
} from "@/lib/active-customer";
import {
  CustomerSwitcher,
  fetchCustomerOptions,
  type CustomerOption,
} from "@/components/klanten/CustomerSwitcher";
import {
  SEO_GEO_BASE_URL,
  SEO_GEO_SECTIONS,
  seoGeoSectionHref,
  type SeoGeoSlug,
} from "@/lib/seo-geo-sections";
import { settingsNavGroups } from "@/components/settings/settings-nav-items";
import { BOARD_PARAMS, WORK_BOARD_URL, workBoardHref } from "@/lib/work-queue";
import { PROPOSALS_URL, proposalsHref } from "@/lib/proposals";
import { AGENCY_OVERVIEW_URL } from "@/lib/agency-overview";
import { GOOGLE_UPDATES_URL } from "@/lib/google-updates";
import { Pill } from "@/components/livegang/shared";

const CUSTOMERS_URL = "/dashboard/klanten";
const SEO_GEO_URL = SEO_GEO_BASE_URL;
const GOLIVE_URL = "/dashboard/livegang/oplevering";
const ANALYTICS_URL = "/dashboard/livegang/analytics";

const BLOGS_URL = "/dashboard/blogs";
const BLOG_UPLOAD_URL = "/dashboard/blogs/upload";
// Past op geen enkel pad: het menu-item "Content briefs" is dan niet actief.
const CONTENT_BRIEFS_INACTIVE_URL = "#content-briefs";
// Past op geen enkel pad: het menu-item "Maandrapport" is dan niet actief.
const MONTHLY_REPORT_INACTIVE_URL = "#maandrapport";
// Past op geen enkel pad: het menu-item "Concurrenten" (Zoekwoorden) is dan niet actief.
const KEYWORD_COMPETITORS_INACTIVE_URL = "#zoekwoorden-concurrenten";
// Past op geen enkel pad: het menu-item "Themakaart" (Zoekwoorden) is dan niet actief.
const KEYWORD_THEME_MAP_INACTIVE_URL = "#zoekwoorden-themakaart";
// Past op geen enkel pad: het menu-item "Content gap" (Zoekwoorden) is dan niet actief.
const KEYWORD_CONTENT_GAP_INACTIVE_URL = "#zoekwoorden-content-gap";
// Past op geen enkel pad: het menu-item "Zoekwoordkansen" (Zoekwoorden) is dan niet actief.
const KEYWORD_OPPORTUNITIES_INACTIVE_URL = "#zoekwoorden-kansen";
// Past op geen enkel pad: het menu-item "Zoekwoorddetail" (Zoekwoorden) is dan niet actief.
const KEYWORD_DETAIL_INACTIVE_URL = "#zoekwoorden-detail";
// Past op geen enkel pad: het menu-item "Zoekwoordonderzoek" (Zoekwoorden) is dan niet actief.
const KEYWORD_RESEARCH_INACTIVE_URL = "#zoekwoorden-onderzoek";
// Past op geen enkel pad: het menu-item "AI-zichtbaarheid" (Vindbaarheid) is dan niet actief.
const AI_VISIBILITY_INACTIVE_URL = "#ai-zichtbaarheid";
const SETTINGS_URL = "/dashboard/settings";
// Past op geen enkel pad: "Klantprofiel" is alleen op het profiel zelf actief.
const CUSTOMER_PROFILE_INACTIVE_URL = "#klantprofiel";
// Past op geen enkel pad: "Koppelingen" is een anker op het profiel en licht nooit apart op.
const CONNECTIONS_INACTIVE_URL = "#koppelingen";
// Past op geen enkel pad: de items Search Console, Clusters, Omzetpotentieel, Top 10-analyse en
// Kansen kiezen zijn dan niet actief.
const SEARCH_CONSOLE_INACTIVE_URL = "#search-console";
const CLUSTERS_INACTIVE_URL = "#clusters";
const POTENTIAL_INACTIVE_URL = "#omzetpotentieel";
const ANALYSES_INACTIVE_URL = "#top10-analyse";
const CHOOSE_OPPORTUNITIES_INACTIVE_URL = "#kansen-kiezen";
// Past op geen enkel pad: zonder actieve klant is "Monitoring" nooit actief (geen paneel).
const MONITORING_INACTIVE_URL = "#monitoring";
// Past op geen enkel pad: zonder actieve klant is "Aanpassingen" nooit actief.
const CHANGES_INACTIVE_URL = "#aanpassingen";

// Iconen van de subpagina's van de SEO/GEO-scan (derde niveau in het menu).
const SEO_GEO_SECTION_ICONS: Record<SeoGeoSlug, LucideIcon> = {
  nulmeting: Gauge,
  "geo-checklist": ListTodo,
  content: FilePen,
  kwartaal: CalendarRange,
  monitor: Activity,
  aanpassingen: ClipboardCheck,
};

// Shopify-admin look: compact items, light pill for active, no sub-menu guide line
const itemClass =
  "h-8 rounded-lg text-[13px] font-medium text-white/85 hover:bg-white/10 hover:text-white data-[active=true]:bg-white/10 data-[active=true]:font-semibold data-[active=true]:text-white [&>svg]:text-white/70 data-[active=true]:[&>svg]:text-white";
const subClass =
  "h-7 rounded-lg text-[13px] text-white/70 hover:bg-white/10 hover:text-white data-[active=true]:bg-white/10 data-[active=true]:font-semibold data-[active=true]:text-white [&>svg]:text-white/60 data-[active=true]:[&>svg]:text-white";
const subMenuClass = "ml-3.5 border-l-0 pl-1.5";

type NavLeafItem = {
  title: string;
  /** Adres waarop het item actief is (prefix). */
  url: string;
  /** Adres waar de link heen gaat (kan de actieve klant bevatten). */
  href: string;
  icon: LucideIcon;
  /** Kopje in het paneel of de groep; verschijnt boven het eerste item van elk kopje. */
  heading?: string;
  /** Nog niet gebouwd: grijs, niet klikbaar, met het label "Binnenkort". */
  soon?: boolean;
};

type NavGroupItem = NavLeafItem & {
  /** Derde niveau: verschijnt in een eigen paneel rechts naast de sidebar. */
  children?: NavLeafItem[];
  /**
   * Op mobiel het item zelf tonen in plaats van het derde niveau (Monitoring: de link naar
   * Controles staat op het Overzicht zelf).
   */
  keepOnMobile?: boolean;
};

type NavGroupConfig = {
  title: string;
  icon: LucideIcon;
  items: NavGroupItem[];
  /**
   * Optioneel: de kop is zelf een pagina. Dan is de kop een link (die ook de groep openklapt)
   * en wordt het pijltje een eigen knop om in en uit te klappen zonder te navigeren.
   */
  href?: string;
  /** Adres waarop de kop actief is (prefix), naast de adressen van de items. */
  url?: string;
};

// Het item met het langste passende adres is actief, zodat een subpagina
// (bijv. /blogs/upload) niet ook het bovenliggende item (/blogs) oplicht.
function activeItemUrl(items: NavLeafItem[], pathname: string) {
  return (
    items
      .map((item) => item.url)
      .filter((url) => pathname.startsWith(url))
      .sort((a, b) => b.length - a.length)[0] ?? null
  );
}

// Uitklapbare kop in het menu. Staat open op de eigen pagina's, ook als je er
// vanaf een andere pagina naartoe navigeert (de sidebar blijft dan gemount).
function NavGroup({
  group,
  pathname,
  onOpenSubNav,
}: {
  group: NavGroupConfig;
  pathname: string;
  /** Klik op een item met een derde niveau: het paneel (weer) openen. */
  onOpenSubNav: (url: string) => void;
}) {
  const { state, isMobile, setOpen } = useSidebar();

  // Op mobiel is er geen ruimte voor het paneel rechts: daar staan de items
  // van het derde niveau gewoon in de groep zelf.
  const items: NavGroupItem[] = isMobile
    ? group.items.flatMap((item) =>
        item.keepOnMobile
          ? [{ ...item, children: undefined }]
          : (item.children ?? [item]),
      )
    : group.items;
  const activeUrl = activeItemUrl(items, pathname);
  const onGroup =
    activeUrl !== null ||
    (group.url !== undefined && pathname.startsWith(group.url));

  const [groupOpen, setGroupOpen] = React.useState(onGroup);
  const [wasOnGroup, setWasOnGroup] = React.useState(onGroup);
  if (onGroup !== wasOnGroup) {
    setWasOnGroup(onGroup);
    if (onGroup) setGroupOpen(true);
  }

  // Ingeklapt tot iconen is het submenu verborgen: klappen we dan alleen de groep
  // open, dan gebeurt er zichtbaar niets. Daarom eerst de sidebar uitklappen.
  const openFromIcon = (event: React.MouseEvent) => {
    if (state !== "collapsed" || isMobile) return;
    event.preventDefault();
    setOpen(true);
    setGroupOpen(true);
  };

  // Kop met een eigen pagina: de link navigeert altijd en klapt de groep open; ingeklapt tot
  // iconen gaat ook de sidebar open, zodat de items zichtbaar worden.
  const openFromLink = () => {
    if (state === "collapsed" && !isMobile) setOpen(true);
    setGroupOpen(true);
  };

  return (
    <Collapsible
      asChild
      open={groupOpen}
      onOpenChange={setGroupOpen}
      className="group/collapsible"
    >
      <SidebarMenuItem>
        {group.href ? (
          <>
            <SidebarMenuButton
              asChild
              isActive={onGroup}
              tooltip={group.title}
              className={cn(itemClass, "pr-8")}
            >
              <Link href={group.href} onClick={openFromLink}>
                <group.icon />
                <span>{group.title}</span>
              </Link>
            </SidebarMenuButton>
            {/* Ingeklapt tot iconen verbergt SidebarMenuAction zich; dan opent de link alles. */}
            <CollapsibleTrigger asChild>
              <SidebarMenuAction
                aria-label={
                  groupOpen
                    ? `${group.title} inklappen`
                    : `${group.title} uitklappen`
                }
                title={groupOpen ? "Inklappen" : "Uitklappen"}
                className="rounded-md text-white/70 hover:bg-white/10 hover:text-white peer-hover/menu-button:text-white"
              >
                <ChevronDown className="transition-transform duration-200 group-data-[state=open]/collapsible:rotate-180" />
              </SidebarMenuAction>
            </CollapsibleTrigger>
          </>
        ) : (
          <CollapsibleTrigger asChild onClick={openFromIcon}>
            <SidebarMenuButton
              isActive={onGroup}
              tooltip={group.title}
              className={itemClass}
            >
              <group.icon />
              <span>{group.title}</span>
              <ChevronDown className="ml-auto transition-transform duration-200 group-data-[state=open]/collapsible:rotate-180" />
            </SidebarMenuButton>
          </CollapsibleTrigger>
        )}
        <CollapsibleContent>
          <SidebarMenuSub className={subMenuClass}>
            {items.map((item, index) => {
              // Kopje (bijv. "Los te gebruiken") boven het eerste item van elk kopje.
              const heading =
                item.heading && item.heading !== items[index - 1]?.heading ? (
                  <span className="mt-2 mb-0.5 block px-2 text-[11px] text-white/45">
                    {item.heading}
                  </span>
                ) : null;
              return item.soon ? (
                <SidebarMenuSubItem key={item.url}>
                  {heading}
                  {/* Geen link en niet focusbaar. Past het label niet naast de titel,
                      dan schuift het eronder, zodat de titel leesbaar blijft. */}
                  <SidebarMenuSubButton
                    asChild
                    className={cn(
                      subClass,
                      "h-auto min-h-7 cursor-default py-1 text-white/45 hover:bg-transparent hover:text-white/45 aria-disabled:opacity-100 [&>svg]:text-white/35",
                    )}
                  >
                    <span aria-disabled="true">
                      <item.icon />
                      <span className="flex min-w-0 flex-1 flex-wrap items-center gap-x-1.5 gap-y-0.5">
                        <span>{item.title}</span>
                        <Pill className="bg-white/10 px-1.5 py-0 text-[10px] leading-4 text-white/60">
                          Binnenkort
                        </Pill>
                      </span>
                    </span>
                  </SidebarMenuSubButton>
                </SidebarMenuSubItem>
              ) : (
                <SidebarMenuSubItem key={item.url}>
                  {heading}
                  <SidebarMenuSubButton
                    asChild
                    isActive={item.url === activeUrl}
                    className={subClass}
                  >
                    <Link
                      href={item.href}
                      onClick={
                        item.children ? () => onOpenSubNav(item.url) : undefined
                      }
                    >
                      <item.icon />
                      <span>{item.title}</span>
                      {item.children && <ChevronRight className="ml-auto" />}
                    </Link>
                  </SidebarMenuSubButton>
                </SidebarMenuSubItem>
              );
            })}
          </SidebarMenuSub>
        </CollapsibleContent>
      </SidebarMenuItem>
    </Collapsible>
  );
}

// Paneel voor het derde niveau, vast tegen de rechterkant van de sidebar.
// Staat zichtbaar zolang je op een pagina van het bovenliggende item bent.
function SubNavPanel({
  item,
  pathname,
  onClose,
}: {
  item: NavGroupItem;
  pathname: string;
  onClose: () => void;
}) {
  const children = item.children ?? [];
  const activeUrl = activeItemUrl(children, pathname);
  return (
    <aside
      aria-label={item.title}
      className="sticky top-0 hidden h-svh w-52 shrink-0 flex-col border-l border-white/10 bg-sidebar p-2 text-sidebar-foreground md:flex"
    >
      <div className="flex h-10 items-center gap-2 px-2">
        <item.icon className="size-4 text-white/70" />
        <span className="truncate text-sm font-semibold text-white">
          {item.title}
        </span>
        <button
          type="button"
          onClick={onClose}
          aria-label={`${item.title}-menu sluiten`}
          title="Menu sluiten"
          className="ml-auto flex size-7 items-center justify-center rounded-lg text-white/70 hover:bg-white/10 hover:text-white"
        >
          <ChevronLeft className="size-4" />
        </button>
      </div>
      <SidebarMenu className="mt-2">
        {children.map((child, index) => (
          <SidebarMenuItem key={child.url}>
            {child.heading &&
              child.heading !== children[index - 1]?.heading && (
                <SidebarGroupLabel
                  className={cn(
                    "text-xs text-white/50",
                    index > 0 && "mt-3",
                  )}
                >
                  {child.heading}
                </SidebarGroupLabel>
              )}
            <SidebarMenuButton
              asChild
              isActive={child.url === activeUrl}
              className={itemClass}
            >
              <Link href={child.href}>
                <child.icon />
                <span>{child.title}</span>
              </Link>
            </SidebarMenuButton>
          </SidebarMenuItem>
        ))}
      </SidebarMenu>
    </aside>
  );
}

// Server-snapshot voor sessionStorage: op de server en bij hydratie is er geen
// tabblad-klant, zodat de eerste render overeenkomt met de server-HTML.
const getServerTabCustomerId = () => null;

export function AppSidebar({
  user,
  customers: initialCustomers,
  initialCustomerId,
  googleUpdateActive = false,
  ...props
}: {
  user: AuthUser;
  customers: CustomerOption[];
  initialCustomerId: string | null;
  /** Er loopt een uitrol van een Google-update: stip bij het menu-item. */
  googleUpdateActive?: boolean;
} & React.ComponentProps<typeof Sidebar>) {
  const pathname = usePathname();
  const searchParams = useSearchParams();
  // Klantenlijst: begint met de server-prop, de kiezer kan hem verversen.
  const [customers, setCustomers] = React.useState(initialCustomers);
  const [prevInitialCustomers, setPrevInitialCustomers] =
    React.useState(initialCustomers);
  if (initialCustomers !== prevInitialCustomers) {
    setPrevInitialCustomers(initialCustomers);
    setCustomers(initialCustomers);
  }

  // Actieve klant: adres, dan sessionStorage van dit tabblad, dan de cookie.
  const urlCustomerId = customerIdFromLocation(pathname, searchParams);
  const tabCustomerId = React.useSyncExternalStore(
    subscribeTabCustomer,
    readTabCustomerId,
    getServerTabCustomerId,
  );
  const storedCustomerId = tabCustomerId ?? initialCustomerId;
  // Een id uit het adres geldt altijd (de lijst kan nog niet ververst zijn);
  // een onthouden id alleen als de klant nog bestaat.
  const activeCustomerId =
    urlCustomerId ??
    (storedCustomerId &&
    customers.some((customer) => customer.id === storedCustomerId)
      ? storedCustomerId
      : null);

  // Klant uit het adres onthouden voor dit tabblad en als laatst gekozen.
  React.useEffect(() => {
    if (urlCustomerId) persistActiveCustomer(urlCustomerId);
  }, [urlCustomerId]);

  // Staat de klant uit het adres niet in de lijst (bijv. net aangemaakt),
  // haal de lijst dan opnieuw op.
  const urlCustomerKnown =
    !urlCustomerId || customers.some((c) => c.id === urlCustomerId);
  React.useEffect(() => {
    if (urlCustomerKnown) return;
    let cancelled = false;
    void fetchCustomerOptions().then((fresh) => {
      if (fresh && !cancelled) setCustomers(fresh);
    });
    return () => {
      cancelled = true;
    };
  }, [urlCustomerId, urlCustomerKnown]);

  // Bij terugkeer naar dit tabblad de cookie op de klant van dit tabblad
  // zetten, zodat een server-redirect in dit tabblad de juiste klant pakt.
  const tabActiveCustomerId = urlCustomerId ?? tabCustomerId;
  React.useEffect(() => {
    if (!tabActiveCustomerId) return;
    const syncCookie = () => {
      if (document.visibilityState === "visible") {
        writeActiveCustomerCookie(tabActiveCustomerId);
      }
    };
    window.addEventListener("focus", syncCookie);
    document.addEventListener("visibilitychange", syncCookie);
    return () => {
      window.removeEventListener("focus", syncCookie);
      document.removeEventListener("visibilitychange", syncCookie);
    };
  }, [tabActiveCustomerId]);

  // Menu-links volgen de actieve klant; zonder klant de gewone adressen.
  const hrefFor = (
    section: Parameters<typeof customerHref>[0],
    fallback: string,
  ) => (activeCustomerId ? customerHref(section, activeCustomerId) : fallback);
  const customerHomePath = activeCustomerId
    ? customerHref("home", activeCustomerId)
    : null;
  // Elk klantscherm staat onder de klantpagina, maar heeft een eigen menu-item in een fasegroep.
  const pathSection = sectionFromPathname(pathname);
  // Werkwijze (de fases en de volgende stap): eigen item onder "Klant".
  const onWerkwijze = pathSection === "werkwijze";
  // Top 10-analyse (lijst, wizard en resultaat).
  const onAnalyses = pathSection === "analyses";
  const onSearchConsole = pathSection === "searchConsole";
  const onClusters = pathSection === "clusters";
  // Omzetpotentieel (ook de offerteversie).
  const onPotential = pathSection === "potentieel";
  // Concurrentmonitoring (Overzicht en Controles).
  const onMonitoring =
    pathSection === "monitoring" || pathSection === "monitoringRuns";
  const onAiVisibility = pathSection === "aiZichtbaarheid";
  // Content briefs: het overzicht, en de brief zelf onder een analyse.
  const onContentBriefs = pathSection === "contentBriefs";
  const onMonthlyReport = pathSection === "maandrapport";
  const onKeywordCompetitors = pathSection === "zoekwoordConcurrenten";
  const onKeywordThemeMap = pathSection === "zoekwoordThemakaart";
  const onKeywordContentGap = pathSection === "zoekwoordContentGap";
  const onKeywordOpportunities = pathSection === "zoekwoordKansen";
  const onKeywordDetail = pathSection === "zoekwoordDetail";
  const onKeywordResearch = pathSection === "zoekwoordOnderzoek";
  const onProfile = pathSection === "profiel";
  // Kansen kiezen: het bord, gefilterd op een klant (zonder filter is het de Werkvoorraad van het bureau).
  const onChooseOpportunities =
    pathname === WORK_BOARD_URL && Boolean(searchParams.get(BOARD_PARAMS.customer));
  const onSettings = pathname.startsWith(SETTINGS_URL);
  const isPathActive = (url: string): boolean => {
    if (url === "/dashboard") {
      return (
        pathname === "/dashboard" ||
        (customerHomePath !== null &&
          !onWerkwijze &&
          !onAnalyses &&
          !onSearchConsole &&
          !onClusters &&
          !onPotential &&
          !onMonitoring &&
          !onAiVisibility &&
          !onContentBriefs &&
          !onMonthlyReport &&
          !onKeywordCompetitors &&
          !onKeywordThemeMap &&
          !onKeywordContentGap &&
          !onKeywordOpportunities &&
          !onKeywordDetail &&
          !onKeywordResearch &&
          !onProfile &&
          (pathname === customerHomePath ||
            pathname.startsWith(`${customerHomePath}/`)))
      );
    }
    return pathname.startsWith(url);
  };

  // Monitoring opent een eigen paneel met Overzicht en Controles. Zonder actieve
  // klant is er geen paneel: dan is het item de link naar de klantenlijst.
  // "Controles" heeft het langere adres, dus op een controle is alleen dat item actief.
  const monitoringItem: NavGroupItem | null = activeCustomerId
    ? {
        title: "Monitoring",
        url: customerHref("monitoring", activeCustomerId),
        href: customerHref("monitoring", activeCustomerId),
        icon: Binoculars,
        keepOnMobile: true,
        children: [
          {
            title: "Overzicht",
            url: customerHref("monitoring", activeCustomerId),
            href: customerHref("monitoring", activeCustomerId),
            icon: Binoculars,
          },
          {
            title: "Controles",
            url: customerHref("monitoringRuns", activeCustomerId),
            href: customerHref("monitoringRuns", activeCustomerId),
            icon: History,
          },
        ],
      }
    : null;

  // Groepen per fase van Werkwijze. Een item met een klant in het adres heeft geen vast
  // voorvoegsel: op dat scherm telt het huidige pad als het adres, anders een adres dat
  // op geen enkel pad past.
  const navGroups: NavGroupConfig[] = [
    {
      title: "1 · Inrichten",
      icon: Wrench,
      items: [
        {
          title: "Klantprofiel",
          url: onProfile ? pathname : CUSTOMER_PROFILE_INACTIVE_URL,
          href: hrefFor("profiel", CUSTOMERS_URL),
          icon: Building2,
        },
        {
          title: "Koppelingen",
          url: CONNECTIONS_INACTIVE_URL,
          href: activeCustomerId
            ? `${customerHref("profiel", activeCustomerId)}#koppelingen`
            : CUSTOMERS_URL,
          icon: Plug,
        },
        {
          title: "Livegang",
          url: GOLIVE_URL,
          href: hrefFor("oplevering", GOLIVE_URL),
          icon: ListChecks,
        },
      ],
    },
    {
      title: "2 · Nulmeting",
      icon: Gauge,
      items: [
        {
          title: "SEO/GEO-scan",
          url: SEO_GEO_URL,
          href: hrefFor("seoGeo", SEO_GEO_URL),
          icon: Search,
          // Zonder actieve klant geen subpagina's: dan is het item de link naar de klantenlijst.
          children: activeCustomerId
            ? SEO_GEO_SECTIONS.map((section) => {
                const href = seoGeoSectionHref(activeCustomerId, section.slug);
                return {
                  title: section.menuTitle,
                  url: href,
                  href,
                  icon: SEO_GEO_SECTION_ICONS[section.slug],
                };
              })
            : undefined,
        },
        {
          title: "Search Console",
          url: onSearchConsole ? pathname : SEARCH_CONSOLE_INACTIVE_URL,
          href: hrefFor("searchConsole", CUSTOMERS_URL),
          icon: MousePointerClick,
        },
        {
          title: "AI-zichtbaarheid",
          url: onAiVisibility ? pathname : AI_VISIBILITY_INACTIVE_URL,
          href: hrefFor("aiZichtbaarheid", CUSTOMERS_URL),
          icon: Sparkles,
        },
      ],
    },
    {
      title: "3 · Onderzoek",
      icon: TextSearch,
      // Zelfde volgorde als de stappen op Werkwijze; daarna de schermen die los te gebruiken zijn.
      items: [
        {
          title: "Zoekwoordonderzoek",
          url: onKeywordResearch ? pathname : KEYWORD_RESEARCH_INACTIVE_URL,
          href: hrefFor("zoekwoordOnderzoek", CUSTOMERS_URL),
          icon: Telescope,
        },
        monitoringItem ?? {
          title: "Monitoring",
          url: MONITORING_INACTIVE_URL,
          href: CUSTOMERS_URL,
          icon: Binoculars,
        },
        {
          title: "Concurrenten",
          url: onKeywordCompetitors ? pathname : KEYWORD_COMPETITORS_INACTIVE_URL,
          href: hrefFor("zoekwoordConcurrenten", CUSTOMERS_URL),
          icon: Users,
        },
        {
          title: "Content gap",
          url: onKeywordContentGap ? pathname : KEYWORD_CONTENT_GAP_INACTIVE_URL,
          href: hrefFor("zoekwoordContentGap", CUSTOMERS_URL),
          icon: Puzzle,
        },
        {
          title: "Themakaart",
          url: onKeywordThemeMap ? pathname : KEYWORD_THEME_MAP_INACTIVE_URL,
          href: hrefFor("zoekwoordThemakaart", CUSTOMERS_URL),
          icon: MapIcon,
        },
        {
          title: "Zoekwoordkansen",
          url: onKeywordOpportunities ? pathname : KEYWORD_OPPORTUNITIES_INACTIVE_URL,
          href: hrefFor("zoekwoordKansen", CUSTOMERS_URL),
          icon: Lightbulb,
        },
        {
          title: "Zoekwoorddetail",
          url: onKeywordDetail ? pathname : KEYWORD_DETAIL_INACTIVE_URL,
          href: hrefFor("zoekwoordDetail", CUSTOMERS_URL),
          icon: FileSearch,
          heading: "Los te gebruiken",
        },
        {
          title: "Clusters",
          url: onClusters ? pathname : CLUSTERS_INACTIVE_URL,
          href: hrefFor("clusters", CUSTOMERS_URL),
          icon: Network,
          heading: "Los te gebruiken",
        },
        {
          title: "Omzetpotentieel",
          url: onPotential ? pathname : POTENTIAL_INACTIVE_URL,
          href: hrefFor("potentieel", CUSTOMERS_URL),
          icon: BadgeEuro,
          heading: "Los te gebruiken",
        },
      ],
    },
    {
      title: "4 · Plannen & voorstel",
      icon: ClipboardList,
      items: [
        {
          title: "Kansen kiezen",
          url: onChooseOpportunities ? pathname : CHOOSE_OPPORTUNITIES_INACTIVE_URL,
          href: activeCustomerId
            ? workBoardHref({ customerId: activeCustomerId })
            : WORK_BOARD_URL,
          icon: Kanban,
        },
        {
          title: "Voorstellen",
          url: PROPOSALS_URL,
          href: proposalsHref(activeCustomerId),
          icon: Send,
        },
      ],
    },
    {
      title: "5 · Uitvoeren",
      icon: Hammer,
      items: [
        {
          title: "Top 10-analyse",
          url: onAnalyses ? pathname : ANALYSES_INACTIVE_URL,
          href: hrefFor("analyses", CUSTOMERS_URL),
          icon: Swords,
        },
        {
          title: "Content briefs",
          // De brief zelf hangt onder een analyse; op die pagina's telt het huidige pad.
          url: onContentBriefs ? pathname : CONTENT_BRIEFS_INACTIVE_URL,
          href: hrefFor("contentBriefs", CUSTOMERS_URL),
          icon: FilePen,
        },
        {
          title: "Blogs",
          url: BLOGS_URL,
          href: hrefFor("blogs", BLOGS_URL),
          icon: FileText,
          children: [
            {
              title: "Overzicht",
              url: BLOGS_URL,
              href: hrefFor("blogs", BLOGS_URL),
              icon: List,
            },
            {
              title: "Blog CSV-upload",
              url: BLOG_UPLOAD_URL,
              href: BLOG_UPLOAD_URL,
              icon: Upload,
            },
          ],
        },
        {
          title: "Aanpassingen",
          url: activeCustomerId
            ? seoGeoSectionHref(activeCustomerId, "aanpassingen")
            : CHANGES_INACTIVE_URL,
          href: activeCustomerId
            ? seoGeoSectionHref(activeCustomerId, "aanpassingen")
            : CUSTOMERS_URL,
          icon: ClipboardCheck,
        },
      ],
    },
    {
      title: "6 · Meten & rapporteren",
      icon: BarChart3,
      items: [
        {
          title: "Analytics",
          url: ANALYTICS_URL,
          href: hrefFor("analytics", ANALYTICS_URL),
          icon: ChartLine,
        },
        {
          title: "Maandrapport",
          url: onMonthlyReport ? pathname : MONTHLY_REPORT_INACTIVE_URL,
          href: hrefFor("maandrapport", CUSTOMERS_URL),
          icon: FileChartColumn,
        },
      ],
    },
  ];

  // Instellingen (onderin de sidebar) opent een paneel met de pagina's van de medewerker.
  // Het klantprofiel staat sinds Werkwijze in groep 1 · Inrichten.
  const settingsItem: NavGroupItem = {
    title: "Instellingen",
    url: SETTINGS_URL,
    href: SETTINGS_URL,
    icon: Settings,
    children: settingsNavGroups.flatMap((group) =>
      group.items.map((item) => ({
        title: item.title,
        url: item.href,
        href: item.href,
        icon: item.icon,
        heading: group.title,
      })),
    ),
  };

  // Staat je op een pagina van een item met een derde niveau, dan komt dat
  // niveau in een eigen paneel rechts naast de sidebar.
  const subNavItem = onSettings
    ? settingsItem
    : onMonitoring && monitoringItem
      ? monitoringItem
      : navGroups
          .flatMap((group) => group.items)
          .find((item) => item.children && pathname.startsWith(item.url));
  const subNavUrl = subNavItem?.url ?? null;

  // Het paneel kan dicht met het pijltje. Het gaat weer open als je in het
  // menu op het item klikt, of als je de sectie verlaat en later terugkomt.
  const [closedSubNavUrl, setClosedSubNavUrl] = React.useState<string | null>(
    null,
  );
  const [prevSubNavUrl, setPrevSubNavUrl] = React.useState(subNavUrl);
  if (subNavUrl !== prevSubNavUrl) {
    setPrevSubNavUrl(subNavUrl);
    setClosedSubNavUrl(null);
  }
  const showSubNav = subNavItem && closedSubNavUrl !== subNavItem.url;

  return (
    <>
      <Sidebar collapsible="icon" {...props}>
        <SidebarHeader>
          <div className="flex h-10 items-center gap-2 px-1 group-data-[collapsible=icon]:justify-center group-data-[collapsible=icon]:px-0">
            <Link
              href="/dashboard"
              className="flex min-w-0 items-center gap-2 group-data-[collapsible=icon]:hidden"
            >
              <span className="flex size-7 shrink-0 items-center justify-center rounded-lg bg-white">
                <img
                  src="/iExist-favicon-X-blauwgeel.svg"
                  alt="Logo"
                  className="size-4"
                />
              </span>
              <span className="truncate text-sm font-semibold text-white">
                iExist
              </span>
            </Link>
            <SidebarTrigger className="ml-auto text-white/70 hover:bg-white/10 hover:text-white group-data-[collapsible=icon]:ml-0" />
          </div>
          <CustomerSwitcher
            customers={customers}
            activeCustomerId={activeCustomerId}
            onCustomersChange={setCustomers}
          />
        </SidebarHeader>

        <SidebarContent>
          <SidebarGroup>
            <SidebarGroupLabel className="text-xs text-white/50">
              Bureau
            </SidebarGroupLabel>
            <SidebarGroupContent>
              <SidebarMenu>
                <SidebarMenuItem>
                  <SidebarMenuButton
                    asChild
                    isActive={pathname.startsWith(AGENCY_OVERVIEW_URL)}
                    tooltip="Bureau-overzicht"
                    className={itemClass}
                  >
                    <Link href={AGENCY_OVERVIEW_URL}>
                      <LayoutGrid />
                      <span>Bureau-overzicht</span>
                    </Link>
                  </SidebarMenuButton>
                </SidebarMenuItem>
                <SidebarMenuItem>
                  <SidebarMenuButton
                    asChild
                    isActive={pathname.startsWith(WORK_BOARD_URL)}
                    tooltip="Werkvoorraad"
                    className={itemClass}
                  >
                    {/* Vanaf een klantpagina gefilterd op die klant; op het bord zelf alle klanten. */}
                    <Link
                      href={
                        urlCustomerId
                          ? workBoardHref({ customerId: urlCustomerId })
                          : WORK_BOARD_URL
                      }
                    >
                      <Kanban />
                      <span>Werkvoorraad</span>
                    </Link>
                  </SidebarMenuButton>
                </SidebarMenuItem>
                <SidebarMenuItem>
                  <SidebarMenuButton
                    asChild
                    isActive={pathname.startsWith(GOOGLE_UPDATES_URL)}
                    tooltip={
                      googleUpdateActive
                        ? "Google-updates · er loopt een uitrol"
                        : "Google-updates"
                    }
                    className={itemClass}
                  >
                    <Link href={GOOGLE_UPDATES_URL}>
                      <Megaphone />
                      <span>
                        Google-updates
                        {googleUpdateActive && (
                          <span className="sr-only"> (er loopt een uitrol)</span>
                        )}
                      </span>
                    </Link>
                  </SidebarMenuButton>
                  {/* Ingeklapt verbergt SidebarMenuBadge zich; dan staat het in de tooltip. */}
                  {googleUpdateActive && (
                    <SidebarMenuBadge
                      aria-hidden="true"
                      title="Er loopt een uitrol"
                      className="right-2 min-w-0 px-0"
                    >
                      <span className="size-2 rounded-full bg-amber-400" />
                    </SidebarMenuBadge>
                  )}
                </SidebarMenuItem>
              </SidebarMenu>
            </SidebarGroupContent>
          </SidebarGroup>

          <SidebarGroup>
            <SidebarGroupLabel className="text-xs text-white/50">
              Klant
            </SidebarGroupLabel>
            <SidebarGroupContent>
              <SidebarMenu>
                <SidebarMenuItem>
                  <SidebarMenuButton
                    asChild
                    isActive={isPathActive("/dashboard")}
                    tooltip="Dashboard"
                    className={itemClass}
                  >
                    <Link href={hrefFor("home", "/dashboard")}>
                      <LayoutDashboard />
                      <span>Dashboard</span>
                    </Link>
                  </SidebarMenuButton>
                </SidebarMenuItem>
                <SidebarMenuItem>
                  <SidebarMenuButton
                    asChild
                    isActive={onWerkwijze}
                    tooltip="Werkwijze"
                    className={itemClass}
                  >
                    <Link href={hrefFor("werkwijze", CUSTOMERS_URL)}>
                      <Route />
                      <span>Werkwijze</span>
                    </Link>
                  </SidebarMenuButton>
                </SidebarMenuItem>
              </SidebarMenu>
            </SidebarGroupContent>
          </SidebarGroup>

          {/* Eén groep per fase van Werkwijze; een groep klapt open op zijn eigen schermen. */}
          <SidebarGroup className="pt-0">
            <SidebarGroupContent>
              <SidebarMenu>
                {navGroups.map((group) => (
                  <NavGroup
                    key={group.title}
                    group={group}
                    pathname={pathname}
                    onOpenSubNav={() => setClosedSubNavUrl(null)}
                  />
                ))}
              </SidebarMenu>
            </SidebarGroupContent>
          </SidebarGroup>
        </SidebarContent>

        <SidebarFooter>
          <SidebarMenu>
            <SidebarMenuItem>
              <SidebarMenuButton
                asChild
                isActive={onSettings}
                tooltip="Instellingen"
                className={itemClass}
              >
                {/* Opent het paneel (weer); op mobiel is het overzicht het menu. */}
                <Link
                  href={SETTINGS_URL}
                  onClick={() => setClosedSubNavUrl(null)}
                >
                  <Settings />
                  <span>Instellingen</span>
                  <ChevronRight className="ml-auto group-data-[collapsible=icon]:hidden" />
                </Link>
              </SidebarMenuButton>
            </SidebarMenuItem>
            <SidebarMenuItem>
              <SidebarMenuButton
                size="lg"
                tooltip={user.email}
                className="cursor-default rounded-lg hover:bg-white/10 hover:text-white"
              >
                <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-white text-xs font-semibold text-black">
                  {user.email.charAt(0).toUpperCase()}
                </span>
                <span className="flex min-w-0 flex-col gap-0.5 leading-none">
                  <span className="truncate text-[13px] font-medium text-white">
                    {user.email}
                  </span>
                  <span className="text-xs text-white/50">Account</span>
                </span>
              </SidebarMenuButton>
            </SidebarMenuItem>
            <SidebarMenuItem>
              <SidebarMenuButton
                asChild
                tooltip="Uitloggen"
                className={itemClass}
              >
                <form action="/api/auth/signout" method="POST">
                  <button
                    type="submit"
                    className="flex w-full items-center gap-2"
                  >
                    <LogOut />
                    <span>Uitloggen</span>
                  </button>
                </form>
              </SidebarMenuButton>
            </SidebarMenuItem>
          </SidebarMenu>
        </SidebarFooter>

        <SidebarRail />
      </Sidebar>
      {showSubNav && (
        <SubNavPanel
          item={subNavItem}
          pathname={pathname}
          onClose={() => setClosedSubNavUrl(subNavItem.url)}
        />
      )}
    </>
  );
}
