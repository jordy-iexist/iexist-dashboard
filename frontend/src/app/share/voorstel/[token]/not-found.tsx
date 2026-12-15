import { ProposalLinkInvalid } from "@/components/voorstellen/client/ProposalLinkInvalid"

/**
 * Vangt `notFound()` uit page.tsx op (onbekend of ingetrokken token). Next zet bij notFound()
 * zelf `<meta name="robots" content="noindex">`; een not-found.js in een segment kan geen eigen
 * `metadata` exporteren (dat kan alleen global-not-found).
 */
export default function ProposalNotFound() {
  return <ProposalLinkInvalid />
}
