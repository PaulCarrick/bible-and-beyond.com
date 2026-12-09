// Google Analytics 4 (added 2026-12-09 at the owner's request, to see which visits come from the Google Ads and what
// they do). index.html loads it only on the live site and only once a measurement ID is filled in; everywhere else
// these do nothing. The site sends its own page views, one per page shown, because it changes pages without
// reloading and tidies its address (which GA4's automatic "history change" page views would count again).

declare global {
  interface Window {
    analyticsMeasurementId?: string
    gtag?: (...args: unknown[]) => void
  }
}

// The parts of an address that say where a visit came from (Google Ads' auto-tagging and campaign links). Every other
// part of the query is left out of what Analytics sees: emailed links carry tokens (?reset=, ?verify=, ?unsubscribe=,
// ?two-step=, ...), and a search's words must never be sent.
const CAMPAIGN_PARAMETERS = /^(gclid|gbraid|wbraid|gad_source|gad_campaignid|utm_[a-z_]+)$/

export function campaignQuery(search: string): string {
  const kept = new URLSearchParams()
  new URLSearchParams(search).forEach((value, name) => {
    if (CAMPAIGN_PARAMETERS.test(name)) {
      kept.append(name, value)
    }
  })
  const query = kept.toString()
  return query ? `?${query}` : ''
}

function measurementId(): string {
  return typeof window.gtag === 'function' ? window.analyticsMeasurementId ?? '' : ''
}

export function trackPageView() {
  const id = measurementId()
  if (!id) {
    return
  }
  window.gtag!('event', 'page_view', {
    send_to: id,
    page_location: `${window.location.origin}${window.location.pathname}${campaignQuery(window.location.search)}`,
    page_title: document.title,
  })
}

// An event with no personal details: only fixed words and counts go in `details`.
export function trackEvent(name: string, details: Record<string, string | number> = {}) {
  const id = measurementId()
  if (id) {
    window.gtag!('event', name, { send_to: id, ...details })
  }
}
