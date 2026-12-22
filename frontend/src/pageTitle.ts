import pageInfo from './pageInfo.json'
import type { View } from './views'

// A public page's own name ("Read the Bible"), from pageInfo.json, which also gives each page's HTML its title
// (scripts/make-page-files.mjs). Empty for the welcome page and for pages not listed there: the tab then shows only
// the site's title.
export function pageTitleFor(view: View): string {
  const info = (pageInfo as Record<string, { title: string }>)[view]
  return info ? info.title : (privatePageTitles[view] ?? '')
}

// Members' own pages, which are not in the sitemap (so not in pageInfo.json, which makes a page file for each).
const privatePageTitles: Partial<Record<View, string>> = {
  tasks: 'My schedule',
  forms: 'My forms',
  teamSongs: 'Team songs',
  planSongs: 'Plan songs',
  appointments: 'Appointments',
  messages: 'My messages',
  prayerChain: 'Prayer Chain',
}
