<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Controller;

use Drupal\Core\Controller\ControllerBase;
use Drupal\Core\Url;
use Symfony\Component\HttpFoundation\RedirectResponse;
use Symfony\Component\HttpFoundation\Request;

/**
 * The Planning Center entry of the admin menu (2026-12-18, the owner's request): what the site does with Planning
 * Center as a whole, which is the sync. Things about one person (Find, Import, Connect) stay on Site users, and the
 * Planning Center forms on the Forms page (the owner's rule the same day: "The planning center should just deal with
 * overall items such as syncing everything").
 */
class PlanningCenterController extends ControllerBase {

  /**
   * The Planning Center page: each of its pages the user may open, with a line on what it does.
   */
  public function overview(): array {
    $pages = [
      ['bible_admin.site_user_planning_center_sync', $this->t('Sync with Planning Center'), $this->t('Make an account for everyone in Planning Center People who has none, keep connected accounts up to date, import their schedules and group events, and import the groups. Run it now or on a schedule.')],
    ];
    $items = [];
    foreach ($pages as [$route, $title, $description]) {
      $url = Url::fromRoute($route);
      if (!$url->access()) {
        continue;
      }
      $items[] = [
        '#type' => 'container',
        'link' => ['#type' => 'link', '#title' => $title, '#url' => $url, '#prefix' => '<h3>', '#suffix' => '</h3>'],
        'description' => ['#type' => 'html_tag', '#tag' => 'p', '#value' => $description],
      ];
    }
    return [
      '#cache' => ['contexts' => ['user.permissions']],
      'intro' => [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $this->t('What the site does with the church’s Planning Center as a whole. Finding, importing and connecting one person are on <a href=":site_users">Site users</a>, and the Planning Center forms on <a href=":forms">Forms</a>.', [
          ':site_users' => Url::fromRoute('bible_admin.site_users')->toString(),
          ':forms' => Url::fromRoute('bible_admin.api_forms')->toString(),
        ]),
      ],
      'pages' => $items ?: ['#markup' => '<p>' . $this->t('You may not use any of the Planning Center pages.') . '</p>'],
    ];
  }

  /**
   * Sends the sync's old address (under Site users) to its new one, keeping the query.
   */
  public function moved(Request $request, string $to): RedirectResponse {
    return $this->redirect($to, [], ['query' => $request->query->all()], 301);
  }

}
