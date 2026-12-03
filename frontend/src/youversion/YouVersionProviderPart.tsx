import type { ReactNode } from 'react'
import { YouVersionProvider } from '@youversion/platform-react-ui'
import '@youversion/platform-react-ui/styles.css'

// Loaded only by YouVersionArea, so the SDK is a separate download used only where it is needed.
export default function YouVersionProviderPart({ appKey, children }: { appKey: string; children: ReactNode }) {
  // The site's own light/dark follows the browser, as does YouVersion's "system". No YouVersion sign-in
  // (includeAuth) until a feature needs it.
  return (
    <YouVersionProvider appKey={appKey} theme="system">
      {children}
    </YouVersionProvider>
  )
}
