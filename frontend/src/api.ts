import { ownTimeZone } from './timeZones'
import type {
  BibleChapter,
  ParallelTranslation,
  BibleContents,
  MemberMessage,
  ReaderTranslation,
  CommentaryChapter,
  DevotionalContents,
  DevotionalSubscription,
  PrayerListSubscription,
  VerseSubscription,
  PostOptions,
  DevotionalInfo,
  DevotionalUnit,
  CommentaryContents,
  CommentaryResponse,
  CommentarySource,
  Book,
  ContextKind,
  Copyright,
  ParallelVerse,
  LexiconEntry,
  OriginalWordsResponse,
  RelatedDirection,
  RelatedResponse,
  SearchParameters,
  SearchResponse,
  SiteSettings,
  AccountUser,
  NewAccount,
  PostalAddress,
  Note,
  NotePage,
  ConversationBoard,
  ConversationPage,
  ConversationPost,
  MessagePermission,
  ConversationReply,
  NoteSubject,
  Translation,
  VerseContext,
} from './types'
import type { ListItem, ListItemKind, ListItemTarget } from './listItems'
import { siteBrand } from './siteBrand'
import type { CardStyle } from './cardStyle'

const mlServiceUrl = import.meta.env.VITE_ML_SERVICE_URL ?? 'http://localhost:8000'

const tooManyRequestsMessage =
  "You're searching too quickly. Please wait a few seconds and try again."
const serverErrorMessage =
  'The search service is not available right now. Please try again in a moment.'

async function readJson<T>(response: Response): Promise<T> {
  if (!response.ok) {
    // The web server answers a visitor who is over the rate limit with a plain page, not JSON.
    if (response.status === 429) {
      throw new Error(tooManyRequestsMessage)
    }
    let message =
      response.status >= 500 ? serverErrorMessage : `Request failed with status ${response.status}`
    try {
      const body = await response.json()
      if (typeof body.detail === 'string') {
        message = body.detail
      }
    } catch {
      // The response had no JSON body; keep the status message.
    }
    throw new Error(message)
  }
  return response.json()
}

export async function fetchTranslations(): Promise<Translation[]> {
  return readJson(await fetch(`${mlServiceUrl}/translations`))
}

// Show in Context: the verses around one verse. How many come before and after is set by an
// administrator. Full Chapter: every verse of the chapter that contains the verse.
export async function fetchContext(
  kind: Extract<ContextKind, 'context' | 'chapter'>,
  translation: string,
  book: number,
  chapter: number,
  verse: number,
  signal: AbortSignal,
): Promise<VerseContext> {
  const queryString = new URLSearchParams({
    translation,
    book: String(book),
    chapter: String(chapter),
    verse: String(verse),
  })
  const path = kind === 'chapter' ? 'chapter' : 'context'
  return readJson(await fetch(`${mlServiceUrl}/${path}?${queryString}`, { signal }))
}

// Other Translations: the same verse in every Bible stored on this site.
export async function fetchParallel(
  book: number,
  chapter: number,
  verse: number,
  signal: AbortSignal,
): Promise<ParallelVerse> {
  const queryString = new URLSearchParams({
    book: String(book),
    chapter: String(chapter),
    verse: String(verse),
  })
  return readJson(await fetch(`${mlServiceUrl}/parallel?${queryString}`, { signal }))
}

// The verse in each YouVersion Bible (Other Translations, on demand; added 2026-12-04).
export async function fetchParallelYouVersion(book: number, chapter: number, verse: number): Promise<ParallelTranslation[]> {
  const queryString = new URLSearchParams({ book: String(book), chapter: String(chapter), verse: String(verse) })
  return (await readJson<{ translations: ParallelTranslation[] }>(await fetch(`${mlServiceUrl}/parallel-youversion?${queryString}`))).translations
}

// Related Verses: the verses that Bible readers have linked to this one (cross references).
export async function fetchRelated(
  translation: string,
  book: number,
  chapter: number,
  verse: number,
  direction: RelatedDirection,
  signal: AbortSignal,
): Promise<RelatedResponse> {
  const queryString = new URLSearchParams({
    translation,
    book: String(book),
    chapter: String(chapter),
    verse: String(verse),
    direction,
  })
  return readJson(await fetch(`${mlServiceUrl}/related?${queryString}`, { signal }))
}

// Original Words: the Hebrew or Greek words of a verse (STEPBible data).
export async function fetchOriginalWords(
  book: number,
  chapter: number,
  verse: number,
  signal: AbortSignal,
): Promise<OriginalWordsResponse> {
  const queryString = new URLSearchParams({
    book: String(book),
    chapter: String(chapter),
    verse: String(verse),
  })
  return readJson(await fetch(`${mlServiceUrl}/original-words?${queryString}`, { signal }))
}

// A lexicon entry for a Strong's number, with verses that use the word shown in one Bible.
export async function fetchLexiconEntry(
  translation: string,
  strongCode: string,
  signal: AbortSignal,
): Promise<LexiconEntry> {
  const queryString = new URLSearchParams({ translation, strong_code: strongCode })
  return readJson(await fetch(`${mlServiceUrl}/lexicon?${queryString}`, { signal }))
}

// Commentaries: public-domain commentary notes on a verse (the first one that has notes unless one is named).
export async function fetchCommentaries(
  book: number,
  chapter: number,
  verse: number,
  commentary: string | null,
  signal: AbortSignal,
): Promise<CommentaryResponse> {
  const queryString = new URLSearchParams({
    book: String(book),
    chapter: String(chapter),
    verse: String(verse),
  })
  if (commentary) {
    queryString.set('commentary', commentary)
  }
  return readJson(await fetch(`${mlServiceUrl}/commentaries?${queryString}`, { signal }))
}

export async function fetchCopyrights(): Promise<Copyright[]> {
  return readJson(await fetch(`${mlServiceUrl}/copyrights`))
}

export async function fetchBooks(): Promise<Book[]> {
  return readJson(await fetch(`${mlServiceUrl}/books`))
}

export async function searchBible(
  searchParameters: SearchParameters,
  page: number,
  book: number | null,
  perPage: number,
  signal: AbortSignal,
): Promise<SearchResponse> {
  const queryString = new URLSearchParams({
    query: searchParameters.query,
    match_mode: searchParameters.matchMode,
    whole_words: String(searchParameters.wholeWords),
    book_start: String(searchParameters.bookStart),
    book_end: String(searchParameters.bookEnd),
    page: String(page),
    per_page: String(perPage),
  })
  for (const code of searchParameters.translations) {
    queryString.append('translations', code)
  }
  if (book !== null) {
    queryString.set('book', String(book))
  }
  if (searchParameters.sortBy !== null) {
    queryString.set('sort_by', searchParameters.sortBy)
    queryString.set('sort_direction', searchParameters.sortDirection)
  }
  // An AI search needs the login cookie (locally the page and the API are on different addresses).
  const credentials = searchParameters.matchMode === 'ai' ? 'include' : 'same-origin'
  return readJson(await fetch(`${mlServiceUrl}/search?${queryString}`, { signal, credentials }))
}

export async function fetchCommentarySources(): Promise<CommentarySource[]> {
  return readJson(await fetch(`${mlServiceUrl}/commentary-list`))
}

// Search inside the commentaries. Notes come back best match first, or in Bible order.
export async function searchCommentaries(
  searchParameters: SearchParameters,
  page: number,
  book: number | null,
  perPage: number,
  signal: AbortSignal,
): Promise<SearchResponse> {
  const queryString = new URLSearchParams({
    query: searchParameters.query,
    match_mode: searchParameters.matchMode,
    book_start: String(searchParameters.bookStart),
    book_end: String(searchParameters.bookEnd),
    page: String(page),
    per_page: String(perPage),
  })
  if (searchParameters.commentary !== null) {
    queryString.set('commentary', searchParameters.commentary)
  }
  if (book !== null) {
    queryString.set('book', String(book))
  }
  if (searchParameters.sortBy === 'verse') {
    queryString.set('sort_by', 'verse')
    queryString.set('sort_direction', searchParameters.sortDirection)
  }
  // An AI search needs the login cookie (locally the page and the API are on different addresses).
  const credentials = searchParameters.matchMode === 'ai' ? 'include' : 'same-origin'
  return readJson(await fetch(`${mlServiceUrl}/search-commentaries?${queryString}`, { signal, credentials }))
}

export async function fetchCommentaryContents(commentary: string, signal: AbortSignal): Promise<CommentaryContents> {
  const queryString = new URLSearchParams({ commentary })
  return readJson(await fetch(`${mlServiceUrl}/commentary-contents?${queryString}`, { signal }))
}

export async function fetchCommentaryChapter(
  commentary: string,
  book: number,
  chapter: number,
  signal: AbortSignal,
): Promise<CommentaryChapter> {
  const queryString = new URLSearchParams({ commentary, book: String(book), chapter: String(chapter) })
  return readJson(await fetch(`${mlServiceUrl}/commentary-chapter?${queryString}`, { signal }))
}

export async function fetchBibleContents(translation: string, signal: AbortSignal): Promise<BibleContents> {
  const queryString = new URLSearchParams({ translation })
  return readJson(await fetch(`${mlServiceUrl}/bible-contents?${queryString}`, { signal }))
}

// The logged-in member's unread messages (marked read by the server as it answers: the banner shows them once), and
// all of them for My messages (member_messages.py). Both start with today's appointments and scheduled tasks
// (day_notices.py), today being the day where the visitor is.
export async function fetchUnreadMessages(): Promise<MemberMessage[]> {
  return (await readJson<{ messages: MemberMessage[] }>(await fetch(`${mlServiceUrl}/messages/unread?timezone=${encodeURIComponent(ownTimeZone())}`, { credentials: 'include', cache: 'no-store' }))).messages
}

export async function fetchMessages(): Promise<MemberMessage[]> {
  return (await readJson<{ messages: MemberMessage[] }>(await fetch(`${mlServiceUrl}/messages?timezone=${encodeURIComponent(ownTimeZone())}`, { credentials: 'include', cache: 'no-store' }))).messages
}

// The YouVersion Bibles the reader offers (licensed to the site's app, not held here); empty without an App Key.
export async function fetchYouVersionBibles(signal: AbortSignal): Promise<ReaderTranslation[]> {
  const answer = await readJson<{ bibles: ReaderTranslation[] }>(await fetch(`${mlServiceUrl}/youversion-bibles`, { signal }))
  return answer.bibles
}

export async function fetchBibleChapter(
  translation: string,
  book: number,
  chapter: number,
  signal: AbortSignal,
): Promise<BibleChapter> {
  const queryString = new URLSearchParams({ translation, book: String(book), chapter: String(chapter) })
  return readJson(await fetch(`${mlServiceUrl}/bible-chapter?${queryString}`, { signal }))
}

export async function fetchDevotionals(): Promise<DevotionalInfo[]> {
  return readJson(await fetch(`${mlServiceUrl}/devotionals`))
}

// A search inside the Other books (GET /search-other-books).
export interface BookSearchOptions {
  query: string
  matchMode: 'all' | 'any' | 'phrase' | 'ai' | 'archive'
  // Empty for every book.
  book: string
  sortBy: '' | 'order'
  page: number
  perPage: number
}

export interface BookSearchResult {
  book: string
  book_name: string
  section: number
  section_title: string
  unit: number
  unit_title: string
  heading: string
  // An excerpt, with each word found wrapped in \u0001 and \u0002.
  text: string
}

export interface BookSearchResponse {
  query: string
  total: number
  page: number
  per_page: number
  book_counts: { book: string; name: string; count: number }[]
  results: BookSearchResult[]
}

// A song of the Christian music section (published ones only).
export interface MusicSong {
  id: string
  title: string
  author: string
  // The words as plain text: a line per line, a blank line between verses; '' when there are none.
  lyrics: string
  // The words with their formatting, from a PDF or Word document; null when they were typed.
  lyrics_html?: string | null
  // 'spotify': a Spotify item (no file), shown with Spotify's embedded player (spotify_embed); never in a playlist.
  kind: 'audio' | 'video' | 'spotify'
  media_type: string
  // A Spotify item's player address (https://open.spotify.com/embed/<kind>/<id>) and "kind/id"; null for a file.
  spotify_embed?: string | null
  spotify_link?: string | null
  // Changes when a file is replaced, so the addresses below ask for the new one.
  version: number
  // The words as a file (a PDF or a picture), shown below the typed words; null when there is none.
  words_kind: 'pdf' | 'image' | null
}

