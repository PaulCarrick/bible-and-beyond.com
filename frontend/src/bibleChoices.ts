import { useEffect, useState } from 'react'
import { fetchTranslations, fetchYouVersionBibles } from './api'

export interface BibleChoice {
  code: string
  name: string
}

// The Bibles a verse popup can show a passage in (added 2026-12-04 at the owner's request): the site's own published
// Bibles and the YouVersion Bibles licensed to its app. Asked for once and shared by every window.
let choices: Promise<{ local: BibleChoice[]; youVersion: BibleChoice[] }> | null = null

function loadChoices() {
  if (!choices) {
    choices = Promise.all([
      fetchTranslations().catch(() => []),
      fetchYouVersionBibles(new AbortController().signal).catch(() => []),
    ]).then(([translations, youVersion]) => ({
      local: translations.filter((each) => each.source === 'local').map(({ code, name }) => ({ code, name })),
      youVersion: youVersion.map(({ code, name }) => ({ code, name })),
    }))
  }
  return choices
}

export function useBibleChoices() {
  const [found, setFound] = useState<{ local: BibleChoice[]; youVersion: BibleChoice[] }>({ local: [], youVersion: [] })
  useEffect(() => {
    let isCurrent = true
    loadChoices().then((loaded) => {
      if (isCurrent) {
        setFound(loaded)
      }
    })
    return () => {
      isCurrent = false
    }
  }, [])
  return found
}
