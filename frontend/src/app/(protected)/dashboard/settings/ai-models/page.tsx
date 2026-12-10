import { AIModelSettings } from "@/components/settings/AIModelSettings"
import { SettingsPageHeader } from "@/components/settings/SettingsSection"

export const metadata = {
  title: "AI-modellen · Instellingen",
}

export default function AIModelSettingsPage() {
  return (
    <div className="space-y-8">
      <SettingsPageHeader
        title="AI-modellen"
        description="Welk Claude-model elke AI-functie van het dashboard gebruikt."
      />
      <AIModelSettings />
    </div>
  )
}
