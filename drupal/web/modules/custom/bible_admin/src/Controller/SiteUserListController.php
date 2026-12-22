<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Controller;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\bible_admin\PersonPicture;
use Drupal\bible_admin\PlanningCenterAccess;
use Drupal\bible_admin\Form\SiteUserSearchForm;
use Drupal\Core\Controller\ControllerBase;
use Drupal\Core\Datetime\DateFormatterInterface;
use Drupal\Core\Pager\PagerManagerInterface;
use Drupal\Core\Url;
use Drupal\Core\Utility\TableSort;
use Symfony\Component\DependencyInjection\ContainerInterface;
use Symfony\Component\HttpFoundation\RequestStack;

/**
 * The list of the main site's accounts (its visitors, not Drupal users), with a search and pages.
 */
class SiteUserListController extends ControllerBase {

  public function __construct(
    private readonly BibleManager $manager,
    private readonly PagerManagerInterface $pagerManager,
    private readonly DateFormatterInterface $dateFormatter,
    private readonly RequestStack $requestStack,
  ) {}

  public static function create(ContainerInterface $container): static {
    return new static(
      $container->get('bible_admin.manager'),
      $container->get('pager.manager'),
      $container->get('date.formatter'),
      $container->get('request_stack'),
    );
  }

  public function build(): array {
    $query = trim((string) $this->requestStack->getCurrentRequest()->query->get('query', ''));
    $build = [
      '#cache' => ['max-age' => 0],
      'intro' => [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $this->t('These are the accounts of the public site, bible-and-beyond.com: its visitors, who set them up to keep notes and receive devotional emails. They are not Drupal users.'),
      ],
      // Who is emailed about each new account (NewAccountRecipientsForm; 2026-12-03).
      'recipients' => $this->formBuilder()->getForm('\Drupal\bible_admin\Form\NewAccountRecipientsForm'),
      'search' => $this->formBuilder()->getForm(SiteUserSearchForm::class, $query),
    ];

    // Name and Email sort the whole list on the server (it is paged), by a click on their header: Drupal's table
    // sort keeps the search and the page in the links (2026-11-23, the owner's request). Name first, A to Z.
    $sortable = [
      'name' => ['data' => $this->t('Name'), 'field' => 'name', 'sort' => 'asc'],
      'email' => ['data' => $this->t('Email'), 'field' => 'email'],
    ];
    $sorting = TableSort::getContextFromRequest($sortable, $this->requestStack->getCurrentRequest());
    try {
      $listing = $this->manager->listSiteUsers(
        $query,
        $this->pagerManager->findPage() + 1,
        ($sorting['sql'] ?? 'name') === 'email' ? 'email' : 'name',
        ($sorting['sort'] ?? 'asc') === 'desc' ? 'desc' : 'asc',
      );
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return $build;
    }
    $this->pagerManager->createPager((int) $listing['total'], (int) $listing['per_page']);

    $build['count'] = [
      '#type' => 'html_tag',
      '#tag' => 'p',
      '#value' => $query === ''
        ? $this->formatPlural((int) $listing['total'], 'One account.', '@count accounts.')
        : $this->formatPlural((int) $listing['total'], 'One account matches.', '@count accounts match.'),
    ];

    $rows = [];
    $hasPlanningCenter = PlanningCenterAccess::isSetUp();
    // Each account's picture at the start of its row (2026-12-21).
    $pictures = PersonPicture::load($this->manager, array_column($listing['users'], 'id'));
    foreach ($listing['users'] as $user) {
      $links = [
        ['title' => $this->t('Edit'), 'url' => Url::fromRoute('bible_admin.site_user_edit', ['user_id' => $user['id']])],
        ['title' => $this->t('Delete'), 'url' => Url::fromRoute('bible_admin.site_user_delete', ['user_id' => $user['id']])],
      ];
      // Message user (2026-12-03): a message shown to the member in a banner on the site, in a dialog.
      if (empty($user['closed'])) {
        $messageUrl = Url::fromRoute('bible_admin.site_user_message', ['user_id' => $user['id']]);
        $messageUrl->setOption('attributes', [
          'class' => ['use-ajax'],
          'data-dialog-type' => 'modal',
          'data-dialog-options' => json_encode(['width' => 700, 'title' => (string) $this->t('Message user')]),
        ]);
        // Just before Delete (the last entry).
        array_splice($links, count($links) - 1, 0, [['title' => $this->t('Message user'), 'url' => $messageUrl]]);
      }
      // The messages sent to the account, to change or delete (2026-12-22), also for a closed one.
      array_splice($links, count($links) - 1, 0, [['title' => $this->t('Messages sent'), 'url' => Url::fromRoute('bible_admin.site_user_notices', ['user_id' => $user['id']])]]);
      // Add to groups (2026-12-03), after Edit, for those who lead groups.
      $groupsUrl = Url::fromRoute('bible_admin.site_user_groups', ['user_id' => $user['id']]);
      if (empty($user['closed']) && $groupsUrl->access()) {
        array_splice($links, 1, 0, [['title' => $this->t('Add to groups'), 'url' => $groupsUrl]]);
      }
      $name = trim(($user['first_name'] ?? '') . ' ' . ($user['last_name'] ?? ''));
      // Call (a voice call, 2026-12-02), before Delete, for an open account with a phone.
      if (($user['phone'] ?? '') !== '' && empty($user['closed'])
        && ($call = $this->callLink(Url::fromRoute('bible_admin.site_user_call', ['user_id' => $user['id']]), $name ?: BibleManager::accountLabel($user)))) {
        array_splice($links, 1, 0, [$call]);
      }
      $rows[] = [
        PersonPicture::cell($pictures, (int) $user['id'], $name ?: BibleManager::accountLabel($user)),
        // The username, when the member has one, after the name (2026-12-01); a link to the account's Edit page, as
        // on a group's members (2026-12-21).
        ['data' => $this->nameCell((int) $user['id'], $name . (($user['username'] ?? '') !== '' ? ($name !== '' ? ' ' : '') . '(' . $user['username'] . ')' : ''))],
        // A closed account (its owner closed it on My account) says so after its address.
        // An account with no address says what it logs in with (loginText).
        ['data' => ['#plain_text' => $this->loginText($user) . (!empty($user['closed']) ? ' ' . $this->t('(closed)') : '') . (isset($user['login']) && !$user['login'] ? ' ' . $this->t('(cannot log in)') : '')]],
        ['data' => ['#plain_text' => $user['phone'] ?? '']],
        ['data' => ['#plain_text' => $user['email_verified'] ? $this->t('Yes') : $this->t('No')]],
        ['data' => ['#plain_text' => $user['open_ai_queries'] ? $this->t('Yes') : $this->t('No')]],
        ['data' => ['#plain_text' => !empty($user['use_conversations']) ? $this->t('Yes') : $this->t('No')]],
        ['data' => ['#plain_text' => !empty($user['get_conversation_posts']) ? $this->t('Yes') : $this->t('No')]],
        ['data' => ['#plain_text' => !empty($user['see_private_prayers']) ? $this->t('Yes') : $this->t('No')]],
        ['data' => ['#plain_text' => !empty($user['use_maps']) ? $this->t('Yes (@count marks)', ['@count' => number_format((int) ($user['map_mark_count'] ?? 0))]) : $this->t('No')]],
        ['data' => ['#plain_text' => !empty($user['share_lists']) ? $this->t('Yes (@count shared)', ['@count' => number_format((int) ($user['shared_list_count'] ?? 0))]) : $this->t('No')]],
        ['data' => ['#plain_text' => !empty($user['sms_opt_in']) ? $this->t('Yes') : (!empty($user['sms_stopped']) ? $this->t('Stopped') : $this->t('No'))]],
        // Connected to Planning Center: a read-only checkbox, as on the account's Edit (the owner's request, 2026-12-05).
        // Both Planning Center columns only while its token is saved (the owner's rule, 2026-12-19).
        ...($hasPlanningCenter ? [['data' => [
          '#type' => 'html_tag',
          '#tag' => 'input',
          '#attributes' => array_filter([
            'type' => 'checkbox',
            'disabled' => 'disabled',
            'checked' => !empty($user['planning_center']) ? 'checked' : NULL,
            'aria-label' => !empty($user['planning_center']) ? $this->t('Connected to Planning Center') : $this->t('Not connected to Planning Center'),
          ]),
        ]],
        // Membership in Planning Center ("Member", "Regular Attender" ...; 2026-12-16), "" for none.
        ['data' => ['#plain_text' => (string) ($user['membership'] ?? '')]]] : []),
        ['data' => ['#plain_text' => number_format((int) $user['note_count'])]],
        ['data' => ['#plain_text' => $this->formatDate($user['created_at'])]],
        ['data' => ['#plain_text' => $user['last_login_at'] ? $this->formatDate($user['last_login_at']) : $this->t('Never')]],
        ['data' => ['#type' => 'operations', '#links' => $links]],
      ];
    }

    $build['table'] = [
      '#type' => 'table',
      '#header' => [
        PersonPicture::header(),
        $sortable['name'],
        $sortable['email'],
        $this->t('Phone'),
        $this->t('Email confirmed'),
        $this->t('Open AI queries'),
        $this->t('Conversations'),
        $this->t('Gets posts'),
        $this->t('Private prayers'),
        $this->t('Maps'),
        $this->t('Share lists'),
        $this->t('Texts'),
        ...($hasPlanningCenter ? [$this->t('Planning Center'), $this->t('Membership')] : []),
        $this->t('Notes'),
        $this->t('Set up'),
        $this->t('Last login'),
        $this->t('Operations'),
      ],
      '#rows' => $rows,
      '#empty' => $query === '' ? $this->t('There are no accounts yet.') : $this->t('No account matches.'),
    ];
    $build['pager'] = ['#type' => 'pager'];
    $build['#attached']['library'][] = 'core/drupal.dialog.ajax';
    PersonPicture::attach($build);
    return $build;
  }

