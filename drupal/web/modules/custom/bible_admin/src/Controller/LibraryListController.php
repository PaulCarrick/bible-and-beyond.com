<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Controller;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\bible_admin\EditLink;
use Drupal\bible_admin\Form\LibraryOrderForm;
use Drupal\bible_admin\ListFilter;
use Drupal\Core\Controller\ControllerBase;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;

/**
 * The list of commentaries, devotionals or Other books ({collection}), with Publish, Hide, Edit, Delete and Refresh.
 */
class LibraryListController extends ControllerBase {

  /**
   * What differs between the two collections.
   */
  public const COLLECTIONS = [
    'commentaries' => ['kind' => 'commentary', 'title' => 'Commentaries', 'one' => 'commentary', 'counted' => 'Notes', 'detail' => 'Short name'],
    'devotionals' => ['kind' => 'devotional', 'title' => 'Devotionals', 'one' => 'devotional', 'counted' => 'Readings', 'detail' => 'Author'],
    'books' => ['kind' => 'book', 'title' => 'Other resources', 'one' => 'resource', 'counted' => 'Chapters', 'detail' => 'Author'],
  ];

  /**
   * The collections whose list is put in order by dragging (LibraryOrderForm): add 'devotionals' or 'commentaries'
   * to give them the same.
   */
  public const ORDERED = ['books', 'devotionals', 'commentaries'];

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function title(string $collection): string {
    return self::COLLECTIONS[$collection]['title'];
  }

