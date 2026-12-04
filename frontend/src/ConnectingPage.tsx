import { useEffect, useState } from 'react'
import { fetchConnectingItems } from './api'
import type { ConnectingItem } from './api'

// Connect (added 2026-12-04 at the owner's request, first as "Connecting"; split from the church finder the same day):
// the connections set on the Drupal "Connecting" page, ways to get help or connect with others (a recovery group, a
// crisis line, a ministry...), each a name, a description written in the admin editor (cleaned by the server) and a
// link opening in a new tab.
function ConnectingPage() {
  const [items, setItems] = useState<ConnectingItem[] | null>(null)
  const [itemsProblem, setItemsProblem] = useState('')
  useEffect(() => {
    let isCurrent = true
    fetchConnectingItems()
      .then((loaded) => isCurrent && setItems(loaded))
      .catch(() => isCurrent && setItemsProblem('The list could not be loaded just now. Please try again later.'))
    return () => {
      isCurrent = false
    }
  }, [])

  return (
    <div className="welcome connecting-page">
      <h1>Connect</h1>
      <p>Ways to get help, or to connect with other Christians. Each link opens in a new tab.</p>

      {itemsProblem && <p className="error">{itemsProblem}</p>}
      {items === null && !itemsProblem && <p>Loading…</p>}
      {items !== null && items.length === 0 && <p>There is nothing listed here at the moment.</p>}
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

    </div>
  )
}

function hostOf(address: string): string {
  try {
    return new URL(address).hostname.replace(/^www\./, '')
  } catch {
    return address
  }
}

export default ConnectingPage
