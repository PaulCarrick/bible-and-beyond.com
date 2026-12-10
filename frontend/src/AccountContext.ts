import { createContext } from 'react'
import type { AccountUser } from './types'
import type { View } from './views'

// Who is logged in, for the parts of the site that deep inside a window need to know (the notes).
export interface AccountState {
  user: AccountUser | null
  onNavigate: (view: View) => void
  // Opens an address of this site (a verse, /?read=BSB&book=..., or an Other resource, /books?book=...) on this
  // page, like the sidebar; false when the address is not one of those.
  onOpenAddress: (address: string) => boolean
}

export const AccountContext = createContext<AccountState>({ user: null, onNavigate: () => undefined, onOpenAddress: () => false })
