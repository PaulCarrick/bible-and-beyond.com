import { fetchConversationPage, type PrayerChainRequest } from './api'
import type { ConversationPage, ConversationPost } from './types'

// Which prayers the pages show (the owner's request, 2026-12-22): not the answered ones, nor those with no activity
// for six months. Only the pages leave them out; the server still keeps and sends every one.
const monthsShown = 6
// The most posts the server gives at once.
const postsPerRequest = 50

// Whether none of these times is within the last six months. No readable time counts as current.
function isOlderThanSixMonths(times: string[]): boolean {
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

// The Prayer Wall's current prayers, all of them on one page. Every prayer is asked for and the others left out here.
export async function fetchCurrentPrayers(query: string, signal: AbortSignal): Promise<ConversationPage> {
  const posts: ConversationPost[] = []
  let loaded: ConversationPage
  let requestPage = 1
  do {
    loaded = await fetchConversationPage(
      { board: 'prayer', query, onlyMine: false, page: requestPage, perPage: postsPerRequest },
      signal,
    )
    posts.push(...loaded.posts)
    requestPage += 1
  } while ((requestPage - 1) * postsPerRequest < loaded.total)
  const current = posts.filter(isCurrentPrayer)
  return { ...loaded, posts: current, total: current.length, page: 1, per_page: current.length }
}

// The Prayer Chain's requests of the last six months that hold every word searched for. They are matched here, in the
// browser, as they are not among the site's own posts.
export function currentPrayerChainRequests(requests: PrayerChainRequest[], words: string[]): PrayerChainRequest[] {
  return requests.filter((request) => {
    const searched = `${request.name}\n${request.text}`.toLowerCase()
    return !isOlderThanSixMonths([request.date]) && words.every((word) => searched.includes(word.toLowerCase()))
  })
}
