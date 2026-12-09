import { ProposalDetailView } from "@/components/voorstellen/ProposalDetailView"

export const metadata = {
  title: "Voorstel",
}

export default async function VoorstelPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params
  return <ProposalDetailView key={id} id={id} />
}