export interface MusicSearchResult {
  id: string
  title: string
  author: string
  kind: 'audio' | 'video' | 'spotify'
  // An excerpt of the words (or the title), each word found wrapped in \u0001 and \u0002.
  text: string
}

export interface MusicSearchResponse {
  query: string
  total: number
  page: number
  per_page: number
  results: MusicSearchResult[]
}

export async function fetchMusic(): Promise<MusicSong[]> {
  return readJson(await fetch(`${mlServiceUrl}/music`))
}

// Where the player gets a song's file (the server sends it in parts, so the player can skip about).
// The address of an audio book of an Other book or a commentary (2026-12-03), from the path the lists give.
export function audioBookAddress(path: string): string {
  return `${mlServiceUrl}${path}`
}

export function musicFileAddress(song: MusicSong): string {
  return `${mlServiceUrl}/music/${encodeURIComponent(song.id)}/file?v=${song.version}`
}

// A logged-in visitor's playlist: a name and its songs in the order they play (published songs only).
export interface Playlist {
  id: number
  name: string
  song_ids: string[]
  created_at: string
  updated_at: string
  // On Public lists (when the account may share).
  shared: boolean
  // Shared playlists only: who shared it (first name and last initial).
  owner?: string
}

// A shared playlist opened on Public lists: its published songs with their titles, in order.
export interface PublicPlaylist extends Playlist {
  songs: { id: string; title: string; author: string }[]
}

// Playlists. Each call needs a logged-in visitor (the session cookie says who).
export async function fetchPlaylists(signal?: AbortSignal): Promise<Playlist[]> {
  const response = await fetch(`${mlServiceUrl}/playlists`, { credentials: 'include', signal })
  return (await readJson<{ playlists: Playlist[] }>(response)).playlists
}

// Saves the songs as a playlist; a name the visitor already uses (in any case) replaces that playlist.
export async function savePlaylist(name: string, songIds: string[]): Promise<{ playlist: Playlist; replaced: boolean }> {
  const response = await fetch(`${mlServiceUrl}/playlists`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name, song_ids: songIds }),
  })
  return readJson(response)
}

export async function deletePlaylist(id: number): Promise<void> {
  await readJson(await fetch(`${mlServiceUrl}/playlists/${id}`, { method: 'DELETE', credentials: 'include' }))
}

// Share a playlist on Public lists, or stop (accounts an administrator allowed share_lists only).
export async function sharePlaylist(id: number, shared: boolean): Promise<Playlist> {
  const response = await fetch(`${mlServiceUrl}/playlists/${id}/shared`, {
    method: 'PUT',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ shared }),
  })
  return (await readJson<{ playlist: Playlist }>(response)).playlist
}

// Shared playlists (on Public lists): for anyone who can use the site.
export async function fetchPublicPlaylists(): Promise<Playlist[]> {
  return (await readJson<{ playlists: Playlist[] }>(await fetch(`${mlServiceUrl}/public-playlists`, { credentials: 'include' }))).playlists
}

export async function fetchPublicPlaylist(id: number): Promise<PublicPlaylist> {
  return (await readJson<{ playlist: PublicPlaylist }>(await fetch(`${mlServiceUrl}/public-playlists/${id}`, { credentials: 'include' }))).playlist
}

// Copy to my playlists (logged in).
export async function copyPublicPlaylist(id: number): Promise<Playlist> {
  const response = await fetch(`${mlServiceUrl}/public-playlists/${id}/copy`, { method: 'POST', credentials: 'include' })
  return (await readJson<{ playlist: Playlist }>(response)).playlist
}

// The address that opens a shared playlist on Public lists, to send to someone.
export function sharedPlaylistAddress(id: number): string {
  return `${window.location.origin}/public-lists?playlist=${id}`
}

// Where the page gets a song's words file (a PDF or a picture).
export function musicWordsAddress(song: MusicSong): string {
  return `${mlServiceUrl}/music/${encodeURIComponent(song.id)}/words?v=${song.version}`
}

// An AI search needs the login cookie (locally the page and the API are on different addresses).
function aiCredentials(matchMode: string): RequestCredentials {
  return matchMode === 'ai' ? 'include' : 'same-origin'
}

export async function searchMusic(
  options: { query: string; matchMode: 'all' | 'any' | 'phrase' | 'ai' | 'archive'; page: number; perPage: number },
  signal: AbortSignal,
): Promise<MusicSearchResponse> {
  const queryString = new URLSearchParams({
    query: options.query,
    match_mode: options.matchMode,
    page: String(options.page),
    per_page: String(options.perPage),
  })
  return readJson(await fetch(`${mlServiceUrl}/search-music?${queryString}`, { signal, credentials: aiCredentials(options.matchMode) }))
}

// collection 'devotionals' searches the devotionals (/search-devotionals, added 2026-12-04) the same way.
export async function searchOtherBooks(
  options: BookSearchOptions,
  signal: AbortSignal,
  collection: 'books' | 'devotionals' = 'books',
): Promise<BookSearchResponse> {
  const queryString = new URLSearchParams({
    query: options.query,
    match_mode: options.matchMode,
    page: String(options.page),
    per_page: String(options.perPage),
  })
  if (options.book !== '') {
    queryString.set(collection === 'devotionals' ? 'devotional' : 'book', options.book)
  }
  if (options.sortBy !== '') {
    queryString.set('sort_by', options.sortBy)
  }
  const path = collection === 'devotionals' ? 'search-devotionals' : 'search-other-books'
  return readJson(await fetch(`${mlServiceUrl}/${path}?${queryString}`, { signal, credentials: aiCredentials(options.matchMode) }))
}

// The search on the welcome page (GET /search-everything): a few hits of each kind, in groups.
export type SiteSearchKind = 'bible' | 'commentary' | 'devotional' | 'book' | 'music' | 'map' | 'faq'

export type SiteSearchResult =
  // A question of the FAQ, found in its words, the site owner's note or its stored answer.
  | { kind: 'faq'; id: number; group: string; question: string; text: string }
  | { kind: 'bible'; translation: string; book_number: number; chapter: number; verse: number; reference: string; text: string }
  | {
      kind: 'commentary'
      commentary_id: string
      commentary_name: string
      book_number: number
      chapter: number
      verse: number
      reference: string
      text: string
    }
  | ({ kind: 'devotional' | 'book' } & BookSearchResult)
  // A song of the Christian music: its id, title and author, and an excerpt of its words.
  | { kind: 'music'; id: string; title: string; author: string; text: string }
  // A map: its id, title and verses, and an excerpt of its description.
  | { kind: 'map'; id: string; title: string; verses_text: string; text: string }

export interface SiteSearchGroup {
  kind: SiteSearchKind
  total: number
  page: number
  per_page: number
  // The Bible searched, and the words to show in bold in its verses (the other kinds come with excerpts).
  translation?: string
  terms?: string[]
  results: SiteSearchResult[]
}

export async function searchEverything(
  options: { query: string; matchMode: 'all' | 'any' | 'phrase' | 'ai' | 'archive'; kind?: SiteSearchKind; page: number; perPage: number },
  signal: AbortSignal,
): Promise<{ query: string; groups: SiteSearchGroup[]; bible_unavailable?: boolean }> {
  const queryString = new URLSearchParams({
    query: options.query,
    match_mode: options.matchMode,
    page: String(options.page),
    per_page: String(options.perPage),
  })
  if (options.kind) {
    queryString.set('kind', options.kind)
  }
  const found: { query: string; groups: SiteSearchGroup[]; bible_unavailable?: boolean } = await readJson(
    await fetch(`${mlServiceUrl}/search-everything?${queryString}`, { signal, credentials: aiCredentials(options.matchMode) }),
  )
  // Each hit says what kind it is, so it can be drawn and opened without looking at its group.
  return {
    ...found,
    groups: found.groups.map((group) => ({
      ...group,
      results: group.results.map((result) => ({ ...result, kind: group.kind }) as SiteSearchResult),
    })),
  }
}

// The Other books: read a chapter at a time, through the same contents and unit calls as a devotional.
export async function fetchOtherBooks(): Promise<DevotionalInfo[]> {
  return readJson(await fetch(`${mlServiceUrl}/other-books`))
}

export async function fetchDevotionalContents(devotional: string, signal: AbortSignal): Promise<DevotionalContents> {
  const queryString = new URLSearchParams({ devotional })
  return readJson(await fetch(`${mlServiceUrl}/devotional-contents?${queryString}`, { signal }))
}

export async function fetchDevotionalUnit(
  devotional: string,
  section: number,
  unit: number,
  signal: AbortSignal,
): Promise<DevotionalUnit> {
  const queryString = new URLSearchParams({ devotional, section: String(section), unit: String(unit) })
  return readJson(await fetch(`${mlServiceUrl}/devotional-unit?${queryString}`, { signal }))
}

export async function fetchSiteSettings(): Promise<SiteSettings> {
  const brand = siteBrand()
  const query = brand ? `?${new URLSearchParams({ site: brand })}` : ''
  return readJson(await fetch(`${mlServiceUrl}/site-settings${query}`))
}

// A formatted text's pictures (/library-image/<name> on the ML service) with the service's full address. With
// linksInNewTab its links open in a new tab, so the reading stays open (a song on Spotify or on this site): only
// the devotionals, the commentaries and the songs' words ask for it (2026-12-10, the owner's rule: an opt-in, never
// the default). Links to a verse in the reader are turned into reference buttons by FormattedText and open in place.
export function formattedHtmlForPage(html: string, linksInNewTab = false): string {
  const withPictures = html.replaceAll('src="/library-image/', `src="${mlServiceUrl}/library-image/`)
  if (!linksInNewTab) {
    return withPictures
  }
  return withPictures.replace(/<a href="(https?:\/\/[^"]*)"(?: rel="[^"]*")?>/g, (_link, address: string) =>
    `<a href="${address}" target="_blank" rel="noopener noreferrer">`,
  )
}

// The picture of one page of a PDF kept with "Preserve original pages".
export function libraryPageAddress(document: string, page: number): string {
  return `${mlServiceUrl}/library-page/${document}/${page}.webp`
}

// The full address of an icon uploaded on the Site settings screen (header_icon or tab_icon).
export function siteIconAddress(path: string): string {
  return `${mlServiceUrl}${path}`
}

// The contact form needs the public reCAPTCHA key (empty when the site has none set up).
export async function fetchContactSettings(): Promise<{ recaptcha_site_key: string }> {
  return readJson(await fetch(`${mlServiceUrl}/contact-settings`))
}

export interface ContactMessage {
  name: string
  email: string
  phone: string
  // The message as Quill writes it: a little HTML, which the server cleans.
  message: string
  recaptcha_token: string
  // "Send me a copy", for a logged-in member (the login cookie says whose address it goes to).
  send_copy: boolean
}

// Answers whether the copy went.
export async function sendContactMessage(message: ContactMessage): Promise<{ copied: boolean }> {
  return readJson(
    await fetch(`${mlServiceUrl}/contact`, {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(message),
    }),
  )
}

// Accounts. The browser keeps the session in a cookie that scripts cannot read; "include" sends it
// when the page and the service are on different addresses (as they are on a developer's machine).
async function accountRequest(path: string, method: 'GET' | 'POST' | 'PUT', body?: object): Promise<AccountUser | null> {
  const response = await fetch(`${mlServiceUrl}/account/${path}`, {
    method,
    credentials: 'include',
    headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  })
  return (await readJson<{ user: AccountUser | null }>(response)).user
}

// While "Login required" is on: the administrator's address for asking for an account ('' when there is none).
export async function fetchAccountRequestAddress(): Promise<string> {
  const response = await fetch(`${mlServiceUrl}/account/request-address`, { credentials: 'include' })
  return (await readJson<{ email: string }>(response)).email
}

export function fetchCurrentUser(): Promise<AccountUser | null> {
  return accountRequest('me', 'GET')
}

