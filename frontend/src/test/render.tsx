import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router-dom";
import { vi } from "vitest";

export function wrap(ui: ReactNode) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

export const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

type Handler = (url: string, init?: RequestInit) => Response | undefined | Promise<Response | undefined>;

/** Stub fetch; the first handler returning a Response wins, otherwise 404. */
export function stubFetch(...handlers: Handler[]) {
  const fn = vi.fn(async (url: string, init?: RequestInit) => {
    for (const h of handlers) {
      const r = await h(String(url), init);
      if (r) return r;
    }
    return json({ detail: "not found" }, 404);
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

export function calls(fn: ReturnType<typeof stubFetch>, method: string, suffix: string) {
  return fn.mock.calls.filter(([u, i]) => (i?.method ?? "GET") === method && String(u).endsWith(suffix));
}
