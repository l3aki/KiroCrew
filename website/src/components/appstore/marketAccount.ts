/**
 * The Kiro Space account this page loaded under, and the full reload when it changes.
 *
 * The page keeps the account each store was signed in as when it first read
 * that store's status (`''` when signed out). When a later status read, or a
 * listing or detail answer, names another account, the page reloads, so
 * nothing read for one account outlives a switch to another: rows, counts,
 * the listing page and an open Install dialog all go with the old page. A
 * second change within 10 s of such a reload holds the store instead (no
 * rows, the status line). The
 * statuses are read again when the tab is shown, every 30 seconds while it is
 * visible, and after the page's own sign-in or sign-out.
 */
import { useMemo, useSyncExternalStore } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from '../../api/client'
import type {
  MarketListingResponse, MarketListingsResponse, MarketRegistriesResponse, MarketRegistryStatus,
} from './types'

export const MARKET_REGISTRIES_QUERY_KEY = ['market-registries'] as const
/** How often a visible page re-reads the store statuses. */
export const MARKET_STATUS_POLL_MS = 30_000

/** The reload this module runs; an object so tests can replace it. */
export const marketPage = { reload: () => window.location.reload() }

/** `sessionStorage` key of the time of this tab's last account-change reload. */
export const MARKET_RELOAD_AT_KEY = 'kirocrew.marketReloadAt'
/** A second account change this soon after a reload holds the store instead of reloading. */
export const MARKET_RELOAD_GAP_MS = 10_000

// One page load: a reload starts this module, and so these, again.
const loadedUnder = new Map<string, string>()
let held: ReadonlySet<string> = new Set()
const heldListeners = new Set<() => void>()

/** For tests: forget the accounts and the held stores, as a reload would. */
export function resetMarketAccountsForTests(): void {
  loadedUnder.clear()
  held = new Set()
}

/** The account the page recorded for *registry*: what the Install dialog sends with prepare. */
export function pageAccount(registry: string): string | undefined {
  return loadedUnder.get(registry)
}

/** The account a status names: the signed-in one, `''` when signed out, `null` when unknown. */
export function knownAccount(status: MarketRegistryStatus | undefined): string | null {
  if (status?.state === 'signed_in') return status.account
  return status?.state === 'needs_sign_in' || status?.state === 'no_access' ? '' : null
}

/** Thrown in place of an answer read for another account than the page's. */
export class MarketAccountChanged extends Error {
  constructor() {
    super('market_account_changed')
  }
}

/**
 * Reload for an account change, unless this tab already did within
 * `MARKET_RELOAD_GAP_MS`: then hold *registry* (no rows, the status line)
 * until the person reloads, so a status that keeps flapping cannot loop.
 */
function reloadOrHold(registry: string): void {
  const now = Date.now()
  let last = 0
  try {
    last = Number(window.sessionStorage.getItem(MARKET_RELOAD_AT_KEY)) || 0
  } catch {
    // shortcut: no sessionStorage means no backstop; every change reloads.
  }
  if (last && now - last >= 0 && now - last < MARKET_RELOAD_GAP_MS) {
    if (!held.has(registry)) {
      held = new Set([...held, registry])
      for (const listener of heldListeners) listener()
    }
    return
  }
  try {
    window.sessionStorage.setItem(MARKET_RELOAD_AT_KEY, String(now))
  } catch {
    // As above.
  }
  marketPage.reload()
}

/**
 * Record the first known account of *registry*; reload (or hold), and throw
 * so the answer is never stored, when a later one differs.
 */
function keepAccount(registry: string, status: MarketRegistryStatus | undefined): void {
  const account = knownAccount(status)
  if (account === null) return
  const loaded = loadedUnder.get(registry)
  if (loaded === undefined) {
    loadedUnder.set(registry, account)
  } else if (loaded !== account) {
    reloadOrHold(registry)
    throw new MarketAccountChanged()
  }
}

export async function readMarketRegistries(): Promise<MarketRegistriesResponse> {
  const data = await api.getMarketRegistries()
  for (const [id, status] of Object.entries(data.status ?? {})) keepAccount(id, status)
  return data
}

export async function readMarketListings(registry: string): Promise<MarketListingsResponse> {
  const data = await api.listMarketListings(registry)
  keepAccount(registry, data.status)
  return data
}

export async function readMarketListing(registry: string, ref: string): Promise<MarketListingResponse> {
  const data = await api.getMarketListing(registry, ref)
  keepAccount(registry, data.status)
  return data
}

/** The shared store-status read: on tab focus, every 30 s while visible, and on demand. */
export function useMarketRegistries(): MarketRegistriesResponse | undefined {
  const { data } = useQuery({
    queryKey: MARKET_REGISTRIES_QUERY_KEY,
    queryFn: readMarketRegistries,
    staleTime: MARKET_STATUS_POLL_MS,
    refetchInterval: MARKET_STATUS_POLL_MS,
    refetchOnWindowFocus: 'always',
  })
  return data
}

function subscribeHeld(listener: () => void): () => void {
  heldListeners.add(listener)
  return () => { heldListeners.delete(listener) }
}

/**
 * The stores whose rows and Install the page hides: held ones, and those the
 * shared status read finds `unknown` (it names no account, so a switch made
 * meanwhile could not be seen).
 */
export function useHiddenStores(): ReadonlySet<string> {
  const data = useMarketRegistries()
  const heldNow = useSyncExternalStore(subscribeHeld, () => held)
  return useMemo(() => {
    const out = new Set(heldNow)
    for (const [id, status] of Object.entries(data?.status ?? {})) {
      if (status.state === 'unknown') out.add(id)
    }
    return out
  }, [data, heldNow])
}