export function registerAccount(account: NewAccount) {
  return accountRequest('register', 'POST', {
    email: account.email,
    password: account.password,
    password_confirmation: account.passwordConfirmation,
    first_name: account.firstName,
    last_name: account.lastName,
    username: account.username ?? '',
    phone: account.phone,
    phone_is_cell: account.phoneIsCell,
    send_via_email: account.sendViaEmail,
    send_via_sms: account.sendViaSms,
    send_multimedia: account.sendMultimedia,
    verse_a_day: account.verseADay,
    verse_time: account.verseTime,
    verse_book_start: account.verseBookStart,
    verse_book_end: account.verseBookEnd,
    verse_bible: account.verseBible ?? '',
    timezone: account.timezone,
  })
}

// Verse of the day and Devotional of the day (DayCardPage.tsx): a new picture each time, inline as a data:
// address. The devotional is today's reading in the visitor's own date, the evening one from 5 pm.
export interface DayCard {
  words: string
  caption: string
  image: string
  verse?: { translation: string; book: number; chapter: number; verse: number; end_verse?: number | null }
  // A YouVersion Bible's copyright line (drawn on the card too); '' for the site's own Bibles.
  copyright?: string
  reading?: { devotional: string; name: string; section: number; unit: number; title: string; heading: string }
}

// bible: the Verse of the day in that Bible (the site's or a YouVersion one; '' the verse a day's own, the BSB).
export async function fetchDayCard(kind: 'verse' | 'devotional', signal: AbortSignal, bible = ''): Promise<DayCard> {
  let query = kind === 'verse' && bible ? `?bible=${encodeURIComponent(bible)}` : ''
  if (kind === 'devotional') {
    const now = new Date()
    const day = [now.getFullYear(), String(now.getMonth() + 1).padStart(2, '0'), String(now.getDate()).padStart(2, '0')].join('-')
    query = `?day=${day}&hour=${now.getHours()}`
  }
  const response = await fetch(`${mlServiceUrl}/day-card/${kind}${query}`, { signal })
  return readJson<DayCard>(response)
}

// "Download Card" under a search result (DownloadCardButton.tsx): that verse's card, in a Bible stored here.
export async function fetchVerseCard(verse: { translation: string; book: number; chapter: number; verse: number }): Promise<DayCard> {
  const parameters = new URLSearchParams({
    translation: verse.translation,
    book: String(verse.book),
    chapter: String(verse.chapter),
    verse: String(verse.verse),
  })
  return readJson<DayCard>(await fetch(`${mlServiceUrl}/day-card/verse?${parameters}`))
}

// Make your own verse card (CustomCardMaker.tsx, on the Verse of the day page; custom_cards.py on the server).
export interface CardBackground {
  id: string
  title: string
  // The thumbnail's address on the ML service, or null for the plain blue background.
  thumbnail: string | null
}

export interface CardVerse extends Partial<CardStyle> {
  translation: string
  book: number
  chapter: number
  verse: number
  // The last verse of a range in the same chapter (added 2026-12-04); null or left out for one verse.
  end_verse?: number | null
  // How the words are lined up ('center', the start, 'left' or 'right').
  align?: string
  // The card's shape ('portrait', the start, or 'landscape'; the owner's request, 2026-12-22).
  orientation?: CardOrientation
  // Where the words stand on the card ('middle' to start; the owner's request, 2026-12-22).
  position?: CardPosition
  // "Retain verse" (the owner's request, 2026-12-23): where the member's own message stands when the card keeps the
  // verse too; null for the message (or the verse) alone.
  message_place?: MessagePlace | null
}

export type MessagePlace = 'above' | 'below'
export type CardOrientation = 'portrait' | 'landscape'
export type CardPosition = 'top' | 'middle' | 'bottom'

export async function fetchCardBackgrounds(): Promise<CardBackground[]> {
  return (await readJson<{ backgrounds: CardBackground[] }>(await fetch(`${mlServiceUrl}/card-backgrounds`))).backgrounds
}

export function cardBackgroundAddress(path: string): string {
  return `${mlServiceUrl}${path}`
}

// The logged-in member's own pictures for the background of their cards (card_pictures.py), newest first; only they
// ever see them.
export async function fetchCardPictures(): Promise<CardBackground[]> {
  const response = await fetch(`${mlServiceUrl}/card-pictures`, { credentials: 'include' })
  return (await readJson<{ pictures: CardBackground[] }>(response)).pictures
}

export async function saveCardPicture(picture: Blob): Promise<CardBackground> {
  const response = await fetch(`${mlServiceUrl}/card-pictures`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': picture.type },
    body: picture,
  })
  return (await readJson<{ picture: CardBackground }>(response)).picture
}

// Answers the pictures left.
export async function removeCardPicture(id: string): Promise<CardBackground[]> {
  const response = await fetch(`${mlServiceUrl}/card-pictures/${id}`, { method: 'DELETE', credentials: 'include' })
  return (await readJson<{ pictures: CardBackground[] }>(response)).pictures
}

// message: the visitor's own message ("Add my own message"), as HTML from the editor; its words take the place of
// the verse's on the card (cleaned on the server). It is sent in the body, as it can be too long for an address.
// The login cookie goes with it because a member's own picture is drawn for that member only.
export async function fetchCustomCard(
  verse: CardVerse,
  background: string,
  signal: AbortSignal,
  message?: string,
): Promise<DayCard> {
  const response = await fetch(`${mlServiceUrl}/day-card/custom`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...verse, background, message: message ?? null }),
    signal,
  })
  return readJson<DayCard>(response)
}

export async function fetchCardRecipients(): Promise<{ id: number; name: string }[]> {
  const response = await fetch(`${mlServiceUrl}/card-recipients`, { credentials: 'include' })
  return (await readJson<{ recipients: { id: number; name: string }[] }>(response)).recipients
}

// The card to send: one drawn from a verse and background (cardId: the saved card being edited, which it then
// replaces; message: the member's own message in place of the verse's words), or one of the member's saved cards as
// it was kept (sendsVideo: the video made of it, in place of the picture).
export type CardToSend =
  | { verse: CardVerse; background: string; cardId?: number; message?: string }
  | { savedCardId: number; sendsVideo?: boolean }

// sendAt: when to send it, or null for now. sendCopy: a copy goes to the sender (copied says whether it did). The answer's scheduled says when a later card goes, in words.
export async function sendCustomCard(
  card: CardToSend,
  to: { recipientId: number } | { email: string },
  sendAt: Date | null = null,
  sendCopy = false,
): Promise<{ sent_to: string; ways: string[]; scheduled?: string; copied?: boolean; card: SavedCard | null }> {
  const response = await fetch(`${mlServiceUrl}/day-card/send`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      ...('savedCardId' in card
        ? { saved_card_id: card.savedCardId, send_video: card.sendsVideo ?? false }
        : { ...card.verse, background: card.background, card_id: card.cardId ?? null, message: card.message ?? null }),
      ...('recipientId' in to ? { recipient_id: to.recipientId } : { email: to.email }),
      ...(sendAt ? { send_at: sendAt.toISOString(), timezone: ownTimeZone() } : {}),
      send_copy: sendCopy,
    }),
  })
  return readJson(response)
}

// The cards the member chose to send later (scheduled_cards.py), and those that went or failed in the last week.
export interface ScheduledCard {
  id: number
  to: string
  when: string
  title: string
  thumbnail: string
  state: 'waiting' | 'sent' | 'failed'
  sent_by: string | null
  problem: string | null
  // It goes (or went) as the card's video, not its picture.
  is_video: boolean
}

// A card that a scheduled message of one of the member's groups or teams will carry (group_cards.py). Only shown: it is
// changed on the group's page of the admin site.
export interface ScheduledGroupCard {
  id: number
  group: string
  to_one_member: boolean
  subject: string
  title: string
  when: string
  // How often it goes, in words; null when it goes once.
  repeats: string | null
  is_video: boolean
  // null for a verse card, whose verse is chosen when it goes.
  thumbnail: string | null
}

export async function fetchScheduledCards(): Promise<{ cards: ScheduledCard[]; group_cards: ScheduledGroupCard[] }> {
  const response = await fetch(`${mlServiceUrl}/scheduled-cards`, { credentials: 'include' })
  return readJson(response)
}

// Cancels a waiting card, or takes one that went or failed off the list. Answers the list.
export async function cancelScheduledCard(id: number): Promise<ScheduledCard[]> {
  const response = await fetch(`${mlServiceUrl}/scheduled-cards/${id}`, { method: 'DELETE', credentials: 'include' })
  return (await readJson<{ cards: ScheduledCard[] }>(response)).cards
}

// My cards (saved_cards.py): every card a logged-in member downloads or sends is kept there.
export interface SavedCard extends CardVerse {
  id: number
  background: string
  reference: string
  caption: string
  words: string
  // The member's own message as cleaned HTML (the card's words are its text), or null for the verse's own words.
  message_html: string | null
  // Addresses on the ML service, served to the member's own session only.
  image: string
  thumbnail: string
  created_at: string
}

export function savedCardAddress(path: string): string {
  return `${mlServiceUrl}${path}`
}

export async function saveCustomCard(
  verse: CardVerse,
  background: string,
  cardId?: number,
  message?: string,
  // "Save a Copy": a new card, the others left as they are.
  asCopy = false,
): Promise<SavedCard> {
  const response = await fetch(`${mlServiceUrl}/saved-cards`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...verse, background, card_id: cardId ?? null, message: message ?? null, as_copy: asCopy }),
  })
  return (await readJson<{ card: SavedCard }>(response)).card
}

// One of the member's own scheduled tasks (scheduled_tasks.member_tasks): the task, its date, whether it is
// confirmed, who set it, the task's description and the note for them (HTML cleaned on the server).
export interface MemberScheduledTask {
  id: number
  task_name: string
  on_date: string
  confirmed: boolean
  owner_name: string
  description_html: string
  note_html: string
  // "planning_center" for an item the member imported from Planning Center (planning_center_schedule.py): it has
  // no Edit or Remove here, as it belongs to Planning Center. Absent for the tasks an administrator gave.
  source?: 'planning_center'
  // Where its sign-up stands in Planning Center (planning_center_signups.describe), when its task stands for a
  // Planning Center team position: "On the Planning Center plan", "Waiting for Planning Center to have a plan on
  // that date" and the like. Absent or null otherwise. Not shown on My schedule since 2026-12-25 (the owner's request).
  planning_center?: string | null
  // The shown name of the task's group or team ('' for a task with no group; for a Planning Center item its site
  // team, else "Planning Center"). My schedule puts each group's tasks under its own heading.
  group?: string
  // The Planning Center plan whose songs the member may open with Songs (team_songs.song_plans; the owner's request,
  // 2026-12-21): only on an item of a team with Can View Songs, for a member who may view songs. Absent or null
  // otherwise.
  songs_plan_id?: string | null
}

// For a group or team leader (led_schedule.led_days): each coming date on which something is scheduled in a group
// they lead, with every task of the group falling on that date and who is on it. "open" is how many more people
// the task expects that day; names (and account ids) only: a click on a name fetches their details.
export interface LedTask {
  id: number
  name: string
  people: { id: number; name: string; confirmed: boolean }[]
  expected: number
  open: number
}

export interface LedDay {
  on_date: string
  groups: { id: number; name: string; tasks: LedTask[] }[]
}

// What a leader sees on clicking a name in their groups' section of My schedule (led_schedule.person_details): only
// for someone on a task of a group they lead, on that date.
export interface LedPerson {
  id: number
  name: string
  email: string
  phone: string
  note_html: string
  has_picture: boolean
}

function ledPersonQuery(taskId: number, onDate: string): string {
  return new URLSearchParams({ task_id: String(taskId), on_date: onDate }).toString()
}

export async function fetchLedPerson(personId: number, taskId: number, onDate: string): Promise<LedPerson> {
  const response = await fetch(
    `${mlServiceUrl}/scheduled-tasks/led-people/${personId}?${ledPersonQuery(taskId, onDate)}`,
    { credentials: 'include', cache: 'no-store' },
  )
  return readJson<LedPerson>(response)
}

// The person's picture (the Planning Center photo, else their head shot), for an <img>; sent with the login cookie.
export function ledPersonPictureAddress(personId: number, taskId: number, onDate: string): string {
  return `${mlServiceUrl}/scheduled-tasks/led-people/${personId}/picture?${ledPersonQuery(taskId, onDate)}`
}

