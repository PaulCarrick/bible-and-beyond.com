/**
 * @file
 * The "Find songs" box of Planning Center Songs (PlanningCenterSongsForm.php): as you type, each of the lists keeps
 * only the items with every word typed (any case, any part of a word), so "amazing lead" finds Amazing Grace's lead
 * sheets. Items already chosen always stay in their list, so a choice is never lost while filtering. The options are
 * taken out of the list and put back rather than hidden, as Safari does not hide options. Enter in the box does not
 * send the form.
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
  }

  Drupal.behaviors.bibleAdminPlanningCenterSongs = {
    attach(context) {
      once('bible-admin-song-filter', 'input[data-song-filter]', context).forEach(setUp);
    },
  };
})(Drupal, once);
