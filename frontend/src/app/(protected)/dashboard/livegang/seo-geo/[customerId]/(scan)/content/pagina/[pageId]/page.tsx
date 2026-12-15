import { ContentPageWorkspace } from "@/components/livegang/page/ContentPageWorkspace"

export const metadata = {
  title: "Pagina · Content · SEO/GEO-scan",
}

type ContentPageRouteProps = {
  params: Promise<{ customerId: string; pageId: string }>
}

/** Fase 3 › Pagina's › één URL: tabs Overzicht, Verbeterpunten, Concurrenten en Verbeteren. Kop en fasebalk komen uit de layout. */
export default async function ContentPageRoute({ params }: ContentPageRouteProps) {
  const { pageId } = await params
  return <ContentPageWorkspace key={pageId} pageId={pageId} />
}