// A group or team the member is in or leads (groups_and_teams.list_groups); only its leader may open it.
export interface GroupOrTeam {
  id: number
  name: string
  kind: 'group' | 'team'
  is_leader: boolean
}

// A member of a group, as its leader sees them (groups_and_teams.list_members). id is their place in the group.
// birthday and anniversary are a month and a day ("March 4"), never the year; empty when not known. picture is the
// small picture as a data: address, and has_photo whether a full one may be opened.
export interface GroupOrTeamMember {
  id: number
  name: string
  email: string
  phone: string
  birthday: string
  anniversary: string
  picture: string | null
  has_photo: boolean
}

export async function fetchMyGroupsAndTeams(): Promise<GroupOrTeam[]> {
  const response = await fetch(`${mlServiceUrl}/my-groups-and-teams`, { credentials: 'include', cache: 'no-store' })
  return (await readJson<{ groups: GroupOrTeam[] }>(response)).groups
}

// Only the group's leader gets an answer; anyone else is told the group was not found.
export async function fetchMyGroupMembers(groupId: number): Promise<GroupOrTeamMember[]> {
  const response = await fetch(`${mlServiceUrl}/my-groups-and-teams/${groupId}/members`, {
    credentials: 'include',
    cache: 'no-store',
  })
  return (await readJson<{ members: GroupOrTeamMember[] }>(response)).members
}

// The member's full picture, for an <img>; sent with the login cookie.
export function myGroupMemberPictureAddress(groupId: number, memberId: number): string {
  return `${mlServiceUrl}/my-groups-and-teams/${groupId}/members/${memberId}/picture`
}

// An open Planning Center People workflow card assigned to the member (planning_center_workflows.member_cards),
// copied in by the Planning Center sync and shown read only on My schedule. address opens the workflow in
// Planning Center, where the card is worked.
export interface MemberWorkflowCard {
  id: number
  workflow_name: string
  step_name: string
  person_name: string
  due: string
  overdue: boolean
  snoozed: boolean
  address: string
}

// Import schedules on My schedule: copies the member's coming Planning Center schedule into My schedule, skipping items
// already there, and removing coming ones Planning Center no longer lists. Answers how many were added, skipped
// (already there), left out (declined) and removed, and the tasks again.
export async function importPlanningCenterSchedule(): Promise<{
  added: number
  skipped: number
  declined: number
  // Coming items imported before that Planning Center no longer lists, taken off My schedule.
  removed: number
  upcoming: MemberScheduledTask[]
  past: MemberScheduledTask[]
  workflow_cards?: MemberWorkflowCard[]
  led_days?: LedDay[]
}> {
  const response = await fetch(`${mlServiceUrl}/scheduled-tasks/mine/planning-center`, { method: 'POST', credentials: 'include' })
  return readJson(response)
}

export async function fetchMyScheduledTasks(): Promise<{
  upcoming: MemberScheduledTask[]
  past: MemberScheduledTask[]
  workflow_cards?: MemberWorkflowCard[]
  led_days?: LedDay[]
}> {
  const response = await fetch(`${mlServiceUrl}/scheduled-tasks/mine`, { credentials: 'include' })
  return readJson<{ upcoming: MemberScheduledTask[]; past: MemberScheduledTask[]; workflow_cards?: MemberWorkflowCard[]; led_days?: LedDay[] }>(response)
}

// A task a member of a group may ask for, with its free dates in the next two months (member_task_requests.offered).
export interface OfferedTask {
  id: number
  name: string
  // The shown name of the task's group, "Musicians (Sunday Worship Service)".
  group?: string
  dates: { value: string; label: string }[]
}

// The offered tasks and the names of the member's groups (the page names them when nothing is offered).
export async function fetchOfferedTasks(): Promise<{ tasks: OfferedTask[]; groups: string[] }> {
  const response = await fetch(`${mlServiceUrl}/scheduled-tasks/offered`, { credentials: 'include' })
  return readJson<{ tasks: OfferedTask[]; groups: string[] }>(response)
}

// Asks for a task on a date, with an optional note (added unconfirmed; the group leader is emailed, with the note).
// Answers the member's tasks again.
export async function requestScheduledTask(taskId: number, onDate: string, note = ''): Promise<{ upcoming: MemberScheduledTask[]; past: MemberScheduledTask[] }> {
  const response = await fetch(`${mlServiceUrl}/scheduled-tasks/mine`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ task_id: taskId, on_date: onDate, note: note.trim() ? { text: note } : null }),
  })
  return readJson<{ upcoming: MemberScheduledTask[]; past: MemberScheduledTask[] }>(response)
}

// Saves the member's note on one of their own coming tasks (HTML from the editor; nothing else changes, nobody is
// told). Answers the member's tasks again.
export async function saveMyTaskNote(id: number, html: string): Promise<{ upcoming: MemberScheduledTask[]; past: MemberScheduledTask[] }> {
  const response = await fetch(`${mlServiceUrl}/scheduled-tasks/mine/${id}`, {
    method: 'PATCH',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ note: { html } }),
  })
  return readJson<{ upcoming: MemberScheduledTask[]; past: MemberScheduledTask[] }>(response)
}

// Takes the member off one of their coming tasks (the group leader is emailed). Answers the member's tasks again.
export async function withdrawScheduledTask(id: number): Promise<{ upcoming: MemberScheduledTask[]; past: MemberScheduledTask[] }> {
  const response = await fetch(`${mlServiceUrl}/scheduled-tasks/mine/${id}`, { method: 'DELETE', credentials: 'include' })
  return readJson<{ upcoming: MemberScheduledTask[]; past: MemberScheduledTask[] }>(response)
}

// Takes the member off one of their coming items imported from Planning Center: off the plan in Planning Center and
// off My schedule (the leader of a site team tied to it is emailed). Answers the member's tasks again.
export async function withdrawPlanningCenterItem(id: number): Promise<{ upcoming: MemberScheduledTask[]; past: MemberScheduledTask[] }> {
  const response = await fetch(`${mlServiceUrl}/scheduled-tasks/mine/planning-center/${id}`, { method: 'DELETE', credentials: 'include' })
  return readJson<{ upcoming: MemberScheduledTask[]; past: MemberScheduledTask[] }>(response)
}

export async function fetchSavedCards(): Promise<SavedCard[]> {
  const response = await fetch(`${mlServiceUrl}/saved-cards`, { credentials: 'include' })
  return (await readJson<{ cards: SavedCard[] }>(response)).cards
}

export async function deleteSavedCard(id: number): Promise<void> {
  await readJson(await fetch(`${mlServiceUrl}/saved-cards/${id}`, { method: 'DELETE', credentials: 'include' }))
}

// A saved card's picture as a file to save (fetched with the login cookie, so it works across the ports locally).
export async function savedCardPicture(card: SavedCard): Promise<Blob> {
  const response = await fetch(savedCardAddress(card.image), { credentials: 'include' })
  if (!response.ok) {
    throw new Error('The card could not be downloaded.')
  }
  return response.blob()
}

// The verse a day (logged-in members): null when the member does not get it.
export async function fetchVerseSubscription(signal: AbortSignal): Promise<VerseSubscription | null> {
  const response = await fetch(`${mlServiceUrl}/verse-subscription`, { credentials: 'include', signal })
  return (await readJson<{ subscription: VerseSubscription | null }>(response)).subscription
}

export async function saveVerseSubscription(
  sendTime: string,
  timezone: string,
  bookStart: number,
  bookEnd: number,
  bible = '',
): Promise<VerseSubscription> {
  const response = await fetch(`${mlServiceUrl}/verse-subscription`, {
    method: 'PUT',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ send_time: sendTime, timezone, book_start: bookStart, book_end: bookEnd, bible }),
  })
  return (await readJson<{ subscription: VerseSubscription }>(response)).subscription
}

export async function deleteVerseSubscription(): Promise<void> {
  await readJson(await fetch(`${mlServiceUrl}/verse-subscription`, { method: 'DELETE', credentials: 'include' }))
}

// Changes the logged-in member's phone number and how their messages reach them: Send via Email, Send via SMS
// (the My account page).
export async function savePhone(
  phone: string,
  phoneIsCell: boolean,
  sendViaEmail: boolean,
  sendViaSms: boolean,
  sendMultimedia: boolean,
): Promise<AccountUser> {
  const user = await accountRequest('phone', 'PUT', {
    phone,
    phone_is_cell: phoneIsCell,
    send_via_email: sendViaEmail,
    send_via_sms: sendViaSms,
    send_multimedia: sendMultimedia,
  })
  if (!user) {
    throw new Error('Please log in again.')
  }
  return user
}

// The member's birthday, anniversary and address, for an account not connected to Planning Center (a connected
// account's come from Planning Center and are only shown). Dates as YYYY-MM-DD, "" for none.
export async function saveDetails(birthday: string, anniversary: string, address: PostalAddress): Promise<AccountUser> {
  const user = await accountRequest('details', 'PUT', { birthday, anniversary, address })
  if (!user) {
    throw new Error('Please log in again.')
  }
  return user
}

// Two-step login (2026-12-01): the ways a login link can be sent to this account (masked addresses).
export interface TwoStepWay {
  way: 'email' | 'sms'
  to: string
}

// A right password logs the visitor in (user), or, with two-step login on, answers twoStep: the page then asks
// how to send the link, and nothing is logged in until it is confirmed.
export async function logIn(
  email: string,
  password: string,
): Promise<{ user: AccountUser | null; twoStep: { ways: TwoStepWay[]; minutes: number } | null }> {
  const response = await fetch(`${mlServiceUrl}/account/login`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email, password }),
  })
  const answer = await readJson<{ user: AccountUser | null; two_step?: { ways: TwoStepWay[]; minutes: number } }>(response)
  return { user: answer.user, twoStep: answer.two_step ?? null }
}

// Log in with Planning Center (planning_center_login.py): the API address that sends the browser to Planning Center.
export function planningCenterStartAddress(purpose: 'login' | 'connect'): string {
  return `${mlServiceUrl}/account/planning-center/start?purpose=${purpose}`
}

// A Planning Center sign-in waiting for its two-step link in this browser: how the link can be sent.
export async function fetchPlanningCenterTwoStep(): Promise<{ ways: TwoStepWay[]; minutes: number }> {
  const response = await fetch(`${mlServiceUrl}/account/planning-center/two-step`, { credentials: 'include', cache: 'no-store' })
  return readJson<{ ways: TwoStepWay[]; minutes: number }>(response)
}

// Disconnects the logged-in account from Planning Center.
export async function disconnectPlanningCenter(): Promise<AccountUser> {
  const response = await fetch(`${mlServiceUrl}/account/planning-center`, { method: 'DELETE', credentials: 'include' })
  return (await readJson<{ user: AccountUser }>(response)).user
}

// Sends the link of the login waiting in this browser; answers where it went (masked).
export async function sendTwoStepLink(way: 'email' | 'sms', remember: boolean): Promise<string> {
  const response = await fetch(`${mlServiceUrl}/account/two-step/send`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ way, remember }),
  })
  return (await readJson<{ to: string }>(response)).to
}

// Asked every few seconds while waiting: the user once the link has been confirmed, else null.
// Never from the browser's cache (an earlier "expired" answer must not be reused for a new login).
export async function twoStepStatus(): Promise<AccountUser | null> {
  const response = await fetch(`${mlServiceUrl}/account/two-step/status`, { credentials: 'include', cache: 'no-store' })
  return (await readJson<{ user: AccountUser | null }>(response)).user
}

// "Yes, log me in" on the page the link opens (it logs in the waiting browser, not this one).
// Answers the user when this is the browser that was waiting (it is then logged in at once), else null.
export async function confirmTwoStep(token: string): Promise<AccountUser | null> {
  const response = await fetch(`${mlServiceUrl}/account/two-step/confirm`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ token }),
  })
  return (await readJson<{ confirmed: boolean; user?: AccountUser | null }>(response)).user ?? null
}

// The optional username on My account ("" removes it).
export async function setUsername(username: string): Promise<AccountUser> {
  const user = await accountRequest('username', 'PUT', { username })
  if (!user) {
    throw new Error('Please log in again.')
  }
  return user
}

