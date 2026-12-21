// Other web addresses (bible.orcas.church, community.orcas.church) lead to this same site with their own name and
// pictures (see "Site addresses" in CLAUDE.md). nginx sends each to this site with ?site=<marker>, and the marker
// stays in the address of every page, so the look follows the address the visitor came in on; the accounts, logins
// and pages are this site's own. No marker: the site as always.
const MARKER = /^[a-z0-9][a-z0-9-]{0,39}$/

function readMarker(): string | null {
  const value = new URLSearchParams(window.location.search).get('site')?.trim().toLowerCase() ?? ''
  return MARKER.test(value) ? value : null
}

// Read once, when the page loads: the address bar is rewritten later, always with the marker kept.
const marker = readMarker()

// The marker of the address the visitor came in on, or null for the site's own look.
export function siteBrand(): string | null {
  return marker
}

// An address on this site with the marker added to its query (the address as given without one).
export function withSiteBrand(address: string): string {
  if (marker === null) {
    return address
  }
  const hashAt = address.indexOf('#')
  const hash = hashAt >= 0 ? address.slice(hashAt) : ''
  const withoutHash = hashAt >= 0 ? address.slice(0, hashAt) : address
  const queryAt = withoutHash.indexOf('?')
  const path = queryAt >= 0 ? withoutHash.slice(0, queryAt) : withoutHash
  const parameters = new URLSearchParams(queryAt >= 0 ? withoutHash.slice(queryAt + 1) : '')
  parameters.set('site', marker)
  return `${path}?${parameters}${hash}`
}
