import type { View } from './views'
import { withSiteBrand } from './siteBrand'

// Each page's address, so a page can be reloaded, bookmarked or shared, and the browser's Back and Forward
// buttons move between pages. The server sends the site for any address (nginx try_files).
// The pages reached from an emailed link (reset a password, confirm an address, stop emails) carry a token, so
// they have no address of their own: a reload there goes to the welcome page.
const addresses: Record<View, string> = {
  welcome: '/',
  read: '/read',
  bible: '/search',
  commentary: '/search-commentaries',
  browse: '/browse-commentaries',
  devotionals: '/devotionals',
  books: '/books',
  searchBooks: '/search-books',
  searchDevotionals: '/search-devotionals',
  music: '/music',
  searchMusic: '/search-music',
  maps: '/maps',
  searchMaps: '/search-maps',
  searchAll: '/search-all',
  howAreYou: '/how-are-you',
  externalSites: '/external-sites',
  connect: '/connect',
  findChurch: '/find-a-church',
  verseOfTheDay: '/verse-of-the-day',
  devotionalOfTheDay: '/devotional-of-the-day',
  faq: '/faq',
  help: '/help',
  tutorial: '/tutorial',
  contact: '/contact',
  privacy: '/privacy',
  smsTerms: '/sms-terms',
  postingPolicy: '/posting-policy',
  account: '/account',
  copyright: '/copyright',
  notes: '/notes',
  lists: '/lists',
  cards: '/cards',
  forms: '/my-forms',
  teamSongs: '/team-songs',
  planSongs: '/plan-songs',
  tasks: '/my-tasks',
  myGroups: '/my-groups',
  appointments: '/appointments',
  messages: '/messages',
  publicLists: '/public-lists',
  conversations: '/conversations',
  prayerWall: '/prayer-wall',
  register: '/register',
  login: '/login',
  forgot: '/forgot-password',
  reset: '/',
  verify: '/',
  unsubscribe: '/',
  messageRequest: '/',
  twoStep: '/',
}

// With the site address marker kept (?site=, see siteBrand.ts) and any query given ("?gclid=...").
export function addressFor(view: View, query = ''): string {
  return withSiteBrand(addresses[view] + query)
}

// The page an address names; the welcome page for "/" or an address the site does not have.
export function viewForAddress(pathname: string): View {
  const path = pathname.replace(/\/+$/, '') || '/'
  // The first address of the Connect page (2026-12-04, before the church finder had a page of its own).
  if (path === '/connecting') {
    return 'connect'
  }
  // The Prayer Chain's requests had a page of their own for a few hours (2026-12-22); they are on the Prayer Wall.
  if (path === '/prayer-chain') {
    return 'prayerWall'
  }
  const found = (Object.keys(addresses) as View[]).find((view) => addresses[view] === path && path !== '/')
  return found ?? 'welcome'
}

// What the site keeps in each browser history entry: the page, and a number for the entry so its scroll place
// can be found again. Nothing is stored beyond the tab's own history.
export interface PageHistoryState {
  view: View
  entry: number
}

export function readPageHistoryState(state: unknown): PageHistoryState | null {
  if (state && typeof state === 'object' && 'view' in state && 'entry' in state) {
    const { view, entry } = state as PageHistoryState
    if (view in addresses && typeof entry === 'number') {
      return { view, entry }
    }
  }
  return null
}
