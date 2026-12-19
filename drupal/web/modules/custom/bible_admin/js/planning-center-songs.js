/**
 * @file
 * The "Find songs" box of Planning Center Songs (PlanningCenterSongsForm.php): as you type, each of the lists keeps
 * (and the links from plans) only the items with every word typed (any case, any part of a word), so "amazing lead" finds Amazing Grace's lead
 * sheets. Items already chosen always stay in their list, so a choice is never lost while filtering. The options are
 * taken out of the list and put back rather than hidden, as Safari does not hide options. Enter in the box does not
 * send the form.
 *
 * After a download the page reloads with nothing chosen, so the next download starts afresh: each press of Download
 * sends a new token, the file comes back with a cookie holding it, and once the cookie is seen the choices and the
 * Find box are cleared and the page is loaded again (showing any items that could not be downloaded). If the answer
 * is a page instead (a problem), the browser shows that page as usual.
 */
(function (Drupal, once) {
  'use strict';

  function setUp(input) {
    const form = input.closest('form');
    const count = form.querySelector('[data-song-filter-count]');
    const lists = Array.from(form.querySelectorAll('select[data-song-list]')).map((select) => ({
      select,
      options: Array.from(select.options),
    }));
    // The links from plans are hidden rather than taken out; they cannot be chosen.
    const links = Array.from(form.querySelectorAll('[data-song-link]'));
    let timer = null;

    function apply() {
      const words = input.value.toLowerCase().split(/\s+/).filter(Boolean);
      let shown = 0;
      let total = 0;
      lists.forEach(({ select, options }) => {
        const keep = options.filter((option) => {
          total += 1;
          const matches = words.every((word) => option.textContent.toLowerCase().includes(word));
          if (matches) {
            shown += 1;
          }
          return matches || option.selected;
        });
        select.replaceChildren(...keep);
      });
      links.forEach((link) => {
        total += 1;
        const matches = words.every((word) => link.textContent.toLowerCase().includes(word));
        if (matches) {
          shown += 1;
        }
        link.hidden = !matches;
      });
      count.textContent = words.length
        ? (shown ? Drupal.t('Showing @shown of @total items.', { '@shown': shown, '@total': total }) : Drupal.t('Nothing matches.'))
        : '';
    }

    input.addEventListener('input', () => {
      clearTimeout(timer);
      timer = setTimeout(apply, 150);
    });
    input.addEventListener('keydown', (event) => {
      if (event.key === 'Enter') {
        event.preventDefault();
        clearTimeout(timer);
        apply();
      }
    });
    if (input.value) {
      apply();
    }

    const tokenField = form.querySelector('[data-song-download-token]');
    const cookieName = 'bible_admin_song_download';
    let poll = null;

    function cookieValue() {
      const found = document.cookie.split(';').map((part) => part.trim()).find((part) => part.startsWith(cookieName + '='));
      return found ? decodeURIComponent(found.slice(cookieName.length + 1)) : '';
    }

    function clearChoices() {
      lists.forEach(({ select, options }) => {
        options.forEach((option) => {
          option.selected = false;
        });
        select.replaceChildren(...options);
      });
      links.forEach((link) => {
        link.hidden = false;
      });
      input.value = '';
      count.textContent = '';
    }

    form.addEventListener('submit', (event) => {
      if (!tokenField || !event.submitter || event.submitter.name !== 'download') {
        return;
      }
      const token = Array.from(crypto.getRandomValues(new Uint8Array(12)), (byte) => byte.toString(16).padStart(2, '0')).join('');
      tokenField.value = token;
      clearInterval(poll);
      const started = Date.now();
      poll = setInterval(() => {
        if (cookieValue() === token) {
          clearInterval(poll);
          document.cookie = cookieName + '=; Max-Age=0; Path=/; SameSite=Strict';
          clearChoices();
          // A moment for the browser to take the file before the page is loaded again.
          setTimeout(() => window.location.replace(window.location.pathname + window.location.search), 800);
        }
        else if (Date.now() - started > 15 * 60 * 1000) {
          clearInterval(poll);
        }
      }, 500);
    });
  }

  Drupal.behaviors.bibleAdminPlanningCenterSongs = {
    attach(context) {
      once('bible-admin-song-filter', 'input[data-song-filter]', context).forEach(setUp);
    },
  };
})(Drupal, once);
