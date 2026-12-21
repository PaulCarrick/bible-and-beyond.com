<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\bible_admin\EditLink;
use Drupal\Component\Utility\Unicode;
use Drupal\Core\Form\FormBase;
use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;

/**
 * The connections of the Connect page in their order, put in a new order by dragging (the owner's request,
 * 2026-12-04: "like the way you permit me to reorder the songs in a playlist"). Drupal's own tabledrag gives each row
 * a handle to drag (with a mouse, a finger or the arrow keys once the handle has the focus) and "Show row weights" for
 * typing the order instead. Nothing is saved until "Save the order"; Drupal warns that the order has changed.
 *
 * To give another list the same: a table element with '#tabledrag' (action order, relationship sibling, a group
 * class), a 'weight' element with that class in each row, the row class 'draggable', and a save that sends the ids
 * sorted by their weights.
 */
class ConnectingOrderForm extends FormBase {

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_connecting_order';
  }

  public function buildForm(array $form, FormStateInterface $form_state): array {
    $form['#cache'] = ['max-age' => 0];
    try {
      $items = $this->manager->listConnectingItems();
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return $form;
    }
    $form['items'] = [
      '#type' => 'table',
      '#header' => [$this->t('Name'), $this->t('Description'), $this->t('Link'), $this->t('On the site'), $this->t('Order'), $this->t('Operations')],
      '#empty' => $this->t('There are no connections yet. Use Add a connection, for example Celebrate Recovery, a crisis line or your church.'),
      '#tabledrag' => [[
        'action' => 'order',
        'relationship' => 'sibling',
        'group' => 'connecting-order-weight',
      ]],
    ];
    $count = count($items);
    foreach ($items as $index => $item) {
      $id = (string) $item['id'];
      $form['items'][$id] = [
        '#attributes' => ['class' => ['draggable']],
        '#weight' => $index,
        'name' => EditLink::title((string) $item['name'], Url::fromRoute('bible_admin.connecting_edit', ['item_id' => $item['id']])),
        'description' => ['#plain_text' => Unicode::truncate($item['description_text'], 160, TRUE, TRUE)],
        'link' => [
          '#type' => 'link',
          '#title' => $item['address'],
          '#url' => Url::fromUri($item['address']),
          '#attributes' => ['target' => '_blank', 'rel' => 'noopener noreferrer'],
        ],
        'shown' => ['#plain_text' => $item['is_shown'] ? (string) $this->t('Shown') : (string) $this->t('Hidden')],
        'weight' => [
          '#type' => 'weight',
          '#title' => $this->t('Order of @name', ['@name' => $item['name']]),
          '#title_display' => 'invisible',
          '#default_value' => $index,
          '#delta' => max(10, $count),
          '#attributes' => ['class' => ['connecting-order-weight']],
        ],
        'operations' => [
          '#type' => 'operations',
          '#links' => [
            'edit' => ['title' => $this->t('Edit'), 'url' => Url::fromRoute('bible_admin.connecting_edit', ['item_id' => $item['id']])],
            'delete' => ['title' => $this->t('Delete'), 'url' => Url::fromRoute('bible_admin.connecting_delete', ['item_id' => $item['id']])],
          ],
        ],
      ];
    }
    $form_state->set('original_order', array_map(static fn(array $item): int => (int) $item['id'], $items));
    if ($count > 1) {
      $form['actions'] = ['#type' => 'actions'];
      $form['actions']['submit'] = ['#type' => 'submit', '#value' => $this->t('Save the order')];
    }
    return $form;
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    $rows = (array) $form_state->getValue('items');
    uasort($rows, static fn(array $a, array $b): int => (int) $a['weight'] <=> (int) $b['weight']);
    $ids = array_map('intval', array_keys($rows));
    if ($ids === $form_state->get('original_order')) {
      $this->messenger()->addStatus($this->t('The order is unchanged.'));
      return;
    }
    try {
      $this->manager->reorderConnectingItems($ids);
      $this->messenger()->addStatus($this->t('Saved the new order. The Connect page shows them in this order now.'));
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
    }
  }

}
