/**
 * @file
 * The filter box of an admin list (ListFilter.php): keeps the rows of every table.bible-admin-filterable on the page
 * that have every word typed (any case, any part of a word), as you type and on Search, and keeps the words in the
 * address (?query=). The Operations cells are left out of the match. A closed section holding a match is opened.
 */
(function (Drupal, once) {
  'use strict';

  function rowText(row) {
    return Array.from(row.cells)
      .filter((cell) => !cell.querySelector('.dropbutton-wrapper, .dropbutton, [data-list-filter-skip]'))
      .map((cell) => cell.textContent)
      .join(' ')
      .toLowerCase();
  }

  function setUp(form) {
    const input = form.querySelector('input[name="query"]');
    const clear = form.querySelector('[data-list-filter-clear]');
    const count = form.querySelector('[data-list-filter-count]');
    const tables = Array.from(document.querySelectorAll('table.bible-admin-filterable'));
    let timer = null;

    function apply() {
      const words = input.value.toLowerCase().split(/\s+/).filter(Boolean);
      let shown = 0;
      let total = 0;
      tables.forEach((table) => {
        let tableShown = 0;
        table.querySelectorAll('tbody > tr').forEach((row) => {
          // Drupal's "nothing here" row of an empty table is left alone.
          if (row.querySelector('td.empty, td[colspan]') && row.cells.length === 1) {
            return;
          }
          total += 1;
          const text = rowText(row);
          const keep = words.every((word) => text.includes(word));
          row.hidden = !keep;
          if (keep) {
            shown += 1;
            tableShown += 1;
          }
        });
        const section = table.closest('details');
        if (section && words.length && tableShown) {
          section.open = true;
        }
      });
      clear.hidden = !words.length;
      count.textContent = words.length
        ? (shown ? Drupal.t('Showing @shown of @total.', { '@shown': shown, '@total': total }) : Drupal.t('Nothing matches.'))
        : '';
    }

    function remember() {
      const address = new URL(window.location.href);
      if (input.value.trim()) {
        address.searchParams.set('query', input.value.trim());
      }
      else {
        address.searchParams.delete('query');
      }
      window.history.replaceState(window.history.state, '', address);
    }

    input.addEventListener('input', () => {
      clearTimeout(timer);
      timer = setTimeout(() => {
        apply();
        remember();
      }, 150);
    });
    form.addEventListener('submit', (event) => {
      event.preventDefault();
      apply();
      remember();
    });
    clear.addEventListener('click', (event) => {
      event.preventDefault();
      input.value = '';
      apply();
      remember();
      input.focus();
    });
    apply();
  }

  Drupal.behaviors.bibleAdminListFilter = {
    attach(context) {
      once('bible-admin-list-filter', 'form[data-list-filter]', context).forEach(setUp);
    },
  };
})(Drupal, once);
