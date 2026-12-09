import { NextRequest } from "next/server"

import { forwardProposals } from "@/app/api/proposals/forward"

// Lijst (`GET ?customer_id=`) en aanmaken (`POST`); de rest loopt via `[...path]/route.ts`.

export async function GET(request: NextRequest) {
  return forwardProposals(request, [], "GET")
}

export async function POST(request: NextRequest) {
  return forwardProposals(request, [], "POST")
}