// Default version on My account: the Bible the site's Bible lists start on ('' for the site's own, the BSB).
export async function setDefaultBible(bible: string): Promise<AccountUser> {
  const user = await accountRequest('default-bible', 'PUT', { bible })
  if (!user) {
    throw new Error('Please log in again.')
  }
  return user
}

// The "Share my FAQ questions" checkbox on My account (accounts with open_ai_queries).
export async function setShareFaqQuestions(share: boolean): Promise<AccountUser> {
  const user = await accountRequest('share-faq-questions', 'PUT', { share })
  if (!user) {
    throw new Error('Please log in again.')
  }
  return user
}

// The Encryption password on My account (EncryptionPasswordSection.tsx): the form PDFs emailed to the member are
// encrypted with it. Both empty remove it.
export async function setEncryptionPassword(password: string, passwordConfirmation: string): Promise<AccountUser> {
  const user = await accountRequest('encryption-password', 'PUT', { password, password_confirmation: passwordConfirmation })
  if (!user) {
    throw new Error('Please log in again.')
  }
  return user
}

// The "Two-step login" checkbox on My account.
export async function setTwoStep(enabled: boolean): Promise<AccountUser> {
  const user = await accountRequest('two-step', 'PUT', { enabled })
  if (!user) {
    throw new Error('Please log in again.')
  }
  return user
}

// The member's head shot (My account): the full address of the picture, shown only to them.
export function headShotAddress(path: string): string {
  return `${mlServiceUrl}${path}`
}

// A new head shot: the picture, already made small by the page (headShotPicture in HeadShotSection.tsx).
export async function saveHeadShot(picture: Blob): Promise<AccountUser> {
  const response = await fetch(`${mlServiceUrl}/account/head-shot`, {
    method: 'PUT',
    credentials: 'include',
    headers: { 'Content-Type': picture.type || 'application/octet-stream' },
    body: picture,
  })
  const user = (await readJson<{ user: AccountUser | null }>(response)).user
  if (!user) {
    throw new Error('Please log in again.')
  }
  return user
}

export async function removeHeadShot(): Promise<AccountUser> {
  const response = await fetch(`${mlServiceUrl}/account/head-shot`, { method: 'DELETE', credentials: 'include' })
  const user = (await readJson<{ user: AccountUser | null }>(response)).user
  if (!user) {
    throw new Error('Please log in again.')
  }
  return user
}

export async function logOut(): Promise<void> {
  await accountRequest('logout', 'POST', {})
}

// Confirming an address, and choosing a new password after forgetting one. Both use a link we emailed.
async function accountAction(path: string, body?: object): Promise<void> {
  await readJson(
    await fetch(`${mlServiceUrl}/account/${path}`, {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body ?? {}),
    }),
  )
}

export function verifyEmail(token: string) {
  return accountAction('verify', { token })
}

// An account that logs in with its phone: the code texted to it, and another code (not more than one a minute).
export function confirmPhone(code: string) {
  return accountRequest('confirm-phone', 'POST', { code })
}

export function resendPhoneCode() {
  return accountAction('resend-phone-code')
}

export function resendVerification() {
  return accountAction('resend-verification')
}

export function forgotPassword(email: string) {
  return accountAction('forgot-password', { email })
}

// The logged-in member changes their password on the My account page; other devices are logged out.
export function changePassword(currentPassword: string, password: string, passwordConfirmation: string) {
  return accountAction('password', {
    current_password: currentPassword,
    password,
    password_confirmation: passwordConfirmation,
  })
}

// The logged-in member closes their own account (My account): it can no longer log in or get emails; nothing is
// deleted. Every device is logged out.
export function closeAccount(password: string) {
  return accountAction('close', { password })
}

export function resetPassword(token: string, password: string, passwordConfirmation: string) {
  return accountAction('reset-password', { token, password, password_confirmation: passwordConfirmation })
}

// Notes. Both calls need a logged-in visitor (the session cookie says who).
export async function fetchNotes(subject: NoteSubject, signal: AbortSignal): Promise<Note[]> {
  const queryString = new URLSearchParams()
  for (const [name, value] of Object.entries(subject)) {
    queryString.set(name, String(value))
  }
  const response = await fetch(`${mlServiceUrl}/notes?${queryString}`, { credentials: 'include', signal })
  return (await readJson<{ notes: Note[] }>(response)).notes
}

export async function saveNote(subject: NoteSubject, body: string): Promise<Note> {
  const response = await fetch(`${mlServiceUrl}/notes`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...subject, body }),
  })
  return (await readJson<{ note: Note }>(response)).note
}

// One page of the visitor's notes (newest first) for the My notes page, kept to one kind and to the notes
// that have every word of the search.
export async function fetchNotePage(
  options: { query: string; itemType: string; page: number; perPage: number },
  signal: AbortSignal,
): Promise<NotePage> {
  const queryString = new URLSearchParams({ page: String(options.page), per_page: String(options.perPage) })
  if (options.query.trim() !== '') {
    queryString.set('query', options.query.trim())
  }
  if (options.itemType !== 'all') {
    queryString.set('item_type', options.itemType)
  }
  const response = await fetch(`${mlServiceUrl}/notes?${queryString}`, { credentials: 'include', signal })
  return readJson<NotePage>(response)
}

export async function updateNote(id: number, body: string): Promise<Note> {
  const response = await fetch(`${mlServiceUrl}/notes/${id}`, {
    method: 'PUT',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ body }),
  })
  return (await readJson<{ note: Note }>(response)).note
}

export async function deleteNote(id: number): Promise<void> {
  await readJson(await fetch(`${mlServiceUrl}/notes/${id}`, { method: 'DELETE', credentials: 'include' }))
}

// Conversations and the Prayer Wall. Anyone may read; writing needs a logged-in visitor whose account an
// administrator allowed them (use_conversations).
// One page of every member's posts on one board, newest first; query keeps those with every word, mine the visitor's own.
export async function fetchConversationPage(
  options: { board: ConversationBoard; query: string; onlyMine: boolean; page: number; perPage: number },
  signal: AbortSignal,
): Promise<ConversationPage> {
  const queryString = new URLSearchParams({ board: options.board, page: String(options.page), per_page: String(options.perPage) })
  if (options.query.trim() !== '') {
    queryString.set('query', options.query.trim())
  }
  if (options.onlyMine) {
    queryString.set('mine', 'true')
  }
  const response = await fetch(`${mlServiceUrl}/conversations?${queryString}`, { credentials: 'include', signal })
  return readJson<ConversationPage>(response)
}

// Adds a post to a board (no id) or changes one of the visitor's own (a post stays on its board). The Prayer Wall
// choices apply only there, and "email me replies" only on Conversations.
export async function saveConversationPost(
  id: number | null,
  title: string,
  body: string,
  board: ConversationBoard = 'conversations',
  options: PostOptions = { isAnonymous: false, isPrivate: false, emailToPrayerList: false, emailReplies: false },
): Promise<ConversationPost> {
  const response = await fetch(`${mlServiceUrl}/conversations${id === null ? '' : `/${id}`}`, {
    method: id === null ? 'POST' : 'PUT',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      title,
      body,
      board,
      is_anonymous: options.isAnonymous,
      is_private: options.isPrivate,
      email_to_prayer_list: options.emailToPrayerList,
      email_replies: options.emailReplies,
      share_with: options.shareWith ?? null,
      share_group_id: options.shareGroupId ?? null,
      send_copy: options.sendCopy ?? false,
      recipient_id: options.recipientId ?? null,
      to_group_id: options.toGroupId ?? null,
      member_ids: options.memberIds ?? null,
    }),
  })
  return (await readJson<{ post: ConversationPost }>(response)).post
}

// Who the member may send a post to alone: the others allowed to use Conversations, by name.
export async function fetchConversationMembers(signal?: AbortSignal): Promise<{ id: number; name: string }[]> {
  const response = await fetch(`${mlServiceUrl}/conversations/members`, { credentials: 'include', signal })
  return (await readJson<{ members: { id: number; name: string }[] }>(response)).members
}

// The reader's waiting requests from people who would like to send them posts.
export async function fetchMessageRequests(signal?: AbortSignal): Promise<MessagePermission[]> {
  const response = await fetch(`${mlServiceUrl}/message-requests`, { credentials: 'include', signal })
  return (await readJson<{ requests: MessagePermission[] }>(response)).requests
}

// Everyone who has asked to send the reader posts, with the answer (My account).
export async function fetchMessagePermissions(signal?: AbortSignal): Promise<MessagePermission[]> {
  const response = await fetch(`${mlServiceUrl}/message-permissions`, { credentials: 'include', signal })
  return (await readJson<{ permissions: MessagePermission[] }>(response)).permissions
}

// Accepts or declines posts from one sender (or changes the answer).
export async function answerMessagePermission(senderId: number, accept: boolean): Promise<MessagePermission> {
  const response = await fetch(`${mlServiceUrl}/message-permissions/${senderId}`, {
    method: 'PUT',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ accept }),
  })
  return (await readJson<{ permission: MessagePermission }>(response)).permission
}

// The request a link in an email or text answers, and answering it (no login needed).
export async function fetchMessageRequestByLink(token: string): Promise<MessagePermission & { recipient_first_name: string }> {
  const response = await fetch(`${mlServiceUrl}/message-request?token=${encodeURIComponent(token)}`)
  return (await readJson<{ request: MessagePermission & { recipient_first_name: string } }>(response)).request
}

export async function answerMessageRequestByLink(token: string, accept: boolean): Promise<MessagePermission> {
  const response = await fetch(`${mlServiceUrl}/message-request`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ token, accept }),
  })
  return (await readJson<{ permission: MessagePermission }>(response)).permission
}

// The groups the logged-in member is in (the Prayer Wall's "Email <group>" choices).
// is_leader: the member is the leader who gets a copy of every email to the group.
// members: the others who can be emailed, by name; has_account is false for a contact, who is not told of a post.
export type GroupMember = { id: number; name: string; has_account: boolean }
export type MyGroup = { id: number; name: string; kind?: 'group' | 'team'; is_leader: boolean; members: GroupMember[] }

export async function fetchMyGroups(signal?: AbortSignal): Promise<MyGroup[]> {
  const response = await fetch(`${mlServiceUrl}/my-groups`, { credentials: 'include', signal })
  return (await readJson<{ groups: MyGroup[] }>(response)).groups
}

// Marks one of the visitor's own Prayer Wall requests answered or not (a checkbox on the post, without editing it).
export async function setConversationAnswered(id: number, answered: boolean): Promise<ConversationPost> {
  const response = await fetch(`${mlServiceUrl}/conversations/${id}/answered`, {
    method: 'PUT',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ answered }),
  })
  return (await readJson<{ post: ConversationPost }>(response)).post
}

export async function deleteConversationPost(id: number): Promise<void> {
  await readJson(await fetch(`${mlServiceUrl}/conversations/${id}`, { method: 'DELETE', credentials: 'include' }))
}

// Adds a reply to a post (replyId null) or changes one of the visitor's own replies.
export async function saveConversationReply(postId: number, replyId: number | null, body: string): Promise<ConversationReply> {
  const address = replyId === null ? `${mlServiceUrl}/conversations/${postId}/replies` : `${mlServiceUrl}/conversations/replies/${replyId}`
  const response = await fetch(address, {
    method: replyId === null ? 'POST' : 'PUT',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ body }),
  })
  return (await readJson<{ reply: ConversationReply }>(response)).reply
}

export async function deleteConversationReply(id: number): Promise<void> {
  await readJson(await fetch(`${mlServiceUrl}/conversations/replies/${id}`, { method: 'DELETE', credentials: 'include' }))
}

// Daily devotional emails. The first three need a logged-in visitor with a confirmed email address.
export async function fetchSubscriptions(signal: AbortSignal): Promise<DevotionalSubscription[]> {
  const response = await fetch(`${mlServiceUrl}/devotional-subscriptions`, { credentials: 'include', signal })
  return (await readJson<{ subscriptions: DevotionalSubscription[] }>(response)).subscriptions
}

