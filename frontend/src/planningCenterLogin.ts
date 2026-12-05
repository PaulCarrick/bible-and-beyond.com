import { planningCenterStartAddress } from './api'

// Log in with Planning Center (2026-12-05): the result Planning Center's sign-in comes back with, as
// ?planning-center=... on the page's address (read once by App.tsx, then taken out of the address).
export function readPlanningCenterResult(): string {
  const result = new URLSearchParams(window.location.search).get('planning-center') ?? ''
  return /^[a-z-]{2,30}$/.test(result) ? result : ''
}

// What each result says (none for "logged-in" and "two-step", which the pages handle themselves).
export const planningCenterMessages: Record<string, { text: string; isError: boolean }> = {
  connected: { text: 'Your account is now connected to Planning Center. From now on you can use Log in with Planning Center.', isError: false },
  'not-connected': {
    text: 'Planning Center signed you in, but no account on this site is connected to your Planning Center account yet. Log in with your email address (or phone or username) and password, then choose Connect Planning Center on Account settings. If you have no account here, please ask the site\'s administrators.',
    isError: true,
  },
  cancelled: { text: 'Logging in with Planning Center was cancelled.', isError: true },
  expired: { text: 'That Planning Center sign-in took too long, or was started in another browser. Please try again.', isError: true },
  failed: { text: 'Planning Center could not log you in just now. Please try again, or log in with your password.', isError: true },
  'wrong-church': { text: 'That Planning Center account belongs to another church, so it cannot log in here.', isError: true },
  closed: { text: 'This account was closed. To reopen it, please ask us through the Contact page.', isError: true },
  'no-login': { text: 'This account cannot log in. Please ask the site\'s administrators.', isError: true },
  'two-step-impossible': {
    text: 'Your account uses two-step login, but we have no confirmed email address or textable phone number to send the link to. Please ask the site\'s administrators to turn two-step login off for your account.',
    isError: true,
  },
  'not-set-up': { text: 'Logging in with Planning Center is not set up on this site.', isError: true },
  'log-in-first': { text: 'Please log in first, then connect Planning Center on Account settings.', isError: true },
  taken: { text: 'That Planning Center account is already connected to another account on this site.', isError: true },
}

// Sends the browser to Planning Center to sign in: to log in, or (logged in) to connect this account.
export function goToPlanningCenter(purpose: 'login' | 'connect') {
  window.location.href = planningCenterStartAddress(purpose)
}
