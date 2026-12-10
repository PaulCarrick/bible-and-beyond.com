import { chooseBible, SITE_BIBLE } from './defaultBible'
import type { Translation } from './types'

// The Bible that a verse from a commentary, a devotional or a note is shown in: the member's Default version when it
// is a Bible of this site, else the BSB, else the first Bible on this site.
export function chooseContextTranslation(translations: Translation[], preferred = '') {
  const local = translations.filter((translation) => translation.source === 'local')
  return chooseBible(local, preferred) || SITE_BIBLE
}

// The Bible a verse reference in a devotional or Other resource opens in (Show in Context, or the reader in a new
// tab): the member's Default version, a YouVersion Bible included when the site offers it (both can show it); else
// as above, so a YouVersion Bible that is hidden or cannot be reached never leaves the window empty.
export function chooseReadingTranslation(translations: Translation[], youVersion: { code: string }[], preferred = '') {
  return youVersion.some((each) => each.code === preferred) ? preferred : chooseContextTranslation(translations, preferred)
}