export async function saveSubscription(
  devotionalId: string,
  options: { sendTime: string; timezone: string; startSection?: number; startUnit?: number },
): Promise<DevotionalSubscription> {
  const response = await fetch(`${mlServiceUrl}/devotional-subscriptions/${encodeURIComponent(devotionalId)}`, {
    method: 'PUT',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      send_time: options.sendTime,
      timezone: options.timezone,
      start_section: options.startSection ?? null,
      start_unit: options.startUnit ?? null,
    }),
  })
  return (await readJson<{ subscription: DevotionalSubscription }>(response)).subscription
}

export async function deleteSubscription(devotionalId: string): Promise<void> {
  await readJson(
    await fetch(`${mlServiceUrl}/devotional-subscriptions/${encodeURIComponent(devotionalId)}`, {
      method: 'DELETE',
      credentials: 'include',
    }),
  )
}

// The link in every email: stops those emails with no login. Answers with the sentence the stop page shows
// ("You will not get any more emails of ...", or a scheduled group email's own wording).
export async function unsubscribeWithToken(token: string): Promise<string> {
  const response = await fetch(`${mlServiceUrl}/subscriptions/unsubscribe?token=${encodeURIComponent(token)}`, {
    method: 'POST',
  })
  const answer = await readJson<{ devotional: string; message?: string }>(response)
  return answer.message ?? `You will not get any more emails of ${answer.devotional}.`
}

export interface FaqQuestion {
  id: number
  question: string
}

export interface FaqListing {
  // False when the server has no Gemini key, so no answers can be had.
  available: boolean
  groups: { heading: string; questions: FaqQuestion[] }[]
}

export interface FaqAnswer {
  question_id: number
  question: string
  // Markdown written by Gemini; the page draws it as text, never as HTML.
  answer: string
  // The Scripture references found in it (each once), with the verse each begins at.
  references: FaqReference[]
  // The site owner's note on the question, as HTML cleaned by the server; '' when it has none.
  owner_note: string
}

export interface FaqReference {
  text: string
  book: number
  chapter: number
  verse: number
}

// The answer to a visitor's own question (only for an account an administrator allowed).
export interface OpenQuestionAnswer {
  // The question as plain text, as it was sent.
  question: string
  answer: string
  references: FaqReference[]
}

export async function askOpenQuestion(questionHtml: string): Promise<OpenQuestionAnswer> {
  const response = await fetch(`${mlServiceUrl}/faq/ask`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question: questionHtml }),
  })
  // The server's own refusals (the daily limit, a question too long) carry a message; the web server's
  // rate limit does not.
  if (!response.ok) {
    let message =
      response.status === 429
        ? "You're asking too quickly. Please wait a minute and try again."
        : 'The answer could not be written just now. Please try again in a minute.'
    try {
      const body = await response.json()
      if (typeof body.detail === 'string') {
        message = body.detail
      }
    } catch {
      // No JSON body; keep the message above.
    }
    throw new Error(message)
  }
  return response.json()
}

export async function fetchFaqQuestions(): Promise<FaqListing> {
  return readJson(await fetch(`${mlServiceUrl}/faq`))
}

export async function fetchFaqAnswer(questionId: number): Promise<FaqAnswer> {
  const response = await fetch(`${mlServiceUrl}/faq/answer`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question_id: questionId }),
  })
  if (response.status === 429) {
    throw new Error("You're asking too quickly. Please wait a minute and try again.")
  }
  if (response.status >= 500) {
    throw new Error('The FAQ answers are not available right now. Please try again later.')
  }
  return readJson(response)
}

// Questions others have asked: the members' own questions kept with their answers, listed for everyone.
export interface AskedQuestion {
  id: number
  question: string
}

export interface AskedQuestionAnswer extends AskedQuestion {
  // Markdown, as Gemini wrote it (or an administrator changed it); the page draws it as text, never as HTML.
  answer: string
  references: FaqReference[]
}

export async function fetchAskedQuestions(): Promise<AskedQuestion[]> {
  const listing: { questions: AskedQuestion[] } = await readJson(await fetch(`${mlServiceUrl}/faq/asked-questions`))
  return listing.questions
}

export async function fetchAskedQuestionAnswer(questionId: number): Promise<AskedQuestionAnswer> {
  const response = await fetch(`${mlServiceUrl}/faq/asked-questions/${questionId}`)
  if (response.status === 404) {
    throw new Error('That question is not listed any more.')
  }
  if (!response.ok) {
    throw new Error('The answer could not be loaded. Please try again later.')
  }
  return response.json()
}

// The Internet Archive (archive.org), searched by the ML service: books found inside their text, lending books too,
// or recordings. Open to everyone.
export type ArchiveKind = 'texts' | 'audio'

export interface ArchiveItem {
  identifier: string
  title: string
  creator: string
  year: number | null
  // "borrow": a lending book (an hour at a time, with a free Archive account); "print_disabled": only for readers
  // with print disabilities; "free": open to anyone.
  access: 'borrow' | 'print_disabled' | 'free'
  // Lines of the text around the words found, marked like the site's own excerpts.
  snippets: string[]
  url: string
}

export interface ArchiveResponse {
  kind: ArchiveKind
  query: string
  total: number
  page: number
  per_page: number
  last_page: number
  results: ArchiveItem[]
}

export async function searchInternetArchive(
  options: { query: string; kind: ArchiveKind; page: number; perPage: number },
  signal: AbortSignal,
): Promise<ArchiveResponse> {
  const queryString = new URLSearchParams({
    query: options.query,
    kind: options.kind,
    page: String(options.page),
    per_page: String(options.perPage),
  })
  return readJson(await fetch(`${mlServiceUrl}/search-internet-archive?${queryString}`, { signal }))
}

// The weekly prayer list email (logged-in visitors with a confirmed address): null when the visitor does not get it.
export async function fetchPrayerListSubscription(signal: AbortSignal): Promise<PrayerListSubscription | null> {
  const response = await fetch(`${mlServiceUrl}/prayer-list-subscription`, { credentials: 'include', signal })
  return (await readJson<{ subscription: PrayerListSubscription | null }>(response)).subscription
}

export async function savePrayerListSubscription(sendWeekday: number, sendTime: string, timezone: string): Promise<PrayerListSubscription> {
  const response = await fetch(`${mlServiceUrl}/prayer-list-subscription`, {
    method: 'PUT',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ send_weekday: sendWeekday, send_time: sendTime, timezone }),
  })
  return (await readJson<{ subscription: PrayerListSubscription }>(response)).subscription
}

export async function deletePrayerListSubscription(): Promise<void> {
  await readJson(await fetch(`${mlServiceUrl}/prayer-list-subscription`, { method: 'DELETE', credentials: 'include' }))
}

// --- Maps (maps.py, map_marks.py) ---------------------------------------------------------------------------

// A verse a map goes with; end_verse is the last verse of a range in the same chapter.
export interface MapVerse {
  book_number: number
  chapter: number
  verse: number
  end_verse: number | null
  label: string
}

export interface MapInfo {
  id: string
  title: string
  description: string
  source: string
  keywords: string
  verses_text: string
  verses: MapVerse[]
  // A picture, or a page of a PDF (pdf_page).
  kind: 'image' | 'pdf'
  file_type: string
  file_size: number
  pdf_page: number | null
  // The size in pixels of the copy shown.
  width: number
  height: number
  version: number
}

// The published maps by title; with a verse, only the maps linked to it.
// An external site the administrators chose to show in the sidebar (the Drupal "External sites" page): its name and
// address only.
export interface ExternalSite {
  name: string
  address: string
  host: string
}

export async function fetchExternalSites(): Promise<ExternalSite[]> {
  return (await readJson<{ sites: ExternalSite[] }>(await fetch(`${mlServiceUrl}/external-sites`))).sites
}

// A place on the Connecting page (the Drupal "Connecting" page): its name, its description (HTML cleaned by the
// server) and its link.
export interface ConnectingItem {
  id: number
  name: string
  description_html: string
  address: string
}

export async function fetchConnectingItems(): Promise<ConnectingItem[]> {
  return (await readJson<{ items: ConnectingItem[] }>(await fetch(`${mlServiceUrl}/connecting`))).items
}

// A church the church finder suggests (only mainstream Protestant churches; filtered on the server too).
export interface FoundChurch {
  name: string
  denomination: string
  address: string
  website: string
}

export interface ChurchFinderAnswer {
  place: string
  churches: FoundChurch[]
  // From an answer kept from an earlier search of the same place.
  kept: boolean
}

// The place goes in the body (not the address), so it is never in the web server's log.
export async function findChurches(place: string): Promise<ChurchFinderAnswer> {
  const response = await fetch(`${mlServiceUrl}/church-finder`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ place }),
  })
  return readJson<ChurchFinderAnswer>(response)
}

// Kindle books (Devotionals and Other books): links to Amazon's Kindle web reader, with an optional picture.
export interface KindleBook {
  id: number
  collection: 'devotionals' | 'books'
  title: string
  author: string
  address: string
  // The picture's address on the service ("/kindle-book-cover/3?v=..."), or null.
  cover: string | null
}

export async function fetchKindleBooks(): Promise<KindleBook[]> {
  return (await readJson<{ books: KindleBook[] }>(await fetch(`${mlServiceUrl}/kindle-books`, { credentials: 'include' }))).books
}

export function kindleCoverAddress(path: string): string {
  return `${mlServiceUrl}${path}`
}

export async function fetchMaps(verse?: { book: number; chapter: number; verse: number }): Promise<MapInfo[]> {
  const queryString = verse ? `?${new URLSearchParams({ book: String(verse.book), chapter: String(verse.chapter), verse: String(verse.verse) })}` : ''
  return (await readJson<{ maps: MapInfo[] }>(await fetch(`${mlServiceUrl}/maps${queryString}`))).maps
}

// Where a map's picture is: the copy shown ("display") or the small one for the list. The file as uploaded is never
// offered (the owner's choice, for the maps' licences).
export function mapFileAddress(map: { id: string; version: number }, which: 'display' | 'thumbnail'): string {
  return `${mlServiceUrl}/map-file/${encodeURIComponent(map.id)}/${which}?v=${map.version}`
}

export interface MapSearchResult {
  id: string
  title: string
  verses_text: string
  width: number
  height: number
  version: number
  // An excerpt of the description with the words found between \u0001 and \u0002.
  text: string
}

export interface MapSearchResponse {
  query: string
  terms: string[]
  total: number
  page: number
  per_page: number
  results: MapSearchResult[]
}

export async function searchMaps(
  options: { query: string; matchMode: 'all' | 'any' | 'phrase'; page: number; perPage: number },
  signal: AbortSignal,
): Promise<MapSearchResponse> {
  const queryString = new URLSearchParams({
    query: options.query,
    match_mode: options.matchMode,
    page: String(options.page),
    per_page: String(options.perPage),
  })
  return readJson(await fetch(`${mlServiceUrl}/search-maps?${queryString}`, { signal }))
}

// A member's own note, pin or route on a map. x and y (a pin) and each point of a route run from 0 to 1 across
// and down the map. references: [start, end, "book:chapter:verse"] over the body, for each verse it names.
export interface MapMark {
  id: number
  map_id: string
  kind: 'note' | 'pin' | 'route'
  x: number | null
  y: number | null
  points: [number, number][] | null
  name: string
  colour: string | null
  body: string
  // The logged-in member's own (only those can be changed), and who wrote it.
  is_mine: boolean
  author: string
  // Who the member shared it with (their own marks only; [] on a mark shared with them).
  shared_with: { email: string; name: string }[]
  references: [number, number, string][]
  created_at: string
  updated_at: string
}

export interface MapMarkChanges {
  kind?: 'note' | 'pin' | 'route'
  x?: number | null
  y?: number | null
  points?: [number, number][] | null
  name?: string
  colour?: string | null
  body: string
  // The email addresses of the members to share it with (each another member allowed the maps).
  shared_with?: string[]
}

export async function fetchMapMarks(mapId: string, signal?: AbortSignal): Promise<MapMark[]> {
  const response = await fetch(`${mlServiceUrl}/maps/${encodeURIComponent(mapId)}/marks`, { credentials: 'include', signal })
  return (await readJson<{ marks: MapMark[] }>(response)).marks
}

// Adds a mark (no id) or changes one of the member's own (its kind stays).
export async function saveMapMark(mapId: string, markId: number | null, changes: MapMarkChanges): Promise<MapMark> {
  const response = await fetch(markId === null ? `${mlServiceUrl}/maps/${encodeURIComponent(mapId)}/marks` : `${mlServiceUrl}/map-marks/${markId}`, {
    method: markId === null ? 'POST' : 'PUT',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(changes),
  })
  return (await readJson<{ mark: MapMark }>(response)).mark
}

