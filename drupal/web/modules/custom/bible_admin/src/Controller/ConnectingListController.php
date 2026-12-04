<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Controller;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\bible_admin\Form\ChurchFinderSettingForm;
use Drupal\Component\Utility\Unicode;
use Drupal\Core\Controller\ControllerBase;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;
use Symfony\Component\HttpFoundation\RedirectResponse;

/**
 * Connecting (2026-12-04): the connections listed for visitors on the public Connect page, in their order, each with
 * Up, Down, Edit and Delete. The AI church finder (its own page, Find a church) needs nothing here.
 */
class ConnectingListController extends ControllerBase {

  public function __construct(private readonly BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function build(): array {
    $build = [
      '#cache' => ['max-age' => 0],
      'intro' => [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $this->t('Ways visitors can get help or connect with others (a recovery group, a crisis line, a church, a ministry, a website), listed in this order on the site’s <em>Connect</em> page: each with its name, its description and a link that opens in a new tab. Use Up and Down to change the order. A connection marked <em>Hidden</em> is kept here but not shown. (The church finder is a page of its own, <em>Find a church</em>; the box below turns it on or off.)'),
      ],
    ];
    // Whether the site offers Find a church (a church's own copy may not want it).
    $build['church_finder'] = $this->formBuilder()->getForm(ChurchFinderSettingForm::class);
    try {
      $items = $this->manager->listConnectingItems();
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return $build;
    }
    $rows = [];
    $count = count($items);
    foreach ($items as $index => $item) {
      $links = [];
      if ($index > 0) {
        $links['up'] = ['title' => $this->t('Up'), 'url' => Url::fromRoute('bible_admin.connecting_move', ['item_id' => $item['id'], 'direction' => 'up'])];
      }
      if ($index < $count - 1) {
        $links['down'] = ['title' => $this->t('Down'), 'url' => Url::fromRoute('bible_admin.connecting_move', ['item_id' => $item['id'], 'direction' => 'down'])];
      }
      $links['edit'] = ['title' => $this->t('Edit'), 'url' => Url::fromRoute('bible_admin.connecting_edit', ['item_id' => $item['id']])];
      $links['delete'] = ['title' => $this->t('Delete'), 'url' => Url::fromRoute('bible_admin.connecting_delete', ['item_id' => $item['id']])];
      $rows[] = [
        ['data' => ['#plain_text' => $item['name']]],
        ['data' => ['#plain_text' => Unicode::truncate($item['description_text'], 160, TRUE, TRUE)]],
        ['data' => [
          '#type' => 'link',
          '#title' => $item['address'],
          '#url' => Url::fromUri($item['address']),
          '#attributes' => ['target' => '_blank', 'rel' => 'noopener noreferrer'],
        ]],
        ['data' => ['#plain_text' => $item['is_shown'] ? (string) $this->t('Shown') : (string) $this->t('Hidden')]],
        ['data' => ['#type' => 'operations', '#links' => $links]],
      ];
    }
    $build['table'] = [
      '#type' => 'table',
      '#header' => [$this->t('Name'), $this->t('Description'), $this->t('Link'), $this->t('On the site'), $this->t('Operations')],
      '#rows' => $rows,
      '#empty' => $this->t('There are no connections yet. Use Add a connection, for example Celebrate Recovery, a crisis line or your church.'),
    ];
    return $build;
  }

  /**
   * Up or Down: one step in the list, then back to it.
   */
  public function move(string $item_id, string $direction): RedirectResponse {
    try {
      $this->manager->moveConnectingItem((int) $item_id, $direction);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
    }
    return $this->redirect('bible_admin.connecting');
  }

}
