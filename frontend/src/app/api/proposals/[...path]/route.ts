import { NextRequest } from "next/server"

import { forwardProposals } from "@/app/api/proposals/forward"

type RouteContext = {
  params: Promise<{ path: string[] }>
}

async function proxy(request: NextRequest, context: RouteContext, method: string) {
  const { path } = await context.params
  return forwardProposals(request, path ?? [], method)
}

export async function GET(request: NextRequest, context: RouteContext) {
  return proxy(request, context, "GET")
}

export async function POST(request: NextRequest, context: RouteContext) {
  return proxy(request, context, "POST")
}

export async function PATCH(request: NextRequest, context: RouteContext) {
  return proxy(request, context, "PATCH")
}

export async function DELETE(request: NextRequest, context: RouteContext) {
  return proxy(request, context, "DELETE")
}