export async function deleteMapMark(markId: number): Promise<void> {
  await readJson(await fetch(`${mlServiceUrl}/map-marks/${markId}`, { method: 'DELETE', credentials: 'include' }))
}

// My lists (saved_lists.py): the logged-in member's lists of search results.
export interface SavedListSummary {
  id: number
  name: string
  count: number
  created_at: string
  updated_at: string
  // On Public lists (when the account may share).
  shared: boolean
  // Public lists only: who shared it (first name and last initial).
  owner?: string
}

export interface SavedListEntry {
  id: number
  kind: ListItemKind
  title: string
  source: string
  text: string
  target: ListItemTarget
  added_at: string
}

export interface SavedList extends SavedListSummary {
  items: SavedListEntry[]
}

async function listRequest<T>(path: string, method = 'GET', body?: unknown): Promise<T> {
  const response = await fetch(`${mlServiceUrl}/lists${path}`, {
    method,
    credentials: 'include',
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  return readJson<T>(response)
}

export async function fetchLists(): Promise<SavedListSummary[]> {
  return (await listRequest<{ lists: SavedListSummary[] }>('')).lists
}

export async function fetchList(id: number): Promise<SavedList> {
  return (await listRequest<{ list: SavedList }>(`/${id}`)).list
}

// Saves ticked entries into a new list (name) or one the member has (listId). Returns the list and how many were added.
export async function saveToList(items: ListItem[], target: { name: string } | { listId: number }): Promise<{ list: SavedList; added: number }> {
  const body = 'listId' in target ? { list_id: target.listId, items } : { name: target.name, items }
  return listRequest<{ list: SavedList; added: number }>('', 'POST', body)
}

export async function renameList(id: number, name: string): Promise<SavedList> {
  return (await listRequest<{ list: SavedList }>(`/${id}`, 'PUT', { name })).list
}

export async function deleteList(id: number): Promise<void> {
  await listRequest(`/${id}`, 'DELETE')
}

export async function removeListEntry(listId: number, entryId: number): Promise<SavedList> {
  return (await listRequest<{ list: SavedList }>(`/${listId}/items/${entryId}`, 'DELETE')).list
}

// Copy to notes: one note holding the whole list, on its first verse (or other entry that can carry a note).
// Share on Public lists, or stop (accounts an administrator allowed share_lists only).
export async function shareList(id: number, shared: boolean): Promise<SavedList> {
  return (await listRequest<{ list: SavedList }>(`/${id}/shared`, 'PUT', { shared })).list
}

// Export: the member's lists and playlists (or one list, or one playlist) as a JSON file the browser saves.
export async function exportLists(listId?: number, playlistId?: number): Promise<void> {
  const query = listId !== undefined ? `?list_id=${listId}` : playlistId !== undefined ? `?playlist_id=${playlistId}` : ''
  const response = await fetch(`${mlServiceUrl}/lists/export${query}`, { credentials: 'include' })
  if (!response.ok) {
    await readJson(response)
  }
  const name = /filename="([^"]+)"/.exec(response.headers.get('Content-Disposition') ?? '')?.[1] ?? 'my-lists.json'
  const address = URL.createObjectURL(await response.blob())
  const link = document.createElement('a')
  link.href = address
  link.download = name
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(address)
}

// Import: a file made by Export becomes new lists and playlists. Returns them and how many entries (and songs) were
// left out.
export async function importLists(file: File): Promise<{ lists: SavedList[]; playlists: Playlist[]; skipped: number; skipped_songs: number }> {
  const response = await fetch(`${mlServiceUrl}/lists/import`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: await file.text(),
  })
  return readJson(response)
}

// Public lists (under Members): every shared list, for anyone who can use the site.
export async function fetchPublicLists(): Promise<SavedListSummary[]> {
  return (await readJson<{ lists: SavedListSummary[] }>(await fetch(`${mlServiceUrl}/public-lists`, { credentials: 'include' }))).lists
}

export async function fetchPublicList(id: number): Promise<SavedList> {
  return (await readJson<{ list: SavedList }>(await fetch(`${mlServiceUrl}/public-lists/${id}`, { credentials: 'include' }))).list
}

// Copy to My lists (logged in).
export async function copyPublicList(id: number): Promise<SavedList> {
  const response = await fetch(`${mlServiceUrl}/public-lists/${id}/copy`, { method: 'POST', credentials: 'include' })
  return (await readJson<{ list: SavedList }>(response)).list
}

export async function copyListToNote(id: number): Promise<Note> {
  return (await listRequest<{ note: Note }>(`/${id}/note`, 'POST')).note
}

// --- Appointments (the members' scheduler) ---------------------------------------------------------------

export type AppointmentStatus = 'waiting' | 'confirmed' | 'declined'

export interface AppointmentInvitation {
  id: number
  user_id: number
  name: string
  required: boolean
  status: AppointmentStatus
  // How the invitation reached them (only for the organizer).
  notice?: string
  group: string | null
}

export interface AppointmentProposal {
  id: number
  invitation_id: number
  by: string
  starts_at: string
  timezone: string
  when: string
  message: string
}

export interface Appointment {
  id: number
  organizer_id: number
  organizer: string
  title: string
  starts_at: string
  timezone: string
  when: string
  duration_minutes: number
  length: string
  note_html: string
  reminder_minutes: number | null
  reminder: string
  cancelled: boolean
  is_past: boolean
  invitations: AppointmentInvitation[]
  // Files attached to it (opened with appointmentFileAddress).
  files: { id: number; name: string; media_type: string; size: number }[]
  // Links that open Google Calendar or Outlook.com with it filled in (appointmentCalendarAddress for the file).
  calendar: { google: string; outlook: string }
  // The organizer's: proposals waiting for their answer.
  proposals?: AppointmentProposal[]
  // An invitee's own invitation and their waiting proposal.
  my_invitation?: { id: number; required: boolean; status: AppointmentStatus }
  my_proposals?: AppointmentProposal[]
}

export interface AppointmentLists {
  organized: Appointment[]
  invited: Appointment[]
  past: Appointment[]
}

// An event of one of the member's Planning Center groups, copied in by Import from Planning Center on My appointments
// (planning_center_group_events.py). Read only here: it belongs to Planning Center.
export interface PlanningCenterEvent {
  id: number
  name: string
  group_name: string
  starts_at: string
  timezone: string
  when: string
  length: string
  location: string
  description: string
}

export interface AppointmentChoices extends AppointmentLists {
  people: { id: number; name: string }[]
  planning_center_events?: PlanningCenterEvent[]
  // Each group with the others in it who can be invited, by name (listed one by one on the form).
  groups: { id: number; name: string; kind?: 'group' | 'team'; member_count: number; members: { id: number; name: string }[] }[]
}

export interface NewAppointment {
  title: string
  date: string
  time: string
  timezone: string
  duration_minutes: number
  reminder_minutes: number | null
  note: { html: string }
  people: { id: number; required: boolean }[]
  // members: only these are invited, each as chosen; left out, everyone in the group as required says.
  groups: { id: number; required: boolean; members?: { id: number; required: boolean }[] }[]
  // Files sent first with uploadAppointmentFile.
  files?: { upload: string; name: string }[]
}

// Import from Planning Center on My appointments: copies the coming events of the member's Planning Center groups,
// skipping those already here. Answers how many were added, skipped (already here) and left out (canceled), and the
// events again.
export async function importPlanningCenterEvents(): Promise<{
  added: number
  skipped: number
  canceled: number
  // Coming events imported before that Planning Center no longer lists, taken off My appointments.
  removed: number
  groups: number
  planning_center_events: PlanningCenterEvent[]
}> {
  const response = await fetch(`${mlServiceUrl}/appointments/planning-center`, { method: 'POST', credentials: 'include' })
  return readJson(response)
}

export async function fetchAppointments(): Promise<AppointmentChoices> {
  const response = await fetch(`${mlServiceUrl}/appointments`, { credentials: 'include' })
  return readJson<AppointmentChoices>(response)
}

export async function createAppointment(appointment: NewAppointment): Promise<AppointmentLists> {
  const response = await fetch(`${mlServiceUrl}/appointments`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(appointment),
  })
  return readJson<AppointmentLists>(response)
}

export async function cancelAppointment(id: number): Promise<AppointmentLists> {
  const response = await fetch(`${mlServiceUrl}/appointments/${id}`, { method: 'DELETE', credentials: 'include' })
  return readJson<AppointmentLists>(response)
}

export async function answerAppointment(invitationId: number, confirm: boolean): Promise<AppointmentLists> {
  const response = await fetch(`${mlServiceUrl}/appointment-invitations/${invitationId}`, {
    method: 'PUT',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ confirm }),
  })
  return readJson<AppointmentLists>(response)
}

export async function proposeAppointmentTime(
  invitationId: number,
  proposal: { date: string; time: string; timezone: string; message: string },
): Promise<AppointmentLists> {
  const response = await fetch(`${mlServiceUrl}/appointment-invitations/${invitationId}/proposals`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(proposal),
  })
  return readJson<AppointmentLists>(response)
}

export async function answerAppointmentProposal(proposalId: number, accept: boolean): Promise<AppointmentLists> {
  const response = await fetch(`${mlServiceUrl}/appointment-proposals/${proposalId}`, {
    method: 'PUT',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ accept }),
  })
  return readJson<AppointmentLists>(response)
}

export interface AppointmentAvailability {
  busy: { name: string; required: boolean; reasons: string[] }[]
  // Why the appointment cannot be made (a required person, or the organizer, is busy); '' when it can.
  blocked: string
  // The time or people cannot be checked yet (no date, a time that has passed...); '' otherwise.
  problem: string
}

export async function checkAppointmentAvailability(appointment: NewAppointment): Promise<AppointmentAvailability> {
  const response = await fetch(`${mlServiceUrl}/appointments/availability`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(appointment),
  })
  return readJson<AppointmentAvailability>(response)
}

// The site takes at most 1 MB in one request, so a file is sent in parts (the server's UPLOAD_PART_BYTES).
const uploadPartBytes = 900_000
const uploadPartAttempts = 10

export function uploadAppointmentFile(file: File): Promise<{ upload: string; name: string }> {
  return uploadInParts('appointment-uploads', file)
}

async function uploadInParts(path: string, file: File): Promise<{ upload: string; name: string }> {
  let upload = ''
  let part = 0
  for (let start = 0; start < file.size || part === 0; start += uploadPartBytes) {
    const sendPart = () =>
      fetch(`${mlServiceUrl}/${path}?part=${part}${upload ? `&upload=${encodeURIComponent(upload)}` : ''}`, {
        method: 'POST',
        credentials: 'include',
        body: file.slice(start, start + uploadPartBytes),
      })
    let response = await sendPart()
    // A large file on a fast connection sends its parts faster than the web server's limit of requests a second
    // allows: a refused part never reached the site, so it is sent again after a moment.
    for (let attempt = 0; response.status === 429 && attempt < uploadPartAttempts; attempt += 1) {
      await new Promise((resolve) => window.setTimeout(resolve, 1000))
      response = await sendPart()
    }
    upload = (await readJson<{ upload: string }>(response)).upload
    part += 1
  }
  return { upload, name: file.name }
}

// Verse cards with music (card_songs.py and card_videos.py): the member's own songs, and the published songs of the
// Christian media.
export interface CardSong {
  id: string
  title: string
  author: string
}

export interface CardSongs {
  own: CardSong[]
  site: CardSong[]
}

export interface CardVideo {
  id: string
  state: 'making' | 'ready' | 'failed'
  problem?: string
}

export async function fetchCardSongs(): Promise<CardSongs> {
  return readJson(await fetch(`${mlServiceUrl}/card-songs`, { credentials: 'include' }))
}

export async function uploadCardSong(file: File): Promise<CardSong> {
  const uploaded = await uploadInParts('card-song-uploads', file)
  const response = await fetch(`${mlServiceUrl}/card-songs`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(uploaded),
  })
  return (await readJson<{ song: CardSong }>(response)).song
}

