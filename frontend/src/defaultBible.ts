import { useContext } from 'react'
import { AccountContext } from './AccountContext'

// The Default version (My account; 2026-12-06, the owner's request): the Bible a logged-in member wants the site's
// Bible lists to start on, "" for the site's own (the BSB). A list that does not offer it starts on the BSB.
export const SITE_BIBLE = 'BSB'

export function useDefaultBible(): string {
  return useContext(AccountContext).user?.default_bible ?? ''
}

// The Bible a list starts on: the member's Default version when the list offers it, else the BSB, else its first.
export function chooseBible(available: { code: string }[], preferred = ''): string {
  return (
    available.find((each) => preferred !== '' && each.code === preferred) ??
    available.find((each) => each.code === SITE_BIBLE) ??
    available[0]
  )?.code ?? ''
}
