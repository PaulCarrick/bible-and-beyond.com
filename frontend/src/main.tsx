import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import { domainTitle } from './domainTitle'
import { siteBrand } from './siteBrand'

// A domain with its own name shows it in the tab at once, not only after the site settings arrive.
// Not when the visitor came in through another address with its own name (?site=, siteBrand.ts): its name comes with
// the settings.
const ownTitle = domainTitle()
if (ownTitle !== null && siteBrand() === null) {
  document.title = ownTitle
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