export async function removeCardSong(songId: string): Promise<CardSongs> {
  return readJson(
    await fetch(`${mlServiceUrl}/card-songs/${encodeURIComponent(songId)}`, { method: 'DELETE', credentials: 'include' }),
  )
}

export async function startCardVideo(cardId: number, songId: string, seconds: number): Promise<CardVideo> {
  const response = await fetch(`${mlServiceUrl}/card-videos`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ card_id: cardId, song_id: songId, seconds }),
  })
  return readJson(response)
}

export async function fetchCardVideo(videoId: string): Promise<CardVideo> {
  return readJson(await fetch(`${mlServiceUrl}/card-videos/${videoId}`, { credentials: 'include', cache: 'no-store' }))
}

// A finished video, kept for a month and listed on My cards.
export interface SavedCardVideo {
  id: string
  title: string
  song: string
  created_at: string
  keep_until: string
  // The saved card it was made of; null when that card is gone, or for a video made before this was kept.
  card_id: number | null
}

export async function fetchCardVideos(): Promise<SavedCardVideo[]> {
  const response = await fetch(`${mlServiceUrl}/card-videos`, { credentials: 'include', cache: 'no-store' })
  return (await readJson<{ videos: SavedCardVideo[] }>(response)).videos
}

export async function deleteCardVideo(videoId: string): Promise<SavedCardVideo[]> {
  const response = await fetch(`${mlServiceUrl}/card-videos/${videoId}`, { method: 'DELETE', credentials: 'include' })
  return (await readJson<{ videos: SavedCardVideo[] }>(response)).videos
}

// A video, or its picture, by its random key alone: what a notice plays.
export function messageVideoAddress(video: string, file: 'file' | 'picture'): string {
  return `${mlServiceUrl}/card-video/${video}/${file}`
}

export async function cardVideoFile(videoId: string): Promise<Blob> {
  const response = await fetch(`${mlServiceUrl}/card-videos/${videoId}/file`, { credentials: 'include' })
  if (!response.ok) {
    throw new Error('The video could not be fetched. Please make it again.')
  }
  return response.blob()
}

// The appointment as a calendar file (.ics: Apple Calendar, desktop Outlook and others).
export function appointmentCalendarAddress(appointmentId: number): string {
  return `${mlServiceUrl}/appointments/${appointmentId}/calendar.ics`
}

export function appointmentFileAddress(appointmentId: number, fileId: number): string {
  return `${mlServiceUrl}/appointments/${appointmentId}/files/${fileId}`
}

// The site-help chatbot: answers questions about using the site, from the Help page (Gemini).
export async function askSiteHelp(question: string, history: { role: 'visitor' | 'assistant'; text: string }[]): Promise<string> {
  const response = await fetch(`${mlServiceUrl}/site-help-chat`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question, history }),
  })
  return (await readJson<{ answer: string }>(response)).answer
}

// The organizer moves one of their appointments; everyone is asked about the new time.
export async function changeAppointmentTime(
  appointmentId: number,
  when: { date: string; time: string; timezone: string; note?: { html: string } },
): Promise<AppointmentLists> {
  const response = await fetch(`${mlServiceUrl}/appointments/${appointmentId}/time`, {
    method: 'PUT',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(when),
  })
  return readJson<AppointmentLists>(response)
}

// My forms (MyFormsPage.tsx, my_forms.py): the API forms the member may download, and the forms they sent in.
export interface MyForm {
  id: string
  link_name: string
  title: string
  description: string
  download_days: number
}

export interface MyFormSubmission {
  id: number
  form_id: string
  form_title: string
  submitted_at: string
}

export interface MyFormSubmissionDetails extends MyFormSubmission {
  values: { name: string, value: string }[]
}

export async function fetchMyForms(): Promise<{
  forms: MyForm[]
  submissions: MyFormSubmission[]
  planning_center_forms?: PlanningCenterForm[]
  planning_center_sent?: MyFormSubmission[]
  // Whether forms are sent to this member, and those that came in (Forms I am Working On).
  receives_forms?: boolean
  working_on?: WorkingOnForm[]
}> {
  return readJson(await fetch(`${mlServiceUrl}/my-forms`, { credentials: 'include', cache: 'no-store' }))
}

export async function fetchMyFormSubmission(id: number): Promise<MyFormSubmissionDetails> {
  return readJson(await fetch(`${mlServiceUrl}/my-forms/submissions/${id}`, { credentials: 'include', cache: 'no-store' }))
}

// Forms I am Working On (MyFormsPage.tsx, my_forms.py): the forms sent in that are sent to this member, seen and
// changed on the site.
export interface WorkingOnForm extends MyFormSubmission {
  // Who it is from, by the name on the form.
  sender: string
  updated_at: string | null
  // Set once someone it is sent to pressed Done.
  done_at: string | null
  done_by: string
}

export async function fetchWorkingOnForm(id: number): Promise<MyFormSubmissionDetails> {
  return readJson(await fetch(`${mlServiceUrl}/my-forms/working-on/${id}`, { credentials: 'include', cache: 'no-store' }))
}

// The filled-in PDF; isEditing gives the copy MyFormFill shows, with every box open.
export function workingOnPdfAddress(id: number, isEditing = false): string {
  return `${mlServiceUrl}/my-forms/working-on/${id}/pdf${isEditing ? '?edit=true' : ''}`
}

export async function fetchWorkingOnFields(id: number): Promise<MyFormToFill> {
  return readJson(await fetch(`${mlServiceUrl}/my-forms/working-on/${id}/form`, { credentials: 'include', cache: 'no-store' }))
}

// Moves a form to the finished ones, or back, for everyone it is sent to.
export async function setWorkingOnDone(id: number, isDone: boolean): Promise<void> {
  await readJson(await fetch(`${mlServiceUrl}/my-forms/working-on/${id}/done`, {
    method: 'PUT',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ done: isDone }),
  }))
}

// Kept on the site only, in place of what was there; version is the one fetchWorkingOnFields gave.
export async function saveWorkingOnForm(
  id: number, data: Record<string, string | boolean>, version: string,
): Promise<{ title: string, changed: boolean }> {
  return readJson(await fetch(`${mlServiceUrl}/my-forms/working-on/${id}`, {
    method: 'PUT',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ data, version }),
  }))
}

// A copy of the form stamped with its own hidden id (public_forms.download); the login cookie goes with it, so the
// form sent in from this copy shows on My forms.
export function myFormDownloadAddress(linkName: string): string {
  return `${mlServiceUrl}/v1/public/forms/${encodeURIComponent(linkName)}/form.pdf`
}

export function myFormSubmissionPdfAddress(id: number): string {
  return `${mlServiceUrl}/my-forms/submissions/${id}/pdf`
}

// Sending a form in from My forms (2026-12-16): a filled-in copy uploaded, or the form filled in on the site.
export interface MyFormSent {
  submission_id: number | null
  duplicate: boolean
  title: string
}

export interface MyFormField {
  name: string
  label: string
  type: 'text' | 'checkbox' | 'radio' | 'choice'
  options: string[]
  multiline: boolean
  editable: boolean
  required: boolean
  section: string
}

export interface MyFormToFill {
  id: string
  title: string
  description: string
  fields: MyFormField[]
  // The member's own details for the fields named after them (first_name, email, city ...), put in the PDF before
  // it is shown (form_prefill.py).
  prefill?: Record<string, string>
  // For a form already sent in: the version being changed (saveWorkingOnForm).
  version?: string
}

export async function fetchMyFormFields(formId: string): Promise<MyFormToFill> {
  return readJson(await fetch(`${mlServiceUrl}/my-forms/${encodeURIComponent(formId)}/fields`, {
    credentials: 'include', cache: 'no-store',
  }))
}

export function myFormPdfAddress(formId: string): string {
  return `${mlServiceUrl}/my-forms/${encodeURIComponent(formId)}/pdf`
}

export async function fillMyForm(formId: string, data: Record<string, string | boolean>): Promise<MyFormSent> {
  return readJson(await fetch(`${mlServiceUrl}/my-forms/${encodeURIComponent(formId)}/fill`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ data }),
  }))
}

// Planning Center forms on My forms (PlanningCenterFormFill.tsx, planning_center_forms.py, 2026-12-17): forms made in
// Planning Center, filled in on the site; the answers go straight to Planning Center.
export interface PlanningCenterForm {
  id: string
  title: string
  // Its words, and the same as HTML cleaned on the server (Planning Center keeps descriptions as HTML).
  description: string
  description_html: string
}

export type PlanningCenterAddress = Record<'street_line_1' | 'street_line_2' | 'city' | 'state' | 'zip' | 'country_code', string>

export type PlanningCenterAnswer = string | boolean | string[] | PlanningCenterAddress

export interface PlanningCenterField {
  id: string
  kind: 'text' | 'textarea' | 'number' | 'date' | 'boolean' | 'phone' | 'address' | 'select' | 'checkboxes' | 'heading'
  label: string
  // HTML cleaned on the server.
  description: string
  required: boolean
  options: { id: string, label: string }[]
}

export interface PlanningCenterFormToFill extends PlanningCenterForm {
  fields: PlanningCenterField[]
  prefill: Record<string, PlanningCenterAnswer>
}

export async function fetchPlanningCenterFormFields(formId: string): Promise<PlanningCenterFormToFill> {
  return readJson(await fetch(`${mlServiceUrl}/my-forms/planning-center/${encodeURIComponent(formId)}/fields`, {
    credentials: 'include', cache: 'no-store',
  }))
}

export async function sendPlanningCenterForm(
  formId: string, data: Record<string, PlanningCenterAnswer>,
): Promise<{ received: boolean, send: MyFormSubmission }> {
  return readJson(await fetch(`${mlServiceUrl}/my-forms/planning-center/${encodeURIComponent(formId)}/send`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ data }),
  }))
}

export async function fetchPlanningCenterSent(id: number): Promise<MyFormSubmissionDetails> {
  return readJson(await fetch(`${mlServiceUrl}/my-forms/planning-center/sent/${id}`, {
    credentials: 'include', cache: 'no-store',
  }))
}

// Team songs (2026-12-20, the owner's request): the Planning Center songs, for a member of a team whose Can View Songs
// is ticked; viewed on the page, never downloaded. `view` says how an item can be shown (null: not in a browser).
export type TeamSongView = 'text' | 'pdf' | 'image' | 'audio' | 'video' | null

export interface TeamSongItem {
  id: string
  kind: string
  kind_name: string
  name: string
  view: TeamSongView
}

export interface TeamSong {
  id: number
  title: string
  author: string
  arrangements: { id: number, name: string, items: TeamSongItem[], links: { label: string, url: string }[] }[]
}

export interface TeamSongLibrary {
  songs: TeamSong[]
  plan_files: { id: string, label: string, view: TeamSongView }[]
  plan_links: { label: string, url: string }[]
  // Only for one plan's songs (fetchPlanSongs): the plan, and the titles of its songs not in the library here.
  plan?: { id: string, date: string | null, service_type: string }
  missing?: string[]
}

export async function fetchTeamSongs(): Promise<TeamSongLibrary> {
  return readJson(await fetch(`${mlServiceUrl}/team-songs`, { credentials: 'include', cache: 'no-store' }))
}

// The songs of one plan the member is scheduled on (Songs on My schedule; 2026-12-21), in the plan's order.
export async function fetchPlanSongs(planId: string): Promise<TeamSongLibrary> {
  return readJson(await fetch(`${mlServiceUrl}/team-songs/plans/${encodeURIComponent(planId)}`, { credentials: 'include', cache: 'no-store' }))
}

// The Prayer Chain's requests from Planning Center (2026-12-22): only for a member of the Prayer Chain whose account
// may see them, checked by the server every time; anyone else gets none, with no word of why. Never kept in the browser.
export interface PrayerChainRequest {
  id: string
  name: string
  text: string
  date: string
}

export async function fetchPrayerChain(): Promise<PrayerChainRequest[]> {
  const answer = await readJson<{ requests: PrayerChainRequest[] }>(
    await fetch(`${mlServiceUrl}/prayer-chain`, { credentials: 'include', cache: 'no-store' }),
  )
  return answer.requests
}

export function teamSongItemAddress(itemId: string): string {
  return `${mlServiceUrl}/team-songs/items/${encodeURIComponent(itemId)}`
}
