import { chooseBible, SITE_BIBLE } from './defaultBible'
import type { Translation } from './types'

// The Bible that a verse from a commentary, a devotional or a note is shown in: the member's Default version when it
// is a Bible of this site, else the BSB, else the first Bible on this site.
export function chooseContextTranslation(translations: Translation[], preferred = '') {
  const local = translations.filter((translation) => translation.source === 'local')
  return chooseBible(local, preferred) || SITE_BIBLE
}
