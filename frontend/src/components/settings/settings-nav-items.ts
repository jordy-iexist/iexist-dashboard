import {
  Bot,
  FileText,
  Globe,
  LayoutTemplate,
  type LucideIcon,
  User,
} from "lucide-react"

export type SettingsNavItem = {
  title: string
  description: string
  href: string
  icon: LucideIcon
}

export type SettingsNavGroup = {
  title: string
  items: SettingsNavItem[]
}

// Enige bron voor het paneel Instellingen in de sidebar én het overzicht op
// /dashboard/settings. Klantprofiel hoort bij de gekozen klant en wordt daar
// apart toegevoegd.
export const settingsNavGroups: SettingsNavGroup[] = [
  {
    title: "Mijn account",
    items: [
      {
        title: "Profiel",
        description: "E-mailadres en gebruikers id",
        href: "/dashboard/settings/account",
        icon: User,
      },
      {
        title: "WordPress sites",
        description: "Sites waar blogs naartoe gepubliceerd worden",
        href: "/dashboard/settings/wordpress",
        icon: Globe,
      },
      {
        title: "Blogs",
        description: "Prompt, denkdiepte en afbeeldingsgeneratie voor blogs",
        href: "/dashboard/settings/blogs",
        icon: FileText,
      },
      {
        title: "Landingspagina's",
        description: "Prompt en denkdiepte voor landingspagina's",
        href: "/dashboard/settings/landing-pages",
        icon: LayoutTemplate,
      },
    ],
  },
  {
    title: "Bureau",
    items: [
      {
        title: "AI-modellen",
        description: "Claude-model per AI-functie, voor het hele bureau",
        href: "/dashboard/settings/ai-models",
        icon: Bot,
      },
    ],
  },
]
