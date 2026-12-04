<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Controller;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\bible_admin\Form\ChurchFinderSettingForm;
use Drupal\bible_admin\Form\ConnectingOrderForm;
use Drupal\Core\Controller\ControllerBase;
use Symfony\Component\DependencyInjection\ContainerInterface;
use Symfony\Component\HttpFoundation\RedirectResponse;

/**
 * Connecting (2026-12-04): the connections listed for visitors on the public Connect page, in their order (dragged
 * into a new one, ConnectingOrderForm), each with Edit and Delete. The AI church finder (its own page, Find a church) needs nothing here.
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
        '#value' => $this->t('Ways visitors can get help or connect with others (a recovery group, a crisis line, a church, a ministry, a website), listed in this order on the site’s <em>Connect</em> page: each with its name, its description and a link that opens in a new tab. To change the order, drag a row by the arrows at its left (⬍) to its new place, or click those arrows and use the Up and Down arrow keys, then press <em>Save the order</em>. A connection marked <em>Hidden</em> is kept here but not shown. (The church finder is a page of its own, <em>Find a church</em>; the box below turns it on or off.)'),
      ],
    ];
    // Whether the site offers Find a church (a church's own copy may not want it).
    $build['church_finder'] = $this->formBuilder()->getForm(ChurchFinderSettingForm::class);
    // The connections, put in a new order by dragging (ConnectingOrderForm).
    $build['list'] = $this->formBuilder()->getForm(ConnectingOrderForm::class);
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
