import { useState } from 'react'
import type { FormEvent } from 'react'
import { trackEvent } from './analytics'
import { findChurches } from './api'
import type { ChurchFinderAnswer, FoundChurch } from './api'

// Find a church (added 2026-12-04 at the owner's request, first under the Connecting page; a page of its own the same
// day): a city or ZIP code, and Google's Gemini, grounded in Google Search, suggests mainstream Protestant churches
// near it (church_finder.py keeps out the groups the owner named, and Catholic and Orthodox churches). A church with
// no website links to a Google search for it.
function ChurchFinderPage() {
  const [place, setPlace] = useState('')
  const [isFinding, setIsFinding] = useState(false)
  const [answer, setAnswer] = useState<ChurchFinderAnswer | null>(null)
  const [problem, setProblem] = useState('')

  async function find(event: FormEvent) {
    event.preventDefault()
    if (!place.trim() || isFinding) {
      return
    }
    setIsFinding(true)
    setProblem('')
    setAnswer(null)
    try {
      const found = await findChurches(place)
      setAnswer(found)
      // Counted for Analytics without the place typed: only how many churches were listed.
      trackEvent('church_search_completed', { church_count: found.churches.length })
    } catch (error) {
      setProblem(error instanceof Error ? error.message : 'The church finder could not answer just now.')
    } finally {
      setIsFinding(false)
    }
  }

  return (
    <div className="welcome connecting-page">
      <section className="church-finder" aria-labelledby="church-finder-heading">
        <h1 id="church-finder-heading">Find a church</h1>
        <p>Type a city or a ZIP code.</p>
        <form className="church-finder-form" onSubmit={find}>
          <label htmlFor="church-finder-place">City or ZIP code</label>
          <input
            id="church-finder-place"
            type="text"
            value={place}
            maxLength={100}
            autoComplete="address-level2"
            placeholder="Such as Tacoma, WA or 98101"
            onChange={(event) => setPlace(event.target.value)}
          />
          <button type="submit" className="primary-button" disabled={isFinding || !place.trim()}>
            {isFinding ? 'Looking…' : 'Find churches'}
          </button>
        </form>
        <p className="church-finder-note">
          Up to 25 churches are listed; in a big city, a neighborhood or ZIP code (such as “Ballard, Seattle” or 98117)
          gives the churches closest to you. These suggestions come from an AI and may be out of date or wrong. Please check with a church (its website or
          a phone call) before you go.
        </p>
        {problem && <p className="error" role="alert">{problem}</p>}
        {answer && (
          <div className="church-finder-results" aria-live="polite">
            {answer.churches.length === 0 ? (
              <p>No churches were found for that place. Try a nearby city, or a ZIP code.</p>
            ) : (
              <>
                <h2>Churches near {answer.place || place}</h2>
                <ul className="church-finder-list">
                  {answer.churches.map((church) => (
                    <li key={`${church.name}-${church.address}`}>
                      <strong>
                        {church.website ? (
                          <a href={church.website} target="_blank" rel="noopener noreferrer nofollow">
                            {church.name}
                          </a>
                        ) : (
                          // No website from the AI (it often leaves the later ones empty): a Google search for the
                          // church by its name and address, where its own site is nearly always the first result.
                          <a
                            href={searchAddress(church)}
                            target="_blank"
                            rel="noopener noreferrer nofollow"
                            title={`Search Google for ${church.name}`}
                          >
                            {church.name}
                          </a>
                        )}
                      </strong>
                      {!church.website && <span className="church-finder-denomination"> (search)</span>}
                      {church.denomination && <span className="church-finder-denomination"> · {church.denomination}</span>}
                      {church.address && <div className="church-finder-address">{church.address}</div>}
                    </li>
                  ))}
                </ul>
              </>
            )}
          </div>
        )}
      </section>
    </div>
  )
}

function searchAddress(church: FoundChurch): string {
  return `https://www.google.com/search?q=${encodeURIComponent([church.name, church.address].filter(Boolean).join(' '))}`
}

export default ChurchFinderPage
