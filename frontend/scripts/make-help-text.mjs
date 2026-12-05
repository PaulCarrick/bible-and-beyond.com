// Run after `vite build`. Writes the Help page as plain text, dist/help-text.txt (and dist/help-text-login-required.txt,
// the page as it reads when Login required is on), for the site-help chatbot (ml-service/site_help_chat.py), which
// answers only from it. Made from the page itself (rendered without a browser), so the chatbot stays as true as the
// Help page. The Help page is public, so these files are too.
import { writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

const frontendFolder = join(dirname(fileURLToPath(import.meta.url)), '..')
const distFolder = join(frontendFolder, 'dist')
const siteName = (process.env.SITE_NAME || '').trim() || 'this site'
const siteHost = (process.env.SITE_ORIGIN || '').trim().replace(/^https?:\/\//, '').replace(/\/+$/, '') || 'this site'

// The page reads the address it is opened at; there is none here.
globalThis.window = { location: { hostname: siteHost, host: siteHost, origin: '', pathname: '/help', search: '' } }

const server = await createServer({ root: frontendFolder, logLevel: 'error', server: { middlewareMode: true }, appType: 'custom' })
try {
  const HelpPage = (await server.ssrLoadModule('/src/HelpPage.tsx')).default
  for (const [file, loginRequired] of [['help-text.txt', false], ['help-text-login-required.txt', true]]) {
    const html = renderToStaticMarkup(createElement(HelpPage, {
      translations: [], onNavigate: () => {}, hasMusic: true, hasMaps: true, hasCommentaries: true,
      loginRequired, hasApostlesCreed: true, siteTitle: siteName, offersPlanningCenter: true,
    }))
    writeFileSync(join(distFolder, file), toText(html))
  }
  console.log('help text: written for the chatbot')
} finally {
  await server.close()
}

// The page's words, with headings and list points kept, and no pictures, buttons' markup or scripts.
function toText(html) {
  return html
    .replace(/<(script|style)[\s\S]*?<\/\1>/gi, '')
    .replace(/<img[^>]*alt="([^"]*)"[^>]*>/gi, '')
    .replace(/<h([1-4])[^>]*>/gi, (_, level) => `\n\n${'#'.repeat(Number(level))} `)
    .replace(/<\/h[1-4]>/gi, '\n')
    .replace(/<li[^>]*>/gi, '\n- ')
    .replace(/<(p|div|section|ul|ol|figure|figcaption|table|tr|br)[^>]*>/gi, '\n')
    .replace(/<\/(p|div|section|ul|ol|figure|figcaption|table|tr)>/gi, '\n')
    .replace(/<[^>]+>/g, '')
    .replace(/&nbsp;/g, ' ').replace(/&rsquo;/g, '’').replace(/&lsquo;/g, '‘').replace(/&ldquo;/g, '“').replace(/&rdquo;/g, '”')
    .replace(/&mdash;/g, '—').replace(/&ndash;/g, '–').replace(/&hellip;/g, '…').replace(/&middot;/g, '·')
    .replace(/&#x27;|&#39;/g, "'").replace(/&quot;/g, '"').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&')
    .replace(/[ \t]+/g, ' ')
    .replace(/ *\n */g, '\n')
    .replace(/\n{3,}/g, '\n\n')
    .trim() + '\n'
}
