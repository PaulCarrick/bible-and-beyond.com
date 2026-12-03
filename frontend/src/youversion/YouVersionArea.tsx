import { lazy, Suspense, type ReactNode } from 'react'

// YouVersion (Bible.com) Platform, set up 2026-12-03 and not used by any page yet. Wrap the part of a page that
// uses YouVersion's React SDK (@youversion/platform-react-ui: BibleCard, BibleReader, VerseOfTheDay, usePassage
// ...) in this:
//
//   <YouVersionArea appKey={siteSettings.youversion_app_key}>
//     <BibleCard reference="JHN.3.16" versionId={3034} />
//   </YouVersionArea>
//
// The SDK (and its stylesheet, which loads fonts from Google) is fetched only when such a part is first shown, so
// pages that do not use it stay as small as before. Without an App Key (Site settings, YouVersion) it shows
// `fallback` instead. Each Bible must be licensed for the app on platform.youversion.com, and its copyright must
// show with its text (BibleCard and BibleReader do that; text drawn by hand must add it). Read YouVersion's terms
// before showing its text: like the API.Bible texts, it is not to be stored here or sent to an AI unless they allow
// it. See youversion.py for the same API from the server.
const Provider = lazy(() => import('./YouVersionProviderPart'))

export function YouVersionArea({
  appKey,
  children,
  fallback = null,
}: {
  appKey: string | null | undefined
  children: ReactNode
  fallback?: ReactNode
}) {
  if (!appKey) {
    return <>{fallback}</>
  }
  return (
    <Suspense fallback={<p className="muted">Loading…</p>}>
      <Provider appKey={appKey}>{children}</Provider>
    </Suspense>
  )
}
