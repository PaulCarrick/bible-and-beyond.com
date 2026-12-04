import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { fetchConnectingItems, findChurches } from './api'
import type { ChurchFinderAnswer, ConnectingItem, FoundChurch } from './api'

// Connecting (added 2026-12-04 at the owner's request): the places where visitors can get help or connect, set on
// the Drupal "Connecting" page (each a name, a description written in the admin editor, cleaned by the server, and a
// link opening in a new tab), and under them the church finder: a city or ZIP code, and Google's Gemini suggests
// mainstream Protestant churches near it (only those: the server's instructions and a check on the server both keep
// out the groups the owner named, and Catholic and Orthodox churches).
function ConnectingPage() {
  const [items, setItems] = useState<ConnectingItem[] | null>(null)
  const [itemsProblem, setItemsProblem] = useState('')
  const [place, setPlace] = useState('')
  const [isFinding, setIsFinding] = useState(false)
  const [answer, setAnswer] = useState<ChurchFinderAnswer | null>(null)
  const [problem, setProblem] = useState('')

  useEffect(() => {
    let isCurrent = true
    fetchConnectingItems()
      .then((loaded) => isCurrent && setItems(loaded))
      .catch(() => isCurrent && setItemsProblem('The places could not be loaded just now. Please try again later.'))
    return () => {
      isCurrent = false
    }
  }, [])

  async function find(event: FormEvent) {
    event.preventDefault()
    if (!place.trim() || isFinding) {
      return
    }
    setIsFinding(true)
    setProblem('')
    setAnswer(null)
    try {
      setAnswer(await findChurches(place))
    } catch (error) {
      setProblem(error instanceof Error ? error.message : 'The church finder could not answer just now.')
    } finally {
      setIsFinding(false)
    }
  }

  return (
    <div className="welcome connecting-page">
      <h1>Connecting</h1>
      <p>Places where you can get help, or connect with other Christians. Each link opens in a new tab.</p>

      {itemsProblem && <p className="error">{itemsProblem}</p>}
      {items === null && !itemsProblem && <p>Loading…</p>}
      {items !== null && items.length === 0 && <p>There are no places listed at the moment.</p>}
      {items !== null && items.length > 0 && (
        <ul className="connecting-list">
          {items.map((item) => (
            <li key={item.id} className="connecting-item">
              <h2>
                <a href={item.address} target="_blank" rel="noopener noreferrer" title={`Open ${item.name} in a new tab`}>
                  {item.name}
                </a>
              </h2>
              {item.description_html && (
                <div className="connecting-description note-body" dangerouslySetInnerHTML={{ __html: item.description_html }} />
              )}
              <p className="connecting-link">
                <a href={item.address} target="_blank" rel="noopener noreferrer">
                  {hostOf(item.address)} (opens in a new tab)
                </a>
              </p>
            </li>
          ))}
        </ul>
      )}

      <section className="church-finder" aria-labelledby="church-finder-heading">
        <h2 id="church-finder-heading">Find a church near you</h2>
        <p>
          Type a city or a ZIP code, and an AI (Google’s Gemini) looks up churches near it with Google Search. Only mainstream Protestant
          churches are listed, such as Baptist, Methodist, Presbyterian, Lutheran, Anglican, Pentecostal and
          non-denominational churches.
        </p>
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
                <h3>Churches near {answer.place || place}</h3>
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

function hostOf(address: string): string {
  try {
    return new URL(address).hostname.replace(/^www\./, '')
  } catch {
    return address
  }
}

export default ConnectingPage
