<?php

declare(strict_types=1);

namespace Drupal\bible_admin;

use Drupal\Component\Utility\Html;

/**
 * A box that filters an admin list as you type (added 2026-12-02 at the owner's request: Christian music, Maps,
 * Other books, Scheduled tasks and Verse a day pictures "work like the site users page"). It looks like Site users'
 * search (a "... contains:" box, Search, Show all) but filters in the browser, since these lists are not paged
 * (js/list-filter.js): every table with the class bible-admin-filterable on the page keeps the rows that have every
 * word typed, in any case, and the words are kept in the address (?query=) so a reload or Back keeps the filter.
 */
class ListFilter {

  /**
   * The CSS class a table needs to be filtered.
   */
  public const TABLE_CLASS = 'bible-admin-filterable';

  /**
   * The filter box. $label is what it searches, such as "Title, author or id contains".
   */
  public static function element(string $label): array {
    $query = mb_substr(trim((string) \Drupal::request()->query->get('query', '')), 0, 200);
    return [
      '#type' => 'inline_template',
      '#template' => '<form class="bible-admin-list-filter" method="get" role="search" data-list-filter>'
        . '<label for="{{ id }}">{{ label }}:</label> '
        . '<input type="search" id="{{ id }}" name="query" value="{{ query }}" size="30" maxlength="200" class="form-search form-element" autocomplete="off"> '
        . '<button type="submit" class="button">{{ search }}</button> '
        . '<a href="?" data-list-filter-clear{% if not query %} hidden{% endif %}>{{ all }}</a>'
        . '<p class="bible-admin-list-filter-count" data-list-filter-count role="status" aria-live="polite"></p>'
        . '</form>',
      '#context' => [
        'id' => Html::getUniqueId('bible-admin-list-filter'),
        'label' => $label,
        'query' => $query,
        'search' => t('Search'),
        'all' => t('Show all'),
      ],
      '#attached' => ['library' => ['bible_admin/list_filter']],
      '#cache' => ['contexts' => ['url.query_args:query']],
    ];
  }

}
