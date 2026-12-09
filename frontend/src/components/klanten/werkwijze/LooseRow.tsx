import { Fragment } from "react"
import Link from "next/link"

import { customerHref } from "@/lib/active-customer"
import { stepExtra, type WorkflowStep } from "@/lib/werkwijze"

/**
 * Regel "Los te gebruiken" onderaan Onderzoek: schermen die je op elk moment opent, los van de
 * volgorde. Alleen links; bij Zoekwoorddetail staat het aantal uitgewerkte zoekwoorden.
 */
export function LooseRow({ customerId, detail }: { customerId: string; detail: WorkflowStep | null }) {
  const detailExtra = detail ? stepExtra(detail) : ""
  const links = [
    { title: "Zoekwoorddetail", extra: detailExtra, href: customerHref("zoekwoordDetail", customerId) },
    { title: "Clusters & kannibalisatie", extra: "", href: customerHref("clusters", customerId) },
    { title: "Omzetpotentieel", extra: "", href: customerHref("potentieel", customerId) },
  ]

  return (
    <p className="text-[13px] text-muted-foreground">
      Los te gebruiken:{" "}
      {links.map((link, index) => (
        <Fragment key={link.title}>
          {index > 0 && <span aria-hidden="true"> · </span>}
          <Link href={link.href} className="font-medium text-foreground underline-offset-4 hover:underline">
            {link.title}
          </Link>
          {link.extra && ` (${link.extra})`}
        </Fragment>
      ))}
    </p>
  )
}
