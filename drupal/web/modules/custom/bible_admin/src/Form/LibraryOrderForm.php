<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\bible_admin\ListFilter;
use Drupal\Core\Form\FormBase;
use Drupal\Core\Form\FormStateInterface;
use Symfony\Component\DependencyInjection\ContainerInterface;

/**
 * The loaded commentaries, devotionals or Other resources of a library page, put in a new order by dragging (the
 * owner's request, 2026-12-04, after the Connecting page's drag and drop; first for Other resources): Drupal's
 * tabledrag, as in ConnectingOrderForm. The public site lists them by that order. LibraryListController gives the
 * cells of each row (keyed by id); Save the order sends every id, sorted by its weight.
 */
class LibraryOrderForm extends FormBase {

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_library_order';
  }

  /**
   * @param string $kind
   *   commentary, devotional or book.
   * @param array $header
   *   The table's headings (an Order heading is added before Operations).
   * @param array $rows
   *   Each row's cells (render arrays), keyed by the item's id, in the present order; the last cell is Operations.
   * @param bool $filterable
   *   Whether the page's filter box (ListFilter) also filters this table.
   */
  public function buildForm(array $form, FormStateInterface $form_state, string $kind = 'book', array $header = [], array $rows = [], bool $filterable = FALSE): array {
    $form['#cache'] = ['max-age' => 0];
    $form_state->set('kind', $kind);
    $operations = array_pop($header);
    $form['items'] = [
      '#type' => 'table',
      '#header' => array_merge($header, [$this->t('Order'), $operations]),
      '#empty' => $this->t('There are none.'),
      '#attributes' => ['class' => $filterable ? [ListFilter::TABLE_CLASS] : []],
      '#tabledrag' => [[
        'action' => 'order',
        'relationship' => 'sibling',
        'group' => 'library-order-weight',
      ]],
    ];
    $index = 0;
    foreach ($rows as $id => $cells) {
      $operationsCell = array_pop($cells);
      $row = ['#attributes' => ['class' => ['draggable']], '#weight' => $index];
      foreach (array_values($cells) as $number => $cell) {
        $row['cell_' . $number] = $cell;
      }
      $row['weight'] = [
        '#type' => 'weight',
        '#title' => $this->t('Order of @id', ['@id' => $id]),
        '#title_display' => 'invisible',
        '#default_value' => $index,
        '#delta' => max(10, count($rows)),
        '#attributes' => ['class' => ['library-order-weight']],
      ];
      $row['operations'] = $operationsCell;
      // Ids such as "apostles-creed" are kept as given (a numeric-looking key would still be the id).
      $form['items']['item:' . $id] = $row;
      $index++;
    }
    $form_state->set('original_order', array_map('strval', array_keys($rows)));
    if (count($rows) > 1) {
      $form['actions'] = ['#type' => 'actions'];
      $form['actions']['submit'] = ['#type' => 'submit', '#value' => $this->t('Save the order')];
    }
    return $form;
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    $rows = (array) $form_state->getValue('items');
    uasort($rows, static fn(array $a, array $b): int => (int) $a['weight'] <=> (int) $b['weight']);
    $ids = array_map(static fn(string $key): string => substr($key, strlen('item:')), array_map('strval', array_keys($rows)));
    if ($ids === $form_state->get('original_order')) {
      $this->messenger()->addStatus($this->t('The order is unchanged.'));
      return;
    }
    try {
      $this->manager->reorderLibrary((string) $form_state->get('kind'), $ids);
      $this->messenger()->addStatus($this->t('Saved the new order. The site lists them in this order now.'));
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
    }
  }

}
