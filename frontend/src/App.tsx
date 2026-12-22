import { useFullScreenGuard } from './fullScreen'
import { readPlanningCenterResult } from './planningCenterLogin'
import { useCallback, useEffect, useRef, useState } from 'react'
import { flushSync } from 'react-dom'
import {
  fetchBooks,
  fetchCommentarySources,
  fetchCurrentUser,
  fetchDevotionals,
  fetchExternalSites,
  fetchKindleBooks,
  fetchMaps,
  fetchMusic,
  fetchOtherBooks,
  fetchSiteSettings,
  siteIconAddress,
  fetchTranslations,
  logOut,
  resendVerification,
  fetchMaySeePrayerChain,
  fetchMyForms,
} from './api'
import type { ExternalSite, KindleBook, MapInfo, MusicSong } from './api'
import KindleShelf from './KindleShelf'
import BibleTab from './BibleTab'
import BrowseTab from './BrowseTab'
import { AccountContext } from './AccountContext'
import { chooseContextTranslation } from './contextTranslation'
import NotesPage from './NotesPage'
import MyListsPage from './MyListsPage'
import MyCardsPage from './MyCardsPage'
import MyTasksPage from './MyTasksPage'
import MyFormsPage from './MyFormsPage'
import PrayerChainPage from './PrayerChainPage'
import TeamSongsPage from './TeamSongsPage'
import SiteHelpChat from './SiteHelpChat'
import AppointmentsPage, { INVITATION_FOCUS_KEY } from './AppointmentsPage'
import PublicListsPage from './PublicListsPage'
import type { SavedListEntry } from './api'
import ConversationsPage from './ConversationsPage'
import AccountPage from './AccountPage'
import UnsubscribePage from './UnsubscribePage'
import TwoStepConfirmPage from './TwoStepConfirmPage'
import MessageRequestPage from './MessageRequestPage'
import VerifyEmailPage from './VerifyEmailPage'
import ContactPage from './ContactPage'
import CopyrightPage from './CopyrightPage'
import BookSearchPage from './BookSearchPage'
import MusicPage from './MusicPage'
import MusicSearchPage from './MusicSearchPage'
import MapsPage from './MapsPage'
import MapSearchPage from './MapSearchPage'
import FaqPage from './FaqPage'
import HelpPage from './HelpPage'
import TutorialPage from './TutorialPage'
import ExternalSitesPage from './ExternalSitesPage'
import ConnectingPage from './ConnectingPage'
import ChurchFinderPage from './ChurchFinderPage'
import DayCardPage from './DayCardPage'
import PrivacyPage from './PrivacyPage'
import SmsTermsPage from './SmsTermsPage'
import PostingPolicyPage from './PostingPolicyPage'
import MyAccountPage from './MyAccountPage'
import ConfirmPhoneBox from './ConfirmPhoneBox'
import MessagesBanner from './MessagesBanner'
import MyMessagesPage from './MyMessagesPage'
import DevotionalsTab from './DevotionalsTab'
import SearchTab from './SearchTab'
import SideNav from './SideNav'
import type { NavGroup } from './SideNav'
import SiteFooter from './SiteFooter'
import SiteTooltip from './SiteTooltip'
import SiteHeader from './SiteHeader'
import WelcomePage from './WelcomePage'
import WelcomeSearch from './WelcomeSearch'
import ConversationsWelcomeCard from './ConversationsWelcomeCard'
import { readVerseAddress } from './verseAddress'
import type { VerseInBible } from './verseAddress'
import { campaignQuery, trackPageView } from './analytics'
import { addressFor, readPageHistoryState, viewForAddress } from './pageAddress'
import { settingsForThisDomain } from './domainTitle'
import { siteBrand } from './siteBrand'
import { pageTitleFor } from './pageTitle'
import type { PageHistoryState } from './pageAddress'
import type { Book, CommentarySource, DevotionalInfo, SiteSettings, Translation } from './types'
import type { AccountUser, Destination, Note } from './types'
import type { View } from './views'
import './App.css'

// The How are you? feelings (the owner's list, 2026-12-03), in the sidebar under its entry; keep in step with
// site_search.FEELINGS.
// The good feelings first, then the hard ones, each A to Z (the owner's request, 2026-12-14).
const feelings = ['Awe', 'Grateful', 'Happy', 'Hopeful', 'Joyful', 'Serene', 'Angry', 'Bored', 'Depressed', 'Discouraged', 'Fearful', 'Frustrated', 'Sad']

// What the pages show until the administrator's settings arrive, and if they cannot be had.
// The pages a visitor who is not logged in may open while "Login required" is on. Not Set up account: then only an
// administrator sets up accounts (Site users), and the API refuses sign-ups.
// The tab's chosen plan for the plan songs page (sessionStorage).
const PLAN_SONGS_KEY = 'planSongsPlanId'

const lockedOutViews: View[] = ['login', 'forgot', 'reset', 'verify', 'unsubscribe', 'messageRequest', 'twoStep', 'privacy', 'smsTerms', 'postingPolicy']

// A domain with its own name (domainTitle.ts) shows that name instead of the title.
const defaultSiteSettings: SiteSettings = settingsForThisDomain({
  title: 'Bible and Beyond',
  copyright: 'Copyright © 2026 by Paul Carrick. All Rights Reserved.',
})

// The links in our emails open the site with ?verify=..., ?reset=..., ?unsubscribe=... or ?message-request=...
// (a request to send the member posts, 2026-11-23) on the end.
// ?two-step=... is a two-step login link (TwoStepConfirmPage; 2026-12-01).
function readEmailLink(): { kind: 'verify' | 'reset' | 'unsubscribe' | 'messageRequest' | 'twoStep'; token: string } | null {
  const parameters = new URLSearchParams(window.location.search)
  for (const kind of ['verify', 'reset', 'unsubscribe'] as const) {
    const token = parameters.get(kind)
    if (token) {
      return { kind, token }
    }
  }
  const twoStep = parameters.get('two-step')
  if (twoStep) {
    return { kind: 'twoStep', token: twoStep }
  }
  const request = parameters.get('message-request')
  return request ? { kind: 'messageRequest', token: request } : null
}