  public function build(string $collection): array {
    $about = self::COLLECTIONS[$collection];
    $build = [
      '#cache' => ['max-age' => 0],
      'intro' => [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => match ($collection) {
          'commentaries' => $this->t('The commentaries on the public site. A hidden one disappears from the site everywhere (the lists, search, the reader and the Commentaries window) until you publish it again. Refresh downloads one of the known commentaries again from its source (several minutes, in the background); an uploaded one is replaced by uploading its file again.'),
          'books' => $this->t('The Other resources on the public site, read a chapter at a time (with no daily emails). A hidden one disappears from the site until you publish it again. Load or Refresh downloads one of the known books from Project Gutenberg in the background; an uploaded one is replaced by uploading its file again.'),
          default => $this->t('The devotionals on the public site. A hidden one disappears from the site, and its daily emails pause until you publish it again. Refresh downloads one of the known devotionals again from its source; an uploaded one is replaced by uploading its file again. Deleting one also stops its daily emails.'),
        },
      ],
      'upload' => [
        '#type' => 'link',
        '#title' => $this->t('Upload a @one', ['@one' => $about['one']]),
        '#url' => Url::fromRoute('bible_admin.library_upload', ['collection' => $collection]),
        '#attributes' => ['class' => ['button', 'button--primary', 'button--small']],
        '#prefix' => '<p>',
        '#suffix' => '</p>',
      ],
    ];

    try {
      $items = $this->manager->listLibrary($about['kind']);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return $build;
    }

    $isRefreshing = FALSE;
    $rows = [];
    foreach ($items as $item) {
      $change = fn (string $action) => Url::fromRoute('bible_admin.library_change', ['collection' => $collection, 'action' => $action, 'item_id' => $item['id']]);
      $links = [];
      if ($item['loaded']) {
        $links[] = $item['is_published']
          ? ['title' => $this->t('Hide'), 'url' => $change('unpublish')]
          : ['title' => $this->t('Publish'), 'url' => $change('publish')];
      }
      $refresh = $item['refresh'];
      $running = $refresh !== NULL && in_array($refresh['state'], ['starting', 'running'], TRUE);
      $isRefreshing = $isRefreshing || $running;
      if ($item['refreshable'] && !$running) {
        $links[] = ['title' => $item['loaded'] ? $this->t('Refresh') : $this->t('Load'), 'url' => $change('refresh')];
      }
      if ($item['loaded']) {
        $links[] = ['title' => $this->t('Edit'), 'url' => Url::fromRoute('bible_admin.library_edit', ['collection' => $collection, 'item_id' => $item['id']])];
        $links[] = ['title' => $this->t('Delete'), 'url' => $change('delete')];
      }

      $status = !$item['loaded'] ? $this->t('Not loaded') : ($item['is_published'] ? $this->t('Published') : $this->t('Hidden'));
      if ($refresh !== NULL) {
        $status = match ($refresh['state']) {
          'starting', 'running' => $this->t('@status. Refreshing: @message', ['@status' => $status, '@message' => $refresh['message']]),
          'failed' => $this->t('@status. The last refresh failed: @message', ['@status' => $status, '@message' => $refresh['message']]),
          default => $this->t('@status. @message', ['@status' => $status, '@message' => $refresh['message']]),
        };
      }
      // An Other book has its own address on the site, which opens its reader (for a link from an FAQ note,
      // another site or a bookmark).
      // An audio book (2026-12-03): marked under the name. The name opens Edit for a loaded item (2026-12-21).
      $small = implode(' · ', array_filter([
        $collection === 'books' ? 'Link: /books?book=' . $item['id'] : '',
        !empty($item['has_audio']) ? '🎧 Has an audio book' : '',
      ]));
      $name = $item['loaded']
        ? ['data' => EditLink::title((string) $item['name'], Url::fromRoute('bible_admin.library_edit', ['collection' => $collection, 'item_id' => $item['id']]), $small)]
        : ['data' => ['name' => ['#plain_text' => $item['name']], 'small' => $small === '' ? [] : ['#type' => 'html_tag', '#tag' => 'small', '#value' => $small, '#prefix' => '<br>']]];
      $rows[$item['id']] = [
        $name,
        ['data' => ['#plain_text' => $item['detail']]],
        ['data' => ['#plain_text' => $item['refreshable'] ? $item['source_name'] : $this->t('@source (uploaded)', ['@source' => $item['source_name']])]],
        ['data' => ['#plain_text' => number_format((int) $item['count'])]],
        ['data' => ['#plain_text' => (string) $status]],
        ['data' => ['#type' => 'operations', '#links' => $links]],
      ];
    }

    if ($collection === 'books') {
      $build['links_help'] = [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $this->t('Under each book is its link: put it after the site\'s address, for example https://bible-and-beyond.com/books?book=apostles-creed, to open that book. In an FAQ note, such a link opens the book in a new tab.'),
      ];
    }
    // Other books: a box that filters the list (and the Kindle books) as you type (ListFilter; 2026-12-02).
    if ($collection === 'books') {
      $build['filter'] = ListFilter::element((string) $this->t('Name, author or id contains'));
    }
    $header = [
      $this->t('Name'),
      $this->t($about['detail']),
      $this->t('Source'),
      $this->t($about['counted']),
      $this->t('Status'),
      ['data' => $this->t('Operations'), 'data-no-sort' => 'true'],
    ];
    // Other resources (2026-12-04): dragged into the order the site lists them by (LibraryOrderForm), instead of
    // sorting by a heading. The known books not loaded yet have no place in that order: a table of their own.
    if (in_array($collection, self::ORDERED, TRUE)) {
      $loaded = array_column($items, 'loaded', 'id');
      $ordered = array_filter($rows, static fn($id): bool => !empty($loaded[$id]), ARRAY_FILTER_USE_KEY);
      $notLoaded = array_diff_key($rows, $ordered);
      $build['order_help'] = [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $this->t('The site lists them in this order. To change it, drag a row by the arrows at its left (⬍) to its new place, or click those arrows and use the Up and Down arrow keys, then press <em>Save the order</em>.'),
      ];
      $build['table'] = $this->formBuilder()->getForm(LibraryOrderForm::class, $about['kind'], $header, array_map(
        static fn(array $cells): array => array_map(static fn($cell) => is_array($cell) && isset($cell['data']) ? $cell['data'] : ['#plain_text' => (string) $cell], $cells),
        $ordered,
      ), $collection === 'books');
      if ($notLoaded) {
        $build['not_loaded'] = [
          '#type' => 'table',
          '#caption' => $this->t('Known ones not loaded yet (Load adds one at the foot of the list)'),
          '#header' => $header,
          '#rows' => array_values($notLoaded),
          '#attributes' => ['class' => $collection === 'books' ? [ListFilter::TABLE_CLASS] : []],
        ];
      }
    }
    else {
      $build['table'] = [
        '#type' => 'table',
        '#header' => $header,
        '#rows' => array_values($rows),
        // Click a header to sort by it (js/sortable-table.js): again to reverse, a third time to clear.
        '#attributes' => ['class' => array_merge(['bible-admin-sortable'], $collection === 'books' ? [ListFilter::TABLE_CLASS] : [])],
        '#attached' => ['library' => ['bible_admin/sortable_table']],
        '#empty' => $this->t('There are none.'),
      ];
    }

    // Several files at once (devotionals and books). Not while a refresh runs: the page then reloads itself
    // every 15 seconds, which would cut off an upload.
    if ($collection !== 'commentaries') {
      $build['bulk'] = $isRefreshing
        ? ['#markup' => '<p>' . $this->t('Uploading several files at once is possible again when the refresh has finished.') . '</p>']
        : BulkUploadController::area($collection);
      $build['bulk']['#weight'] = -5;
      $build['intro']['#weight'] = -10;
      $build['upload']['#weight'] = -8;
    }

    // While a refresh runs, the page reloads itself every 15 seconds to show how it is going.
    if ($isRefreshing) {
      $build['#attached']['html_head'][] = [
        ['#tag' => 'meta', '#attributes' => ['http-equiv' => 'refresh', 'content' => '15']],
        'bible_admin_library_refresh',
      ];
      $build['refreshing'] = [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $this->t('A refresh is running; this page shows its progress every 15 seconds. You can leave the page: it carries on.'),
        '#weight' => -1,
      ];
    }
    if ($collection === 'devotionals' || $collection === 'books') {
      $build['kindle'] = $this->kindleBooks($collection);
    }
    return $build;
  }

