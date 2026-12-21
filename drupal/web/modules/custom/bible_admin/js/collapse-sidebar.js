/**
 * @file
 * Starts Drupal's Navigation sidebar collapsed on the first page after logging in (2026-12-21, the owner's
 * request). Navigation keeps the sidebar's state in localStorage and reads it when its behaviors attach, which
 * is after every script on the page has run, so setting it here is enough. The sidebar's own Expand button
 * opens it again, and that choice is kept until the next login.
 */
(() => {
  try {
    window.localStorage.setItem('Drupal.navigation.sidebarExpanded', 'false');
  }
  catch (error) {
    // Storage blocked: the sidebar keeps its usual state.
  }
})();
