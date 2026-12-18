<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Controller;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\Component\Utility\Html;
use Drupal\Core\Controller\ControllerBase;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;
use Symfony\Component\HttpFoundation\RedirectResponse;
use Symfony\Component\HttpFoundation\Request;

/**
 * The Planning Center entry of the admin menu (2026-12-18, the owner's request: "move the planning center items out
 * of Site users and into a planning center item on the menu, We are now doing more than just people"): a page that
 * lists what the site does with Planning Center (find, import, sync, forms), the Planning Center forms page, and the
 * redirects from the pages' old addresses under Site users and Forms.
 */
class PlanningCenterController extends ControllerBase {

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  /**
   * The Planning Center page: each of its pages the user may open, with a line on what it does.
   */
  public function overview(): array {
    $pages = [
      ['bible_admin.site_user_planning_center_sync', $this->t('Sync with Planning Center'), $this->t('Make an account for everyone in Planning Center People who has none, keep connected accounts up to date, and import their schedules and group events. Run it now or on a schedule.')],
      ['bible_admin.site_user_find', $this->t('Find in Planning Center'), $this->t('Look a person up in Planning Center People by name and see whether they have an account here. Nothing is imported.')],
      ['bible_admin.site_user_import', $this->t('Import from Planning Center'), $this->t('Make one site account from a person in Planning Center People, filled in for you to check before it is added.')],
      ['bible_admin.planning_center_forms', $this->t('Planning Center forms'), $this->t('Offer the People forms made in Planning Center on the members’ My forms page.')],
      ['bible_admin.planning_center_sends', $this->t('Planning Center forms sent in'), $this->t('The Planning Center forms members sent from My forms, with their answers read back from Planning Center.')],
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
        '#value' => $this->t('What the site does with the church’s Planning Center. Connecting one site account to its person is on that account’s Operations on <a href=":site_users">Site users</a>, and a group’s members are imported from Planning Center on the group’s own page.', [':site_users' => Url::fromRoute('bible_admin.site_users')->toString()]),
      ],
      'pages' => $items ?: ['#markup' => '<p>' . $this->t('You may not use any of the Planning Center pages.') . '</p>'],
    ];
  }

  /**
   * The church's Planning Center People forms, each offered or not on the members' My forms page
   * (planning_center_forms.py). The forms are made and changed in Planning Center; members' answers go straight there.
   */
  public function forms(): array {
    $section = [
      '#cache' => ['max-age' => 0],
      'intro' => [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $this->t('The People forms made in Planning Center. Offer one to let members fill it in on <em>My forms</em> on the site; their answers go straight to Planning Center, which sends its own notifications and runs the form’s workflows, as when the form is filled in on Church Center. The site keeps only when each member sent which form, not the answers; those are read back from Planning Center.'),
      ],
    ];
    $section['sent'] = [
      '#type' => 'link',
      '#title' => $this->t('See the Planning Center forms sent in'),
      '#url' => Url::fromRoute('bible_admin.planning_center_sends'),
      '#attributes' => ['class' => ['button']],
    ];
    try {
      $list = $this->manager->listPlanningCenterForms();
    }
    catch (BibleManagerException $exception) {
      $section['problem'] = ['#type' => 'html_tag', '#tag' => 'p', '#value' => $this->t('Planning Center’s forms could not be read: @reason', ['@reason' => $exception->getMessage()])];
      return $section;
    }
    $rows = [];
    foreach ($list['forms'] as $form) {
      $offered = (string) $this->t('No');
      if ($form['is_offered']) {
        $offered = !empty($form['group_ids'])
          ? (string) $this->t('Yes, for @groups', ['@groups' => implode(', ', $form['groups'] ?: [(string) $this->t('(a deleted group)')])])
          : (string) $this->t('Yes, to every member');
      }
      $rows[] = [
        ['data' => ['#markup' => '<strong>' . Html::escape($form['name']) . '</strong>' . ($form['description'] !== '' ? '<br>' . Html::escape(mb_strimwidth($form['description'], 0, 160, '…')) : '')]],
        ['data' => ['#plain_text' => $offered]],
        ['data' => ['#type' => 'operations', '#links' => [
          'edit' => ['title' => $this->t('Edit'), 'url' => Url::fromRoute('bible_admin.planning_center_form_edit', ['planning_center_form_id' => $form['id']])],
        ]]],
      ];
    }
    $section['forms'] = [
      '#type' => 'table',
      '#header' => [$this->t('Form'), $this->t('On My forms'), $this->t('Operations')],
      '#rows' => $rows,
      '#empty' => $this->t('Planning Center has no forms in use.'),
    ];
    return $section;
  }

  /**
   * Sends a page's old address (before the Planning Center menu entry) to its new one, keeping the query and any id.
   */
  public function moved(Request $request, string $to, string $send_id = '', string $planning_center_form_id = ''): RedirectResponse {
    $parameters = array_filter(['send_id' => $send_id, 'planning_center_form_id' => $planning_center_form_id], fn ($value) => $value !== '');
    return $this->redirect($to, $parameters, ['query' => $request->query->all()], 301);
  }

}
