/**
 * The page reloads when the Kiro Space account it loaded under changes: a
 * status read that names another account (or a sign-out, or a sign-in), a
 * listing or detail answer read for another account, and its own Sign out.
 * The r7 probes F1, F2, F3 and F5 are here with their assertions flipped.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, waitFor, fireEvent, act } from '@testing-library/react'
import { QueryClientProvider, focusManager } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import '../i18n/all'

const api = vi.hoisted(() => ({
  getMarketRegistries: vi.fn(),
  setMarketRegistries: vi.fn(),
  marketSignIn: vi.fn(),
  marketSignOut: vi.fn(),
  listMarketListings: vi.fn(),
  getMarketListing: vi.fn(),
  prepareMarketInstall: vi.fn(),
  confirmMarketInstall: vi.fn(),
}))
vi.mock('../api/client', () => ({ api }))

import { newQueryClient } from '../api/queryClient'
import MarketRegistryManager from '../components/appstore/MarketRegistryManager'
import { MarketStoreSections } from '../components/appstore/MarketListingRows'
import {
  MARKET_RELOAD_AT_KEY, MARKET_STATUS_POLL_MS, marketPage, resetMarketAccountsForTests,
} from '../components/appstore/marketAccount'
import MarketListingPage from '../pages/apps/MarketListingPage'

const OFFER = { id: 'team-store', label: 'Team store', web: 'https://store.example' }
const ALICE = { state: 'signed_in', account: 'alice' }
const BOB = { state: 'signed_in', account: 'bob' }
const OUT = { state: 'needs_sign_in', account: '' }
const UNKNOWN = { state: 'unknown', account: '' }
const regs = (status: object) => ({ offers: [OFFER], added: ['team-store'], status: { 'team-store': status } })
const ROW = {
  registry: 'team-store', ref: 'alice/private-a', name: 'private-a', displayName: 'Private A',
  summary: 'only alice sees this', category: 'productivity', tags: [], publisher: 'alice',
  latestVersion: 2, latestSemver: '1.1.0', trust: 'COMMUNITY', official: false, canPublish: false,
  rating: { status: 'absent' }, ratingCount: { status: 'ok', value: 0 }, downloads: { status: 'absent' },
  installed: false, installedVersion: null, nameTaken: false,
}
const listA = { ok: true, registry: 'team-store', account: 'alice', rows: [ROW], truncated: false, status: ALICE }
const listB = { ok: true, registry: 'team-store', account: 'bob', rows: [{ ...ROW, displayName: 'Private B' }], truncated: false, status: BOB }
const listOut = { ok: true, registry: 'team-store', account: '', rows: [], truncated: false, status: OUT }

let reload: ReturnType<typeof vi.spyOn>

function mount(client = newQueryClient()) {
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/apps']}>
        <Routes>
          <Route path="/apps" element={<><MarketRegistryManager /><MarketStoreSections /></>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return client
}

async function rereadStatus(client: ReturnType<typeof newQueryClient>) {
  await act(async () => { await client.invalidateQueries({ queryKey: ['market-registries'] }) })
}

beforeEach(() => {
  for (const fn of Object.values(api)) fn.mockReset()
  resetMarketAccountsForTests()
  window.sessionStorage.removeItem(MARKET_RELOAD_AT_KEY)
  reload = vi.spyOn(marketPage, 'reload').mockImplementation(() => {})
})
afterEach(() => { reload.mockRestore() })

describe('the page reloads when the store account changes', () => {
  it('does not reload while the status keeps naming the same account, or is unknown', async () => {
    api.getMarketRegistries.mockResolvedValue(regs(ALICE))
    api.listMarketListings.mockResolvedValue(listA)
    const client = mount()
    expect(await screen.findByText('Private A')).toBeInTheDocument()
    await rereadStatus(client)
    api.getMarketRegistries.mockResolvedValue(regs(UNKNOWN))
    await rereadStatus(client)
    expect(reload).not.toHaveBeenCalled()
  })

  it.each([
    ['another account', BOB],
    ['a sign-out', OUT],
  ])('reloads when a status read shows %s', async (_name, status) => {
    api.getMarketRegistries.mockResolvedValue(regs(ALICE))
    api.listMarketListings.mockResolvedValue(listA)
    const client = mount()
    expect(await screen.findByText('Private A')).toBeInTheDocument()
    api.getMarketRegistries.mockResolvedValue(regs(status))
    await rereadStatus(client)
    await waitFor(() => expect(reload).toHaveBeenCalled())
  })

  it('reloads when a page loaded signed out sees a sign-in', async () => {
    api.getMarketRegistries.mockResolvedValue(regs(OUT))
    api.listMarketListings.mockResolvedValue(listOut)
    const client = mount()
    expect(await screen.findByRole('button', { name: 'Sign in' })).toBeInTheDocument()
    api.getMarketRegistries.mockResolvedValue(regs(ALICE))
    await rereadStatus(client)
    await waitFor(() => expect(reload).toHaveBeenCalled())
  })

  it('discards a listing answer read for another account and reloads', async () => {
    api.getMarketRegistries.mockResolvedValue(regs(ALICE))
    api.listMarketListings.mockResolvedValue(listB)
    mount()
    await waitFor(() => expect(reload).toHaveBeenCalled())
    expect(screen.queryByText('Private B')).toBeNull()
  })

  it('discards a detail answer read for another account and reloads (r7 F3)', async () => {
    api.getMarketRegistries.mockResolvedValue(regs(ALICE))
    api.getMarketListing.mockResolvedValue({ ok: true, registry: 'team-store', account: '', listing: null, status: OUT })
    render(
      <QueryClientProvider client={newQueryClient()}>
        <MemoryRouter initialEntries={['/apps/-/market/team-store/alice/private-a']}>
          <Routes>
            <Route path="/apps/-/market/:registry/:namespace/:name" element={<MarketListingPage />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    )
    await waitFor(() => expect(reload).toHaveBeenCalled())
    expect(screen.queryByText('Private A')).toBeNull()
  })

  it('reloads as soon as its own Sign out returns, before any late read can show (r7 F1)', async () => {
    api.getMarketRegistries.mockResolvedValue(regs(ALICE))
    api.listMarketListings.mockResolvedValue(listA)
    api.marketSignOut.mockResolvedValue({ ok: true, registry: 'team-store', state: 'signed_out' })
    mount()
    fireEvent.click(await screen.findByRole('button', { name: 'Sign out' }))
    await waitFor(() => expect(reload).toHaveBeenCalled())
    expect(api.marketSignOut).toHaveBeenCalledWith('team-store')
  })

  it('re-reads the status every 30 s while visible and on focus, and reloads on a CLI switch (r7 F2)', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      api.getMarketRegistries.mockResolvedValue(regs(ALICE))
      api.listMarketListings.mockResolvedValue(listA)
      mount()
      expect(await screen.findByText('Private A')).toBeInTheDocument()
      // Focus reads it again at once, stale or not.
      const reads = api.getMarketRegistries.mock.calls.length
      await act(async () => { focusManager.setFocused(false); focusManager.setFocused(true) })
      await waitFor(() => expect(api.getMarketRegistries.mock.calls.length).toBeGreaterThan(reads))
      const before = api.getMarketRegistries.mock.calls.length
      await act(async () => { vi.advanceTimersByTime(MARKET_STATUS_POLL_MS) })
      await waitFor(() => expect(api.getMarketRegistries.mock.calls.length).toBeGreaterThan(before))
      expect(reload).not.toHaveBeenCalled()
      // The CLI now names bob: the next poll reloads the page.
      api.getMarketRegistries.mockResolvedValue(regs(BOB))
      await act(async () => { vi.advanceTimersByTime(MARKET_STATUS_POLL_MS) })
      await waitFor(() => expect(reload).toHaveBeenCalled())
    } finally {
      focusManager.setFocused(undefined)
      vi.useRealTimers()
    }
  })

  it('reloads with an Install dialog open when the status shows another account (r7 F5)', async () => {
    api.getMarketRegistries.mockResolvedValue(regs(ALICE))
    api.listMarketListings.mockResolvedValue(listA)
    api.prepareMarketInstall.mockResolvedValue({
      ok: true, stagingId: 'S'.repeat(22),
      confirm: {
        app: { ref: 'alice/private-a', version: 2, appVersion: '1.1.0', publisher: 'alice', sha256Prefix: 'abcdef012345' },
        components: [], size: 2048, trustLabel: 'Community',
        permissions: { notice: 'n', commands: [], network: [], files: [], background: [], mcpServers: [], agents: [] },
      },
    })
    api.confirmMarketInstall.mockResolvedValue({ ok: true, discarded: true })
    const client = mount()
    fireEvent.click(await screen.findByRole('button', { name: 'Install' }))
    expect(await screen.findByTestId('market-install-confirm')).toBeInTheDocument()
    // Prepare names the account the page loaded under.
    expect(api.prepareMarketInstall).toHaveBeenCalledWith('alice/private-a', 'alice')
    api.getMarketRegistries.mockResolvedValue(regs(BOB))
    await rereadStatus(client)
    await waitFor(() => expect(reload).toHaveBeenCalled())
    expect(api.confirmMarketInstall).not.toHaveBeenCalledWith('S'.repeat(22), true)
  })

  it('reloads at most once when the status and the listing answers keep disagreeing (r8 G1)', async () => {
    api.getMarketRegistries.mockResolvedValue(regs(ALICE))
    api.listMarketListings.mockResolvedValue(listOut)
    for (let load = 1; load <= 3; load++) {
      const { unmount } = render(
        <QueryClientProvider client={newQueryClient()}>
          <MemoryRouter initialEntries={['/apps']}>
            <Routes><Route path="/apps" element={<><MarketRegistryManager /><MarketStoreSections /></>} /></Routes>
          </MemoryRouter>
        </QueryClientProvider>,
      )
      if (load === 1) {
        await waitFor(() => expect(reload).toHaveBeenCalledTimes(1))
      } else {
        // Held: no reload, no rows, the status line.
        expect(await screen.findByTestId('market-store-held')).toHaveTextContent('alice')
      }
      unmount()
      resetMarketAccountsForTests() // what the real reload does; sessionStorage stays
    }
    expect(reload).toHaveBeenCalledTimes(1)
  })

  it('hides the rows and Install while the shared status is unknown (r8 G3)', async () => {
    api.getMarketRegistries.mockResolvedValue(regs(ALICE))
    api.listMarketListings.mockResolvedValue(listA)
    const client = mount()
    expect(await screen.findByText('Private A')).toBeInTheDocument()
    api.getMarketRegistries.mockResolvedValue(regs(UNKNOWN))
    await rereadStatus(client)
    await waitFor(() => expect(screen.queryByText('Private A')).not.toBeInTheDocument())
    expect(screen.queryByRole('button', { name: 'Install' })).not.toBeInTheDocument()
    expect(screen.getByTestId('market-store-held')).toBeInTheDocument()
    expect(reload).not.toHaveBeenCalled()
    api.getMarketRegistries.mockResolvedValue(regs(ALICE))
    await rereadStatus(client)
    expect(await screen.findByText('Private A')).toBeInTheDocument()
  })
})