// The reader an address such as /books?book=apostles-creed or /devotionals?devotional=grace-for-every-day asks
// for, at the start of that book or at today's reading of a daily devotional; null for any other address.
function libraryLink(address: URL): Destination | null {
  const view = viewForAddress(address.pathname)
  const id = address.searchParams.get(view === 'books' ? 'book' : 'devotional') ?? ''
  if ((view !== 'books' && view !== 'devotionals') || !/^[a-z0-9-]{3,50}$/.test(id)) {
    return null
  }
  return { id: Date.now(), kind: 'devotional', devotional: id, section: -1, unit: -1, onlyIfFound: true }
}

function App() {
  // Never leave the site locked behind an invisible full-screen layer (fullScreen.ts).
  useFullScreenGuard()
  const [emailLink] = useState(readEmailLink)
  // Back from Planning Center's sign-in (Log in with Planning Center): its result, read before the address is tidied.
  const [planningCenterResult] = useState(readPlanningCenterResult)
  // An address such as /?read=BSB&book=62&chapter=4&verse=1 (the FAQ's verse links, opened in a new tab).
  const [verseLink] = useState(() => readVerseAddress(window.location.search))
  // An address such as /faq?question=... (a link to another answer in a note from the site owner, opened in a
  // new tab). It is read here because the address is tidied to /faq before the FAQ page first draws.
  // A hit of Search everything asks for a question in the same way, with a new id each time.
  const [faqRequest, setFaqRequest] = useState<{ question: string; id: number } | null>(() => {
    const question = viewForAddress(window.location.pathname) === 'faq' ? new URLSearchParams(window.location.search).get('question') : null
    return question ? { question, id: 0 } : null
  })
  // An address such as /books?book=apostles-creed: the Other books reader at the start of that book, or
  // /devotionals?devotional=grace-for-every-day: the devotionals reader at today's reading of a daily one (a link
  // from an FAQ note, another site or a bookmark). Read here, before the address is tidied.
  const [bookLink] = useState((): Destination | null => libraryLink(new URL(window.location.href)))
  // The song a /music?song=amazing-grace address names, shown when the music page opens (read here, before the
  // address is tidied to /music). The search page's "Play this song" sets it too, with a new key each time.
  const [musicFocus, setMusicFocus] = useState<{ id: string; key: number } | null>(() => {
    const song = new URLSearchParams(window.location.search).get('song') ?? ''
    return viewForAddress(window.location.pathname) === 'music' && /^[a-z0-9-]{3,50}$/.test(song) ? { id: song, key: Date.now() } : null
  })
  // The invitation a "Propose another time" link names (/appointments?invitation=12): kept in the tab until the
  // Appointments page opens it, so it survives logging in. Read here, before the address is tidied.
  useState(() => {
    const invitation = new URLSearchParams(window.location.search).get('invitation') ?? ''
    if (viewForAddress(window.location.pathname) === 'appointments' && /^[0-9]{1,12}$/.test(invitation)) {
      sessionStorage.setItem(INVITATION_FOCUS_KEY, invitation)
    }
    return null
  })
  // A shared playlist to play on the music page (Play on Public lists), with a new key each time.
  const [musicPlayRequest, setMusicPlayRequest] = useState<{ name: string; songIds: string[]; key: number } | null>(null)
  // The shared playlist a /public-lists?playlist=12 address names (a link sent from Copy link), opened when Public
  // lists opens (read here, before the address is tidied to /public-lists).
  const [publicPlaylistFocus] = useState<number | null>(() => {
    const playlist = new URLSearchParams(window.location.search).get('playlist') ?? ''
    return viewForAddress(window.location.pathname) === 'publicLists' && /^[0-9]{1,12}$/.test(playlist) ? Number(playlist) : null
  })
  // The map a /maps?map=pauls-journeys address names, shown when the maps page opens (read here, before the
  // address is tidied to /maps). The search pages' "Open this map" sets it too, with a new key each time.
  const [mapFocus, setMapFocus] = useState<{ id: string; key: number } | null>(() => {
    const map = new URLSearchParams(window.location.search).get('map') ?? ''
    return viewForAddress(window.location.pathname) === 'maps' && /^[a-z0-9-]{3,50}$/.test(map) ? { id: map, key: Date.now() } : null
  })
  // The published maps; their sidebar group shows only when there are some.
  const [maps, setMaps] = useState<MapInfo[]>([])
  // The external sites the administrators chose to show; their sidebar group shows only when there are some.
  const [externalSites, setExternalSites] = useState<ExternalSite[]>([])
  // Books in Amazon's Kindle reader, listed with the Devotionals or the Other books (KindleShelf).
  const [kindleBooks, setKindleBooks] = useState<KindleBook[]>([])
  // The published songs of the Christian music section; its sidebar group shows only when there are some.
  const [songs, setSongs] = useState<MusicSong[]>([])
  const [translations, setTranslations] = useState<Translation[]>([])
  const [books, setBooks] = useState<Book[]>([])
  const [commentaries, setCommentaries] = useState<CommentarySource[]>([])
  const [devotionals, setDevotionals] = useState<DevotionalInfo[]>([])
  // The Other books: read by chapter like a devotional, on their own page.
  const [otherBooks, setOtherBooks] = useState<DevotionalInfo[]>([])
  const [siteSettings, setSiteSettings] = useState<SiteSettings>(() => siteBrand() ? { ...defaultSiteSettings, title: '' } : defaultSiteSettings)
  // Until the settings arrive the header leaves the emblem's place empty, so a replaced emblem never flashes
  // the site's own first.
  const [areSettingsLoaded, setAreSettingsLoaded] = useState(false)
  const [user, setUser] = useState<AccountUser | null>(null)
  // Whether the first "who is logged in" answer has come (so My account does not say "log in" while it loads).
  const [isAccountKnown, setIsAccountKnown] = useState(false)
  // My forms in the account menu (MyFormsPage.tsx): only for a logged-in member who has a form to fill in (open to
  // All or kept to a group they are in), has sent one in or is sent the forms that come in.
  // (The account it was found for, so another account logging in never sees the last one's answer.)
  const [myFormsAccount, setMyFormsAccount] = useState(0)
  const hasMyForms = Boolean(user) && myFormsAccount === user?.id
  useEffect(() => {
    if (!user) {
      return
    }
    let isCurrent = true
    const accountId = user.id
    fetchMyForms()
      .then((found) => {
        if (isCurrent) {
          setMyFormsAccount(found.forms.length > 0 || found.submissions.length > 0
            || (found.planning_center_forms?.length ?? 0) > 0 || (found.planning_center_sent?.length ?? 0) > 0
            || found.receives_forms
            ? accountId : 0)
        }
      })
      .catch(() => undefined)
    return () => {
      isCurrent = false
    }
  }, [user?.id])
  // The Prayer Chain in the sidebar (PrayerChainPage.tsx): only once the server has said this member may see it.
  const [prayerChainAccount, setPrayerChainAccount] = useState(0)
  const hasPrayerChain = Boolean(user) && prayerChainAccount === user?.id
  useEffect(() => {
    if (!user?.planning_center) {
      return
    }
    let isCurrent = true
    const accountId = user.id
    fetchMaySeePrayerChain()
      .then((maySee) => {
        if (isCurrent) {
          setPrayerChainAccount(maySee ? accountId : 0)
        }
      })
      .catch(() => undefined)
    return () => {
      isCurrent = false
    }
  }, [user?.id, user?.planning_center])
  const [resendMessage, setResendMessage] = useState('')
  // Where a note's link asked a reader to open, with a new id each time.
  const [destination, setDestination] = useState<Destination | null>(verseLink ?? bookLink)
  const [loadErrorMessage, setLoadErrorMessage] = useState('')
  // The page the visit opens on: an emailed link's page, the reader for a verse address, else the page the
  // address names (/help, /faq, ...).
  const [initialView] = useState<View>(
    () => emailLink?.kind ?? (verseLink ? 'read' : viewForAddress(window.location.pathname)),
  )
  const [activeView, setActiveView] = useState<View>(initialView)
  // The plan whose songs /plan-songs shows (from a Songs button on My schedule); kept for the tab so a reload keeps it.
  const [planSongsId, setPlanSongsId] = useState(() => sessionStorage.getItem(PLAN_SONGS_KEY) ?? '')
  // Each page visited is an entry in the browser's history (only for this tab, nothing is stored), so Back
  // and Forward move between pages. Where each entry was scrolled to is kept here, by entry number.
  const scrollPlaces = useRef(new Map<number, number>())
  // The first history entry is the page the visit opened on, at that page's own address. It is set before
  // anything can be clicked, so a quick first click cannot be overwritten. An emailed link's token is taken
  // out of the address so it is not bookmarked or shared by mistake, and a verse address is too, because the
  // reader moves on from it.
  const [firstEntry] = useState(() => {
    const state: PageHistoryState = { view: initialView, entry: Date.now() }
    window.history.scrollRestoration = 'manual'
    // Where an ad's visit came from (gclid, utm_...) stays on the first address, so Google's tags can read it.
    window.history.replaceState(state, '', addressFor(initialView, campaignQuery(window.location.search)))
    return state.entry
  })
  const currentEntry = useRef(firstEntry)
  // On a phone the sidebar is a menu under the header.
  const [isMenuOpen, setIsMenuOpen] = useState(false)
  // The feeling chosen in the sidebar's How are you? list (2026-12-03), with a new id each time so the same one
  // chosen again searches again.
  const [feeling, setFeeling] = useState<{ word: string; id: number } | null>(null)
  // Whether that list is showing: only once How are you? is clicked in the sidebar (a second click hides it), not
  // when the page is reached any other way (a reload, a link, Back).
  const [areFeelingsOpen, setAreFeelingsOpen] = useState(false)

  useEffect(() => {
    Promise.all([fetchTranslations(), fetchBooks(), fetchCommentarySources()])
      .then(([loadedTranslations, loadedBooks, loadedCommentaries]) => {
        setTranslations(loadedTranslations)
        setBooks(loadedBooks)
        setCommentaries(loadedCommentaries)
      })
      .catch((error) =>
        setLoadErrorMessage(error instanceof Error ? error.message : 'Could not load Bible data'),
      )
  }, [])

  // The devotionals are optional: their entry only appears when there are some, and a failure to load
  // them must not stop the rest of the site.
  useEffect(() => {
    fetchDevotionals()
      .then(setDevotionals)
      .catch(() => setDevotionals([]))
    fetchOtherBooks()
      .then(setOtherBooks)
      .catch(() => setOtherBooks([]))
    fetchMusic()
      .then(setSongs)
      .catch(() => setSongs([]))
    fetchMaps()
      .then(setMaps)
      .catch(() => setMaps([]))
    fetchExternalSites()
      .then(setExternalSites)
      .catch(() => setExternalSites([]))
    fetchKindleBooks()
      .then(setKindleBooks)
      .catch(() => setKindleBooks([]))
  }, [])

  // The title and the copyright line are set in the Drupal admin. A failure to load them must not stop
  // the site: it shows the ones it started with.
  useEffect(() => {
    fetchSiteSettings()
      .then((settings) => setSiteSettings(settingsForThisDomain(settings)))
      .catch(() => setSiteSettings(defaultSiteSettings))
      .finally(() => setAreSettingsLoaded(true))
  }, [])

  // The browser-tab icon: an uploaded one replaces the site's own (index.html links /favicon.svg).
  useEffect(() => {
    const link = document.querySelector<HTMLLinkElement>('link[rel="icon"]')
    if (!link) {
      return
    }
    if (siteSettings.tab_icon) {
      link.removeAttribute('type')
      link.href = siteIconAddress(siteSettings.tab_icon)
    } else {
      link.type = 'image/svg+xml'
      link.href = '/favicon.svg'
    }
  }, [siteSettings.tab_icon])

  // On Back or Forward, show that entry's page at the place it was scrolled to when it was left. The pages stay
  // mounted, so their contents (search results, the chapter being read) are as they were.
  useEffect(() => {
    function showHistoryEntry(event: PopStateEvent) {
      scrollPlaces.current.set(currentEntry.current, window.scrollY)
      const state = readPageHistoryState(event.state)
      currentEntry.current = state?.entry ?? Date.now()
      const place = scrollPlaces.current.get(currentEntry.current) ?? 0
      // The page has to be on screen before it can be scrolled to its place.
      flushSync(() => {
        setActiveView(state?.view ?? viewForAddress(window.location.pathname))
        setIsMenuOpen(false)
      })
      window.scrollTo(0, place)
    }
    window.addEventListener('popstate', showHistoryEntry)
    return () => window.removeEventListener('popstate', showHistoryEntry)
  }, [])

  // Set when the visitor has just closed their account (My account then says so instead of "please log in").
  const [wasAccountClosed, setWasAccountClosed] = useState(false)

  // Whether a visitor is logged in (the browser sends its session cookie). Nobody has to be.
  useEffect(() => {
    fetchCurrentUser()
      .then(setUser)
      .catch(() => setUser(null))
      .finally(() => setIsAccountKnown(true))
  }, [])

  // The tab's title: the page's own name and the site's, as in the HTML each page is sent with (pageInfo.json,
  // scripts/make-page-files.mjs), so search engines that run the script see the same title.
  useEffect(() => {
    if (!siteSettings.title) {
      return
    }
    const pageTitle = pageTitleFor(activeView)
    document.title = pageTitle ? `${pageTitle} – ${siteSettings.title}` : siteSettings.title
  }, [activeView, siteSettings.title])

  // One Analytics page view for each page shown (src/analytics.ts), once the site's title is known so the view
  // carries the right title. Back and Forward count as page views too.
  const lastViewCounted = useRef<number | null>(null)
  useEffect(() => {
    if (areSettingsLoaded && lastViewCounted.current !== currentEntry.current) {
      lastViewCounted.current = currentEntry.current
      trackPageView()
    }
  }, [activeView, areSettingsLoaded])

  // "Login required" (Site settings): until a visitor logs in, only the sign-in pages are shown (the API refuses the
  // rest). Logging in then reloads the page, so everything the site lists is loaded for the account.
  // Find a church: shown once the settings say it is on (so a site that turned it off never flashes it).
  const offersChurchFinder = areSettingsLoaded && siteSettings.church_finder !== false
  const isLockedOut = areSettingsLoaded && isAccountKnown && siteSettings.login_required === true && user === null
  const wasLockedOut = useRef(false)
  useEffect(() => {
    if (wasLockedOut.current && !isLockedOut) {
      // Back to the Appointments page when a "Propose another time" link brought them to log in.
      window.location.assign(addressFor(sessionStorage.getItem(INVITATION_FOCUS_KEY) ? 'appointments' : 'welcome'))
    }
    wasLockedOut.current = isLockedOut
  }, [isLockedOut])
  const lockedOutView: View = lockedOutViews.includes(activeView) ? activeView : 'login'

  const handleVerified = useCallback((verifiedUser: AccountUser | null) => setUser(verifiedUser), [])

  // The link on a note: open the reader that shows what the note is about, at that place.
  function openNoteItem(note: Note) {
    const id = Date.now()
    if (note.item_type === 'bible_verse') {
      setDestination({
        id,
        kind: 'bible',
        translation: note.source_code,
        book: note.book_number ?? 1,
        chapter: note.chapter ?? 1,
        verse: note.verse ?? 1,
      })
      navigate('read')
    } else if (note.item_type === 'map') {
      openMap(note.source_code)
    } else if (note.item_type === 'commentary') {
      setDestination({
        id,
        kind: 'commentary',
        commentary: note.source_code,
        book: note.book_number ?? 1,
        chapter: note.chapter ?? 1,
        verse: note.verse ?? 1,
      })
      navigate('browse')
    } else {
      setDestination({ id, kind: 'devotional', devotional: note.source_code, section: note.section ?? 0, unit: note.unit ?? 1 })
      // A note on an Other book is kept like one on a devotional reading; it opens in the books' reader.
      navigate(otherBooks.some((book) => book.id === note.source_code) ? 'books' : 'devotionals')
    }
  }

  // An entry of My lists, opened where it came from.
  function openListEntry(entry: SavedListEntry) {
    const id = Date.now()
    const target = entry.target
    if (entry.kind === 'bible') {
      setDestination({ id, kind: 'bible', translation: target.translation ?? '', book: target.book ?? 1, chapter: target.chapter ?? 1, verse: target.verse ?? 1 })
      navigate('read')
    } else if (entry.kind === 'commentary') {
      setDestination({ id, kind: 'commentary', commentary: target.commentary ?? '', book: target.book ?? 1, chapter: target.chapter ?? 1, verse: target.verse ?? 1 })
      navigate('browse')
    } else if (entry.kind === 'devotional' || entry.kind === 'book') {
      const devotional = target.devotional ?? ''
      setDestination({ id, kind: 'devotional', devotional, section: target.section ?? 0, unit: target.unit ?? 1 })
      navigate(isOtherBook(devotional) ? 'books' : 'devotionals')
    } else if (entry.kind === 'music') {
      setMusicFocus({ id: target.song ?? '', key: id })
      navigate('music')
    } else if (entry.kind === 'map') {
      openMap(target.map ?? '')
    } else {
      setFaqRequest({ question: target.question ?? entry.title, id })
      navigate('faq')
    }
  }

  // A verse link on a map: the Bible reader at that verse.
  function openVerse(verse: VerseInBible) {
    setDestination({ id: Date.now(), kind: 'bible', ...verse })
    navigate('read')
  }

  // A link to a verse or an Other resource in the site's own text (an FAQ note or answer) opens here, with Back
  // returning to it, instead of in a new tab (2026-12-10, the owner's request).
  function openSiteAddress(href: string): boolean {
    let address: URL
    try {
      address = new URL(href, window.location.origin)
    } catch {
      return false
    }
    if (address.origin !== window.location.origin) {
      return false
    }
    const verse = address.pathname === '/' ? readVerseAddress(address.search) : null
    if (verse) {
      setDestination(verse)
      navigate('read')
      return true
    }
    const link = libraryLink(address)
    if (link) {
      setDestination(link)
      navigate(viewForAddress(address.pathname))
      return true
    }
    return false
  }

  function openMap(mapId: string) {
    setMapFocus({ id: mapId, key: Date.now() })
    navigate('maps')
  }

  // Open a page: a new history entry (unless it is the page already shown), at the top.
  // Whether a reading named by a link belongs to the Other books (else it is a devotional's).
  function isOtherBook(id: string) {
    return otherBooks.some((book) => book.id === id)
  }

  function navigate(view: View) {
    if (view !== readPageHistoryState(window.history.state)?.view) {
      // Where the page being left was scrolled to, for coming back to it.
      scrollPlaces.current.set(currentEntry.current, window.scrollY)
      currentEntry.current = Math.max(Date.now(), currentEntry.current + 1)
      const state: PageHistoryState = { view, entry: currentEntry.current }
      window.history.pushState(state, '', addressFor(view))
    }
    setActiveView(view)
    // How are you? keeps the menu open on a phone: its list of feelings is in the menu, under the entry.
    if (view !== 'howAreYou') {
      setIsMenuOpen(false)
      setAreFeelingsOpen(false)
    }
    window.scrollTo(0, 0)
  }

  // The disclaimer for the page shown (Site settings; cleaned on the server), or "" for none.
  // The External sites page has its note there too (set on the Drupal External sites page; 2026-12-06).
  const disclaimerPage: 'commentaries' | 'books' | 'music' | 'external_sites' | null =
    activeView === 'browse' || activeView === 'commentary' ? 'commentaries'
      : activeView === 'books' || activeView === 'searchBooks' ? 'books'
        : activeView === 'music' || activeView === 'searchMusic' ? 'music'
          : activeView === 'externalSites' ? 'external_sites' : null
  const disclaimer = disclaimerPage ? (siteSettings.disclaimers?.[disclaimerPage] ?? '') : ''

  const kindleDevotionals = kindleBooks.filter((book) => book.collection === 'devotionals')
  const kindleOtherBooks = kindleBooks.filter((book) => book.collection === 'books')

  // The commentaries and the devotionals only appear in the sidebar once there are some.
  const navGroups: NavGroup[] = [
    {
      entries: [
        { view: 'welcome', label: 'Welcome' },
        {
          view: 'howAreYou',
          label: 'How are you?',
          under: areFeelingsOpen && (
            <label className="side-nav-feelings">
              <span className="visually-hidden">I feel</span>
              <select
                value={feeling?.word ?? ''}
                onChange={(event) => {
                  setFeeling({ word: event.target.value, id: Date.now() })
                  setIsMenuOpen(false)
                  window.scrollTo(0, 0)
                }}
              >
                <option value="" disabled>
                  I feel…
                </option>
                {feelings.map((word) => (
                  <option key={word} value={word}>
                    {word}
                  </option>
                ))}
              </select>
            </label>
          ),
        },
        { view: 'searchAll', label: 'Search everything' },
      ],
    },
    {
      heading: 'Bible',
      entries: [
        { view: 'read', label: 'Read the Bible' },
        { view: 'bible', label: 'Search the Bible' },
      ],
    },
    ...(commentaries.length > 0
      ? [
          {
            heading: 'Commentaries',
            entries: [
              { view: 'browse' as View, label: 'Read the commentaries' },
              { view: 'commentary' as View, label: 'Search the commentaries' },
            ],
          },
        ]
      : []),
    // A collection with only Kindle books still has its entry (there is nothing to search in them).
    ...(devotionals.length > 0 || kindleDevotionals.length > 0
      ? [
          {
            heading: 'Devotionals',
            entries: [
              { view: 'devotionals' as View, label: 'Read the devotionals' },
              ...(devotionals.length > 0 ? [{ view: 'searchDevotionals' as View, label: 'Search the devotionals' }] : []),
            ],
          },
        ]
      : []),
    ...(otherBooks.length > 0 || kindleOtherBooks.length > 0
      ? [
          {
            heading: 'Other resources',
            entries: [
              { view: 'books' as View, label: 'Read other resources' },
              ...(otherBooks.length > 0 ? [{ view: 'searchBooks' as View, label: 'Search other resources' }] : []),
            ],
          },
        ]
      : []),
    ...(songs.length > 0
      ? [
          {
            heading: 'Christian media',
            entries: [
              { view: 'music' as View, label: 'Listen to the media' },
              { view: 'searchMusic' as View, label: 'Search the media' },
            ],
          },
        ]
      : []),
    ...(maps.length > 0
      ? [
          {
            heading: 'Maps',
            entries: [
              { view: 'maps' as View, label: 'View the maps' },
              { view: 'searchMaps' as View, label: 'Search the maps' },
            ],
          },
        ]
      : []),
    // Other sites the administrators set up and chose to show (the Drupal "External sites" page): only when there are
    // some (the owner's request, 2026-11-19).
    ...(externalSites.length > 0
      ? [{ heading: 'External sites', entries: [{ view: 'externalSites' as View, label: 'Other sites we use' }] }]
      : []),
    // The FAQ is about the faith, not about this site, so it has a group of its own rather than sitting under About.
    { heading: 'Questions', entries: [{ view: 'faq' as View, label: 'FAQ' }] },
    // Ways to get help or connect (the Drupal "Connecting" page; ConnectingPage.tsx) and the AI church finder
    // (ChurchFinderPage.tsx), split into two pages at the owner's request.
    {
      heading: 'Connecting',
      entries: [
        { view: 'connect' as View, label: 'Connect' },
        // Only while "Search for churches" is on (a church's own copy of the site may turn it off).
        ...(offersChurchFinder ? [{ view: 'findChurch' as View, label: 'Find a church' }] : []),
      ],
    },
    // A picture of a random verse, and of today's reading of a daily devotional (DayCardPage.tsx).
    {
      heading: 'Today',
      entries: [
        { view: 'verseOfTheDay' as View, label: 'Verse of the day' },
        ...(devotionals.some((devotional) => devotional.kind === 'daily')
          ? [{ view: 'devotionalOfTheDay' as View, label: 'Devotional of the day' }]
          : []),
      ],
    },
    // Everyone may read Conversations and the Prayer Wall; only accounts an administrator allowed (use_conversations)
    // may write. The two keep their posts apart (a board on each post).
    {
      heading: 'Members',
      entries: [
        { view: 'conversations' as View, label: 'Conversations' },
        { view: 'prayerWall' as View, label: 'Prayer Wall' },
        // Planning Center's Prayer Chain requests: only for the members of the Prayer Chain.
        ...(hasPrayerChain ? [{ view: 'prayerChain' as View, label: 'Prayer Chain' }] : []),
        // Lists members shared from My lists (accounts allowed share_lists); everyone may read them.
        { view: 'publicLists' as View, label: 'Public lists' },
        // The members' scheduler (AppointmentsPage): only for a logged-in member.
        ...(user ? [{ view: 'appointments' as View, label: 'Appointments' }] : []),
      ],
    },
    {
      heading: 'About',
      entries: [
        { view: 'help' as View, label: 'Help' },
        { view: 'tutorial' as View, label: 'Tutorial video' },
        { view: 'contact' as View, label: 'Contact' },
        { view: 'privacy' as View, label: 'Privacy' },
        { view: 'smsTerms' as View, label: 'Text message terms' },
        { view: 'postingPolicy' as View, label: 'Posting policy' },
      ],
    },
  ]

  return (
    <AccountContext.Provider value={{ user, onNavigate: navigate, onOpenAddress: openSiteAddress }}>
      <div className="app-shell">
        <SiteHeader
          title={siteSettings.title}
          tagline={siteSettings.tagline}
          iconAddress={!areSettingsLoaded ? null : siteSettings.header_icon ? siteIconAddress(siteSettings.header_icon) : '/logo-icon.svg'}
          isMenuOpen={isMenuOpen}
          onToggleMenu={() => setIsMenuOpen(!isMenuOpen)}
          onGoHome={() => navigate('welcome')}
          user={user}
          onSetUpAccount={() => navigate('register')}
          canSetUpAccount={!siteSettings.login_required}
          onShowNotes={() => navigate('notes')}
          onShowLists={() => navigate('lists')}
          onShowCards={() => navigate('cards')}
          onShowForms={() => navigate('forms')}
          hasForms={hasMyForms}
          onShowTeamSongs={() => navigate('teamSongs')}
          onShowTasks={() => navigate('tasks')}
          onShowAppointments={() => navigate('appointments')}
          onShowMessages={() => navigate('messages')}
          onShowAccount={() => navigate('account')}
          onLogIn={() => navigate('login')}
          onLogOut={() => {
            logOut()
              .catch(() => undefined)
              .finally(() => {
                if (siteSettings.login_required) {
                  // Nothing the account loaded is left on the page.
                  window.location.assign(addressFor('login'))
                  return
                }
                setUser(null)
                navigate('welcome')
              })
          }}
        />

        <div className={isLockedOut ? 'site-body site-body-without-nav' : 'site-body'}>
          {!isLockedOut && <SideNav
              groups={navGroups}
              activeView={activeView}
              isOpen={isMenuOpen}
              onNavigate={(view) => {
                // How are you? opens its list of feelings under it; clicked again while open, it hides it.
                if (view === 'howAreYou') {
                  setAreFeelingsOpen((open) => (activeView === 'howAreYou' ? !open : true))
                }
                navigate(view)
              }}
            />}

          {/* The page content and the footer share the column to the right of the sidebar. */}
          <div className="site-column">
            {!areSettingsLoaded || !isAccountKnown ? (
              // A moment while the settings and the login are checked, so a closed site never shows its pages.
              <main className="site-main" id="content" />
            ) : isLockedOut ? (
              <main className="site-main" id="content">
                {lockedOutView === 'unsubscribe' && emailLink && <UnsubscribePage token={emailLink.token} />}
                {lockedOutView === 'messageRequest' && emailLink && <MessageRequestPage token={emailLink.token} onNavigate={navigate} />}
                {lockedOutView === 'twoStep' && emailLink && <TwoStepConfirmPage token={emailLink.token} />}
                {lockedOutView === 'verify' && emailLink && <VerifyEmailPage token={emailLink.token} onVerified={handleVerified} />}
                {lockedOutView === 'privacy' && <PrivacyPage onNavigate={navigate} siteTitle={siteSettings.title} />}
                {lockedOutView === 'smsTerms' && <SmsTermsPage onNavigate={navigate} siteTitle={siteSettings.title} />}
                {lockedOutView === 'postingPolicy' && <PostingPolicyPage onNavigate={navigate} siteTitle={siteSettings.title} />}
                {(lockedOutView === 'login' || lockedOutView === 'forgot' || lockedOutView === 'reset') && (
                  <AccountPage
                    key={lockedOutView}
                    mode={lockedOutView}
                    token={emailLink?.token ?? ''}
                    onDone={(loggedInUser) => setUser(loggedInUser)}
                    onNavigate={navigate}
                    isLoginRequired
                    siteTitle={siteSettings.title}
                    offersPlanningCenter={siteSettings.planning_center_login === true}
                    planningCenterResult={planningCenterResult}
                  />
                )}
              </main>
            ) : (
            <main className="site-main" id="content">
              {loadErrorMessage && <p className="error">{loadErrorMessage}</p>}

              {/* The administrators' messages to this member, once each, at the top of the Welcome page (the owner's
                  choice, 2026-12-03): asked for only while that page is shown, as showing them marks them read. */}
              {activeView === 'welcome' && user && (
                <MessagesBanner key={user.id} userId={user.id} onShowAll={() => navigate('messages')} />
              )}
              {activeView === 'welcome' && (
                <WelcomePage
                siteTitle={siteSettings.title}
                  welcomeHtml={siteSettings.welcome_html}
                  translations={translations}
                  commentaries={commentaries}
                  devotionals={devotionals}
                  otherBooks={otherBooks}
                  songs={songs}
                  maps={maps}
                  onNavigate={navigate}
                />
              )}
              {/* Below the welcome cards, and a page of its own (Search everything in the sidebar): one search, so the
                  words and hits are the same on both. Kept mounted so its hits are still there after going Back. */}
              <WelcomeSearch
                isHidden={activeView !== 'welcome' && activeView !== 'searchAll'}
                isPage={activeView === 'searchAll'}
                onOpen={(found, view) => {
                  setDestination(found)
                  navigate(view)
                }}
                onOpenSong={(songId) => {
                  setMusicFocus({ id: songId, key: Date.now() })
                  navigate('music')
                }}
                onOpenMap={openMap}
                onOpenFaq={(question) => {
                  setFaqRequest({ question, id: Date.now() })
                  navigate('faq')
                }}
              />
              {/* Under the search on the Welcome page (the owner's order, 2026-12-03): anyone may read Conversations;
                  only members an administrator allowed may write. */}
              {activeView === 'welcome' && (
                <div className="welcome">
                  <ConversationsWelcomeCard onNavigate={navigate} />
                </div>
              )}
              {/* How are you? (2026-12-03): the same search, with a list of feelings searched with AI. */}
              <WelcomeSearch
                isHidden={activeView !== 'howAreYou'}
                isPage
                feeling={feeling}
                onOpen={(found, view) => {
                  setDestination(found)
                  navigate(view)
                }}
                onOpenSong={(songId) => {
                  setMusicFocus({ id: songId, key: Date.now() })
                  navigate('music')
                }}
                onOpenMap={openMap}
                onOpenFaq={(question) => {
                  setFaqRequest({ question, id: Date.now() })
                  navigate('faq')
                }}
              />
              {user && user.logs_in_with_phone && !user.phone_verified && <ConfirmPhoneBox user={user} onConfirmed={setUser} />}
              {user && user.email && !user.email_verified && activeView !== 'verify' && (
                <p className="contact-sent" role="status">
                  Please confirm your email address: we sent a link to {user.email}.{' '}
                  <button
                    type="button"
                    className="link-button"
                    onClick={() => {
                      setResendMessage('')
                      resendVerification()
                        .then(() => setResendMessage('Sent. If it does not arrive in a few minutes, check your spam folder.'))
                        .catch((error: Error) => setResendMessage(error.message))
                    }}
                  >
                    Send it again
                  </button>{' '}
                  {resendMessage}
                </p>
              )}
              {/* Kept mounted so a half-written post is not lost; made again for another account. */}
              <ConversationsPage key={`conversations-${user?.id ?? 'logged-out'}`} isHidden={activeView !== 'conversations'} />
              <ConversationsPage key={`prayer-${user?.id ?? 'logged-out'}`} board="prayer" isHidden={activeView !== 'prayerWall'} />
              {activeView === 'notes' && <NotesPage books={books} translation={chooseContextTranslation(translations, user?.default_bible)} onOpenItem={openNoteItem} />}
              {activeView === 'publicLists' && <PublicListsPage
                  key={`public-lists-${user?.id ?? 'logged-out'}`}
                  onOpenEntry={openListEntry}
                  onNavigate={navigate}
                  initialPlaylistId={publicPlaylistFocus}
                  onPlayPlaylist={(name, songIds) => {
                    setMusicPlayRequest({ name, songIds, key: Date.now() })
                    navigate('music')
                  }}
                />}
              {activeView === 'messages' && <MyMessagesPage key={`messages-${user?.id ?? 'logged-out'}`} />}
              {activeView === 'appointments' && <AppointmentsPage key={`appointments-${user?.id ?? 'logged-out'}`} offersPlanningCenter={siteSettings.planning_center_schedule === true} />}
              {activeView === 'tasks' && <MyTasksPage key={`tasks-${user?.id ?? 'logged-out'}`} onNavigate={navigate} offersPlanningCenter={siteSettings.planning_center_schedule === true} onShowPlanSongs={(planId) => {
                sessionStorage.setItem(PLAN_SONGS_KEY, planId)
                setPlanSongsId(planId)
                navigate('planSongs')
              }} />}
              {activeView === 'forms' && <MyFormsPage key={`forms-${user?.id ?? 'logged-out'}`} onNavigate={navigate} />}
              {activeView === 'prayerChain' && <PrayerChainPage key={`prayer-chain-${user?.id ?? 'logged-out'}`} />}
              {activeView === 'teamSongs' && <TeamSongsPage key={`team-songs-${user?.id ?? 'logged-out'}`} />}
              {activeView === 'planSongs' && (planSongsId ? (
                <TeamSongsPage key={`plan-songs-${user?.id ?? 'logged-out'}-${planSongsId}`} planId={planSongsId} onBack={() => navigate('tasks')} />
              ) : (
                <section>
                  <h1>Songs for the plan</h1>
                  <p>Open the songs from the Songs button beside a date on My schedule.</p>
                </section>
              ))}
              {activeView === 'cards' && <MyCardsPage key={`cards-${user?.id ?? 'logged-out'}`} translations={translations} onNavigate={navigate} />}
              {activeView === 'lists' && <MyListsPage key={`lists-${user?.id ?? 'logged-out'}`} onOpenEntry={openListEntry} onNavigate={navigate} />}
            {activeView === 'unsubscribe' && emailLink && <UnsubscribePage token={emailLink.token} />}
            {activeView === 'messageRequest' && emailLink && <MessageRequestPage token={emailLink.token} onNavigate={navigate} />}
            {activeView === 'twoStep' && emailLink && <TwoStepConfirmPage token={emailLink.token} />}
            {activeView === 'verify' && emailLink && (
                <VerifyEmailPage token={emailLink.token} onVerified={handleVerified} />
              )}
              {(activeView === 'register' || activeView === 'login' || activeView === 'forgot' || activeView === 'reset') && (
                <AccountPage
                  key={activeView}
                  mode={activeView}
                  token={emailLink?.token ?? ''}
                  onDone={(loggedInUser) => {
                    setUser(loggedInUser)
                    navigate(sessionStorage.getItem(INVITATION_FOCUS_KEY) ? 'appointments' : 'welcome')
                  }}
                  onNavigate={navigate}
                  books={books}
                  offersPlanningCenter={siteSettings.planning_center_login === true}
                  planningCenterResult={planningCenterResult}
                />
              )}
              {activeView === 'help' && <HelpPage translations={translations} onNavigate={navigate} hasMusic={songs.length > 0} hasMaps={maps.length > 0} hasCommentaries={commentaries.length > 0} loginRequired={siteSettings.login_required === true} hasChurchFinder={offersChurchFinder} offersPlanningCenter={siteSettings.planning_center_login === true} hasApostlesCreed={otherBooks.some((book) => book.id === 'apostles-creed')} siteTitle={siteSettings.title} />}
              {activeView === 'tutorial' && <TutorialPage onNavigate={navigate} siteTitle={siteSettings.title} />}
              {activeView === 'externalSites' && <ExternalSitesPage sites={externalSites} introHtml={siteSettings.external_sites_intro} />}
              {activeView === 'connect' && <ConnectingPage />}
              {activeView === 'findChurch' && offersChurchFinder && <ChurchFinderPage />}
              {/* Find a church turned off: its address shows the Connect page instead. */}
              {activeView === 'findChurch' && areSettingsLoaded && !offersChurchFinder && <ConnectingPage />}
              {activeView === 'privacy' && <PrivacyPage onNavigate={navigate} siteTitle={siteSettings.title} />}
              {activeView === 'smsTerms' && <SmsTermsPage onNavigate={navigate} siteTitle={siteSettings.title} />}
              {activeView === 'postingPolicy' && <PostingPolicyPage onNavigate={navigate} siteTitle={siteSettings.title} />}
              {(activeView === 'verseOfTheDay' || activeView === 'devotionalOfTheDay') && (
                <DayCardPage
                  key={activeView}
                  kind={activeView === 'verseOfTheDay' ? 'verse' : 'devotional'}
                  translations={translations}
                  onOpenVerse={openVerse}
                  onOpenReading={(devotional, section, unit) => {
                    setDestination({ id: Date.now(), kind: 'devotional', devotional, section, unit })
                    navigate('devotionals')
                  }}
                />
              )}
              {activeView === 'account' && (
                <MyAccountPage
                  key={`account-${user?.id ?? 0}`}
                  user={user}
                  isAccountKnown={isAccountKnown}
                  wasAccountClosed={wasAccountClosed}
                  onUserChanged={setUser}
                  onNavigate={navigate}
                  onAccountClosed={() => {
                    setWasAccountClosed(true)
                    setUser(null)
                  }}
                  books={books}
                  offersPlanningCenter={siteSettings.planning_center_login === true}
                  planningCenterResult={planningCenterResult}
                  hasPlanningCenter={siteSettings.planning_center_schedule === true}
                />
              )}
              {activeView === 'copyright' && (
                <CopyrightPage onBack={() => navigate('help')} devotionals={[...devotionals, ...otherBooks]} commentaries={commentaries} />
              )}

              {/* The form stays mounted too, so a half-written message is not lost. */}
              <ContactPage isHidden={activeView !== 'contact'} />
              {/* The FAQ stays mounted too, so the answers it has shown are kept. */}
              <FaqPage isHidden={activeView !== 'faq'} questionRequest={faqRequest} />

              {/* The readers and searches stay mounted while another page is open, so nothing is lost. */}
              <BibleTab translations={translations} isHidden={activeView !== 'read'} destination={destination} />
              <SearchTab
                mode="bible"
                translations={translations}
                books={books}
                commentaries={commentaries}
                isHidden={activeView !== 'bible'}
                onShowCopyrights={() => navigate('copyright')}
              />
              {commentaries.length > 0 && (
                <>
                  <SearchTab
                    mode="commentary"
                    translations={translations}
                    books={books}
                    commentaries={commentaries}
                    isHidden={activeView !== 'commentary'}
                    onShowCopyrights={() => navigate('copyright')}
                  />
                  <BrowseTab commentaries={commentaries} translations={translations} isHidden={activeView !== 'browse'} destination={destination} />
                </>
              )}
              {devotionals.length > 0 && (
                <DevotionalsTab
                  devotionals={devotionals}
                  translations={translations}
                  isHidden={activeView !== 'devotionals'}
                  destination={destination?.kind === 'devotional' && isOtherBook(destination.devotional) ? null : destination}
                  kindleBooks={kindleDevotionals}
                />
              )}
              {devotionals.length === 0 && (
                <KindleShelf books={kindleDevotionals} isHidden={activeView !== 'devotionals'} pageHeading="Read the devotionals" />
              )}
              {otherBooks.length > 0 && (
                <DevotionalsTab
                  collection="books"
                  devotionals={otherBooks}
                  translations={translations}
                  isHidden={activeView !== 'books'}
                  destination={destination?.kind === 'devotional' && isOtherBook(destination.devotional) ? destination : null}
                  kindleBooks={kindleOtherBooks}
                />
              )}
              {otherBooks.length === 0 && (
                <KindleShelf books={kindleOtherBooks} isHidden={activeView !== 'books'} pageHeading="Read other resources" />
              )}
              {devotionals.length > 0 && (
                <BookSearchPage
                  books={devotionals}
                  collection="devotionals"
                  isHidden={activeView !== 'searchDevotionals'}
                  onOpen={(devotional, section, unit) => {
                    setDestination({ id: Date.now(), kind: 'devotional', devotional, section, unit })
                    navigate('devotionals')
                  }}
                />
              )}
              {otherBooks.length > 0 && (
                <BookSearchPage
                  books={otherBooks}
                  isHidden={activeView !== 'searchBooks'}
                  onOpen={(book, section, unit) => {
                    setDestination({ id: Date.now(), kind: 'devotional', devotional: book, section, unit })
                    navigate('books')
                  }}
                />
              )}
              {songs.length > 0 && (
                <>
                  <MusicPage songs={songs} isHidden={activeView !== 'music'} focus={musicFocus} playRequest={musicPlayRequest} />
                  <MusicSearchPage
                    isHidden={activeView !== 'searchMusic'}
                    onOpen={(songId) => {
                      setMusicFocus({ id: songId, key: Date.now() })
                      navigate('music')
                    }}
                  />
                </>
              )}
              {maps.length > 0 && (
                <>
                  <MapsPage maps={maps} isHidden={activeView !== 'maps'} focus={mapFocus} onOpenVerse={openVerse} />
                  <MapSearchPage isHidden={activeView !== 'searchMaps'} onOpen={openMap} />
                </>
              )}
              {/* The disclaimer of the commentaries', Other books' or media pages, when one is set (2026-12-03). */}
              {disclaimer && <div className="page-disclaimer" dangerouslySetInnerHTML={{ __html: disclaimer }} />}
            </main>
            )}

            <SiteFooter copyrightText={siteSettings.copyright} />
          </div>
        </div>
      </div>
      {/* The site-help chatbot, on every page (not while Login required keeps a visitor to the sign-in pages). */}
      {areSettingsLoaded && isAccountKnown && !isLockedOut && <SiteHelpChat />}
      <SiteTooltip />
    </AccountContext.Provider>
  )
}

export default App
