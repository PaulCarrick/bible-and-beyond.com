import { fetchConversationPage } from './api'
import type { ConversationPage, ConversationPost } from './types'

// Which prayers the pages show (the owner's request, 2026-12-22): not the answered ones, nor those with no activity
// for six months. Only the pages leave them out; the server still keeps and sends every one.
const monthsShown = 6
// The most posts the server gives at once.
const postsPerRequest = 50

// Whether none of these times is within the last six months. No readable time counts as current.
export function isOlderThanSixMonths(times: string[]): boolean {
  const oldestShown = new Date()
  oldestShown.setMonth(oldestShown.getMonth() - monthsShown)
  const readableTimes = times.map((time) => new Date(time).getTime()).filter((time) => !Number.isNaN(time))
  return readableTimes.length > 0 && Math.max(...readableTimes) < oldestShown.getTime()
}

// A prayer's activity is the request and its replies, written or changed.
function isCurrentPrayer(post: ConversationPost): boolean {
  const times = [post, ...post.replies].flatMap((entry) => [entry.created_at, entry.updated_at])
  return post.answered_at === null && !isOlderThanSixMonths(times)
}

// One page of the Prayer Wall's current prayers. Every prayer is asked for and the others left out here, so the
// count and the pages are those of the prayers shown.
export async function fetchCurrentPrayerPage(
  options: { query: string; page: number; perPage: number },
  signal: AbortSignal,
): Promise<ConversationPage> {
  const posts: ConversationPost[] = []
  let loaded: ConversationPage
  let requestPage = 1
  do {
    loaded = await fetchConversationPage(
      { board: 'prayer', query: options.query, onlyMine: false, page: requestPage, perPage: postsPerRequest },
      signal,
    )
    posts.push(...loaded.posts)
    requestPage += 1
  } while ((requestPage - 1) * postsPerRequest < loaded.total)
  const current = posts.filter(isCurrentPrayer)
  const start = (options.page - 1) * options.perPage
  return {
    ...loaded,
    posts: current.slice(start, start + options.perPage),
    total: current.length,
    page: options.page,
    per_page: options.perPage,
  }
}
