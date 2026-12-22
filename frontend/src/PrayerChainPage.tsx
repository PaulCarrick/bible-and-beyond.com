import { useEffect, useState } from 'react'
import { fetchPrayerChain, type PrayerChainRequest } from './api'
import { isOlderThanSixMonths } from './currentPrayers'

// Prayer Chain (added 2026-12-22): the Prayer Chain's requests, read from Planning Center each time the page is
// opened and shown only to a member of the Prayer Chain whose account may see them (planning_center_prayers.py on the
// server decides). Read only. The page is mounted only while it is shown, so the requests do not stay behind it.
function PrayerChainPage() {
  const [requests, setRequests] = useState<PrayerChainRequest[] | null>(null)
  const [errorMessage, setErrorMessage] = useState('')

  useEffect(() => {
    const robots = document.createElement('meta')
    robots.name = 'robots'
    robots.content = 'noindex'
    document.head.appendChild(robots)
    return () => robots.remove()
  }, [])

  useEffect(() => {
    let isCurrent = true
    fetchPrayerChain()
      .then((found) => {
        if (isCurrent) {
          setRequests(found.filter((request) => !isOlderThanSixMonths([request.date])))
        }
      })
      .catch((error) => {
        if (isCurrent) {
          setErrorMessage(error instanceof Error ? error.message : 'The requests could not be loaded.')
        }
      })
    return () => {
      isCurrent = false
    }
  }, [])

  return (
    <div className="prayer-chain">
      <h1>Prayer Chain</h1>
      {errorMessage && <p className="error">{errorMessage}</p>}
      {requests === null && !errorMessage && <p>Loading…</p>}
      {requests !== null && (
        <p>
          Prayer requests for the Prayer Chain, newest first, from the last six months. Only members of the Prayer Chain can see them. Please keep
          them private.
        </p>
      )}
      {requests !== null && requests.length === 0 && <p>There are no requests now.</p>}
      {requests?.map((request) => (
        <article key={request.id} className="note">
          <p className="prayer-chain-heading">
            <strong>{request.name || 'No name given'}</strong>
            {request.date && ` · ${new Date(request.date).toLocaleDateString(undefined, { dateStyle: 'medium' })}`}
          </p>
          <p className="prayer-chain-text">{request.text}</p>
        </article>
      ))}
    </div>
  )
}

export default PrayerChainPage