  /**
   * The Kindle books of the Devotionals or the Other books (2026-11-19): links to Amazon's Kindle web reader, shown on
   * the site with the others, each with an optional picture.
   */
  private function kindleBooks(string $collection): array {
    $section = [
      '#type' => 'details',
      '#title' => $this->t('Kindle books'),
      // Closed to start (2026-12-02, the owner's request); its title says how many there are.
      '#open' => FALSE,
      '#weight' => 50,
      'intro' => [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $this->t('Books read in Amazon’s Kindle web reader, listed on the site with these. Only the link is kept: each reader opens it with their own Amazon account, so it works for those who have the book in their own Kindle library.'),
      ],
      'add' => [
        '#type' => 'link',
        '#title' => $this->t('Add a Kindle book'),
        '#url' => Url::fromRoute('bible_admin.kindle_book_add', ['collection' => $collection]),
        '#attributes' => ['class' => ['button', 'button--small']],
        '#prefix' => '<p>',
        '#suffix' => '</p>',
      ],
    ];
    try {
      $books = $this->manager->listKindleBooks($collection);
    }
    catch (BibleManagerException $exception) {
      $section['error'] = ['#markup' => '<p>' . $this->t('The Kindle books could not be read: @message', ['@message' => $exception->getMessage()]) . '</p>'];
      return $section;
    }
    $rows = [];
    foreach ($books as $book) {
      $rows[] = [
        ['data' => EditLink::title((string) $book['title'], Url::fromRoute('bible_admin.kindle_book_edit', ['collection' => $collection, 'book_id' => $book['id']]))],
        $book['author'] ?: '—',
        ['data' => ['#type' => 'link', '#title' => $this->t('Open'), '#url' => Url::fromUri($book['address']), '#attributes' => ['target' => '_blank', 'rel' => 'noopener noreferrer']]],
        $book['cover'] ? $this->t('Yes') : $this->t('No'),
        $book['is_published'] ? $this->t('Shown') : $this->t('Hidden'),
        ['data' => ['#type' => 'operations', '#links' => [
          'edit' => ['title' => $this->t('Edit'), 'url' => Url::fromRoute('bible_admin.kindle_book_edit', ['collection' => $collection, 'book_id' => $book['id']])],
          'delete' => ['title' => $this->t('Delete'), 'url' => Url::fromRoute('bible_admin.kindle_book_delete', ['collection' => $collection, 'book_id' => $book['id']])],
        ]]],
      ];
    }
    $section['table'] = [
      '#type' => 'table',
      '#attributes' => ['class' => $collection === 'books' ? [ListFilter::TABLE_CLASS] : []],
      '#header' => [$this->t('Title'), $this->t('Author'), $this->t('Link'), $this->t('Picture'), $this->t('On the site'), $this->t('Operations')],
      '#rows' => $rows,
      '#empty' => $this->t('No Kindle books yet.'),
    ];
    $section['#title'] = $this->t('Kindle books (@count)', ['@count' => count($books)]);
    return $section;
  }

}