  /**
   * The name (and username) as a link to the account's Edit page; nothing to link when both are empty.
   */
  private function nameCell(int $userId, string $label): array {
    return $label === '' ? ['#plain_text' => ''] : PersonPicture::nameLink($userId, $label);
  }

  /**
   * The Call action (CallPersonForm), opened in a dialog; NULL when the person has no phone or the user may not call.
   */
  private function callLink(Url $url, string $name): ?array {
    if (!$url->access()) {
      return NULL;
    }
    $url->setOption('attributes', [
      'class' => ['use-ajax'],
      'data-dialog-type' => 'modal',
      'data-dialog-options' => json_encode(['width' => 600, 'title' => (string) $this->t('Call @name', ['@name' => $name])]),
    ]);
    return ['title' => $this->t('Call'), 'url' => $url];
  }

  private function formatDate(string $iso): string {
    $time = strtotime($iso);
    return $time === FALSE ? '' : $this->dateFormatter->format($time, 'short');
  }

  /**
   * The Email column: the address, or what an account without one logs in with (its phone, 2026-11-17, or only its
   * username); an account that shares its address or phone with another logs in with its username (2026-12-21).
   */
  private function loginText(array $user): string {
    if (!empty($user['shares_login'])) {
      return $user['email'] !== ''
        ? (string) $this->t('@email (shared: logs in with username)', ['@email' => $user['email']])
        : (string) $this->t('(none: shares a phone, logs in with username)');
    }
    if ($user['email'] !== '') {
      return $user['email'];
    }
    return !empty($user['login_phone']) ? (string) $this->t('(none: logs in with phone)') : (string) $this->t('(none: logs in with username)');
  }

}
