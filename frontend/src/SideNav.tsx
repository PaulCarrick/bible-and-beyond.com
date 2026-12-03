import { useState } from 'react'
import type { ReactNode } from 'react'
import type { View } from './views'

export interface NavGroup {
  // A small heading over the entries; none for the first group.
  heading?: string
  // under: shown under the entry while its page is open (the How are you? list of feelings).
  entries: { view: View; label: string; under?: ReactNode }[]
}

interface SideNavProps {
  groups: NavGroup[]
  activeView: View
  isOpen: boolean
  onNavigate: (view: View) => void
}

function groupHeadingOf(groups: NavGroup[], view: View): string | undefined {
  return groups.find((group) => group.entries.some((entry) => entry.view === view))?.heading
}

// The navigation down the left of the page (a menu under the header on a phone).
//
// A group with a heading opens and closes when its heading is clicked; they all start closed (the owner's choice,
// 2026-11-14), except the group of the page being shown, which opens whenever that page is reached, so the page
// is always marked. A group without a heading (Welcome, Search everything) is always open. What is open is kept
// only while the page is open.
function SideNav({ groups, activeView, isOpen, onNavigate }: SideNavProps) {
  const [openHeadings, setOpenHeadings] = useState<Set<string>>(() => {
    const heading = groupHeadingOf(groups, activeView)
    return new Set(heading ? [heading] : [])
  })
  // The page last opened and its group, so the group is opened once each time another page is reached (set while
  // rendering, as React advises for state that follows a prop). The group is part of it because some groups
  // (Other books, Christian media) appear only once the site knows it has some: a page of theirs opened directly
  // is shown before its group exists.
  const activeHeading = groupHeadingOf(groups, activeView)
  const placeKey = `${activeView}|${activeHeading ?? ''}`
  const [shownPlace, setShownPlace] = useState(placeKey)
  if (shownPlace !== placeKey) {
    setShownPlace(placeKey)
    if (activeHeading && !openHeadings.has(activeHeading)) {
      setOpenHeadings(new Set([...openHeadings, activeHeading]))
    }
  }

  function toggle(heading: string) {
    setOpenHeadings((current) => {
      const next = new Set(current)
      if (next.has(heading)) {
        next.delete(heading)
      } else {
        next.add(heading)
      }
      return next
    })
  }

  return (
    <nav id="side-navigation" className={isOpen ? 'side-nav is-open' : 'side-nav'} aria-label="Main">
      <div className="side-nav-inner">
        {groups.map((group, index) => {
          const isGroupOpen = !group.heading || openHeadings.has(group.heading)
          const entriesId = `side-nav-group-${index}`
          return (
            <div className="side-nav-group" key={group.heading ?? index}>
              {group.heading && (
                <button
                  type="button"
                  className="side-nav-heading"
                  aria-expanded={isGroupOpen}
                  aria-controls={entriesId}
                  onClick={() => toggle(group.heading as string)}
                >
                  <span className="side-nav-arrow" aria-hidden="true">
                    ▶
                  </span>
                  {group.heading}
                </button>
              )}
              <div id={entriesId} hidden={!isGroupOpen}>
                {group.entries.map((entry) => (
                  <div key={entry.view}>
                    <button
                      type="button"
                      className={entry.view === activeView ? 'side-nav-item active' : 'side-nav-item'}
                      aria-current={entry.view === activeView ? 'page' : undefined}
                      onClick={() => onNavigate(entry.view)}
                    >
                      {entry.label}
                    </button>
                    {entry.view === activeView && entry.under && <div className="side-nav-under">{entry.under}</div>}
                  </div>
                ))}
              </div>
            </div>
          )
        })}
      </div>
    </nav>
  )
}

export default SideNav
