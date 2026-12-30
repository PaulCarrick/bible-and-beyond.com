<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Controller;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\bible_admin\EditLink;
use Drupal\bible_admin\NoticeList;
use Drupal\bible_admin\PersonPicture;
use Drupal\bible_admin\PlanningCenterAccess;
use Drupal\bible_admin\GroupEditor;
use Drupal\Core\Controller\ControllerBase;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;

/**
 * The Groups pages (groups.py): the list of the leader's groups, and one group with its members, the three
 * ways to send to them, and what was sent.
 */
class GroupController extends ControllerBase {

  public function __construct(private readonly BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  /**
   * The groups this user leads (all groups for those who administer them), with Make a group.
   */
  public function list(): array {
    return $this->listOf('group');
  }

  /**
   * The teams this user leads (all teams for those who administer them), with Make a team (2026-12-18).
   */
  public function teamList(): array {
    return $this->listOf('team');
  }

  /**
   * The list page of groups or teams: those made on the site, then those from Planning Center in a section of
   * their own (Groups from Planning Center Groups, teams from Planning Center Services).
   */
  private function listOf(string $kind): array {
    $isTeam = $kind === 'team';
    $build = [
      '#cache' => ['max-age' => 0],
      'intro' => [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $isTeam
          ? $this->t('Teams work like groups, and each has positions (such as Greeter or Usher): give each member their positions on the team. Send a message, a random Bible verse card, or your own words on a picture to the whole team. Replies come to your own email address.')
          : $this->t('Groups of people you look after. Add people by their email address: someone with an account on the site gets your messages the way they chose on their My account page (email, text or both); anyone else gets email. Send a message, a random Bible verse card, or your own words on a picture to the whole group. Replies come to your own email address.'),
      ],
      'add' => [
        '#type' => 'link',
        '#title' => $isTeam ? $this->t('Make a team') : $this->t('Make a group'),
        '#url' => Url::fromRoute($isTeam ? 'bible_admin.team_add' : 'bible_admin.group_add'),
        '#attributes' => ['class' => ['button', 'button--primary', 'button--small']],
      ],
    ];
    try {
      $groups = $this->manager->listGroups($kind);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return $build;
    }
    $showsLeader = $this->currentUser()->hasPermission('administer groups');
    $importedKey = $isTeam ? 'planning_center_team_id' : 'planning_center_group_id';
    // Without Planning Center (its token not saved; the owner's rule, 2026-12-19) there is no Planning Center
    // section: every group, those imported before included, is in the one list.
    $hasPlanningCenter = PlanningCenterAccess::isSetUp();
    $siteGroups = $hasPlanningCenter ? array_values(array_filter($groups, fn ($group) => empty($group[$importedKey]))) : $groups;
    $planningCenterGroups = array_values(array_filter($groups, fn ($group) => !empty($group[$importedKey])));
    if (!$isTeam) {
      $build['all_users'] = $this->allUsersTable();
    }
    $build['table'] = $this->groupTable($siteGroups, $showsLeader, $isTeam
      ? $this->t('You have no teams yet. Use "Make a team" to start one.')
      : $this->t('You have no groups yet. Use "Make a group" to start one.'), $kind);
    if (!$hasPlanningCenter) {
      return $build;
    }
    // Those imported from Planning Center (planning_center_groups.py, planning_center_teams.py), in a section of
    // their own like the Planning Center forms on the Forms page (the owner's request, 2026-12-18).
    $build['planning_center'] = [
      'heading' => ['#type' => 'html_tag', '#tag' => 'h2', '#value' => $isTeam ? $this->t('Planning Center teams') : $this->t('Planning Center groups')],
      'intro' => [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $isTeam
          ? $this->t('Teams brought in from Planning Center Services by the Planning Center sync, with their positions and members (each with their positions on the team). Sync Team on a team’s page syncs that one team both ways (only adding). Nobody is taken off. Their names and positions follow Planning Center; the rest (leader, notes, messages) is the site’s own.')
          : $this->t('Groups brought in from Planning Center Groups by the Planning Center sync, with their members. Sync Group on a group’s page syncs that one group both ways (only adding). Nobody is taken off. Their names follow Planning Center; the rest (leader, notes, messages) is the site’s own.'),
      ],
    ];
    $build['planning_center']['table'] = $this->groupTable($planningCenterGroups, $showsLeader, $isTeam
      ? ($showsLeader ? $this->t('No teams have come from Planning Center yet; the Planning Center sync brings them in.') : $this->t('You lead no teams imported from Planning Center.'))
      : ($showsLeader ? $this->t('No groups have come from Planning Center yet; the Planning Center sync brings them in.') : $this->t('You lead no groups imported from Planning Center.')), $kind);
    return $build;
  }

  /**
   * All users, above the groups (2026-12-21, the owner's request): how many open accounts there are and Send a notice,
   * which leaves a notice for every one of them (AllUsersNoticeForm), and Notices, those sent before (NoticeController).
   * Nothing for someone who may not send one.
   */
  private function allUsersTable(): array {
    $url = Url::fromRoute('bible_admin.all_users_notice');
    if (!$url->access()) {
      return [];
    }
    try {
      $count = $this->manager->countAllUsers();
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return [];
    }
    return [
      '#type' => 'table',
      '#header' => [$this->t('Everyone'), $this->t('Accounts'), $this->t('Operations')],
      '#rows' => [[
        ['data' => ['#plain_text' => (string) $this->t('All users')]],
        ['data' => ['#plain_text' => (string) $count]],
        ['data' => [
          'send' => [
            '#type' => 'link',
            '#title' => $this->t('Send a notice'),
            '#url' => $url,
            '#attributes' => [
              'class' => ['button', 'button--small', 'use-ajax'],
              'data-dialog-type' => 'modal',
              'data-dialog-options' => json_encode(['width' => 700, 'title' => (string) $this->t('Send a notice to all users')]),
              'title' => (string) $this->t('A message on the site (the banner on its Welcome page) for everyone with an account'),
            ],
          ],
          'notices' => [
            '#type' => 'link',
            '#title' => $this->t('Notices sent'),
            '#url' => Url::fromRoute('bible_admin.all_users_notices'),
            '#attributes' => [
              'class' => ['button', 'button--small'],
              'title' => (string) $this->t('The notices sent to all users, to change or delete'),
            ],
          ],
        ]],
      ]],
      '#attached' => ['library' => ['core/drupal.dialog.ajax']],
    ];
  }

  /**
   * A table of groups: name (a link), members, last message and, for those who see every group, the leader.
   */
  private function groupTable(array $groups, bool $showsLeader, $empty, string $kind = 'group'): array {
    $rows = [];
    foreach ($groups as $group) {
      $row = [
        ['data' => ['#type' => 'link', '#title' => $group['name'], '#url' => Url::fromRoute('bible_admin.group', ['group_id' => $group['id']])]],
        ['data' => ['#plain_text' => (string) $group['member_count']]],
        ['data' => ['#plain_text' => $group['last_sent_at'] ? substr($group['last_sent_at'], 0, 10) : (string) $this->t('Nothing yet')]],
      ];
      if ($showsLeader) {
        $row[] = ['data' => ['#plain_text' => $group['owner_name']]];
      }
      // Operations (2026-12-18, the owner could not find Change the group, with its Planning Center group link,
      // from this list): Open, Edit and, for a group tied to a Planning Center group, Sync Group.
      $parameters = ['group_id' => $group['id']];
      $links = [
        'open' => ['title' => $this->t('Open'), 'url' => Url::fromRoute('bible_admin.group', $parameters)],
        'edit' => ['title' => $this->t('Edit'), 'url' => Url::fromRoute('bible_admin.group_edit', $parameters)],
      ];
      if ($showsLeader && $this->isTied($group) && PlanningCenterAccess::isSetUp()) {
        $links['sync'] = ['title' => ($group['kind'] ?? 'group') === 'team' ? $this->t('Sync Team') : $this->t('Sync Group'), 'url' => Url::fromRoute('bible_admin.group_planning_center_sync', $parameters)];
      }
      $row[] = ['data' => ['#type' => 'operations', '#links' => $links]];
      $rows[] = $row;
    }
    $header = [$kind === 'team' ? $this->t('Team') : $this->t('Group'), $this->t('Members'), $this->t('Last message')];
    if ($showsLeader) {
      $header[] = $this->t('Leader');
    }
    $header[] = $this->t('Operations');
    return ['#type' => 'table', '#header' => $header, '#rows' => $rows, '#empty' => $empty];
  }

  /**
   * Whether a group is tied to Planning Center (made from one, or linked to one), so has Sync Group or Sync Team.
   */
  private function isTied(array $group): bool {
    return ($group['kind'] ?? 'group') === 'team'
      ? !empty($group['planning_center_team_id']) || !empty($group['linked_planning_center_team_id'])
      : !empty($group['planning_center_group_id']) || !empty($group['linked_planning_center_group_id']);
  }

  /**
   * The group's scheduled messages: when, what, the next time, how the last one went, Edit and Remove.
   */
  private function scheduleTable(array $group): array {
    $rows = [];
    foreach ($group['schedules'] ?? [] as $schedule) {
      $parameters = ['group_id' => $group['id'], 'schedule_id' => $schedule['id']];
      $toOne = !empty($schedule['member_id']);
      $what = $toOne ? $this->t('Message to @name only', ['@name' => $schedule['member_name'] ?: $this->t('one member')]) : match ($schedule['kind']) {
        'verse' => $this->t('Verse card'),
        'picture' => $this->t('Picture message: @subject', ['@subject' => $schedule['subject']]),
        default => $this->t('Message: @subject', ['@subject' => $schedule['subject']]),
      };
      if (!empty($schedule['saved_card_id'])) {
        $what = $this->t('@what, with a verse card', ['@what' => $what]);
      }
      if (!empty($schedule['saved_video_id'])) {
        $what = $this->t('@what, with a video', ['@what' => $what]);
      }
      if (!empty($schedule['signature_name'])) {
        $what = $this->t('@what, signed “@signature”', ['@what' => $what, '@signature' => $schedule['signature_name']]);
      }
      if (!empty($schedule['left_out_count'])) {
        $what = $this->t('@what (@left_out)', [
          '@what' => $what,
          '@left_out' => $this->formatPlural($schedule['left_out_count'], '1 member left out', '@count members left out'),
        ]);
      }
      // Members who stopped it with the links in a scheduled email (this one, or all the group's scheduled
      // emails); they are still in the group (2026-11-17, the owner's request).
      if (!empty($schedule['stopped_count'])) {
        $what = $this->t('@what (@stopped)', [
          '@what' => $what,
          '@stopped' => $this->formatPlural($schedule['stopped_count'], '1 member stopped it', '@count members stopped it'),
        ]);
      }
      $next = $schedule['next_run_local'] ?? (string) ($schedule['repeat'] === 'once' ? $this->t('Done (it was sent once)') : $this->t('Stopped (it is not sending)'));
      if (!empty($schedule['skipping'])) {
        $next .= ' ' . $this->formatPlural($schedule['skipping'], '(skipping 1 before it)', '(skipping @count before it)');
      }
      $rows[] = [
        ['data' => $toOne ? ['#plain_text' => $schedule['description']] : EditLink::title((string) $schedule['description'], Url::fromRoute('bible_admin.group_schedule_edit', $parameters))],
        ['data' => ['#plain_text' => (string) $what]],
        ['data' => ['#plain_text' => $next]],
        ['data' => ['#plain_text' => $schedule['last_result'] ?: '—']],
        // A message to one member (Send at on their Email box) can only be removed: write it again to change it.
        ['data' => ['#type' => 'operations', '#links' => $toOne ? [
          ['title' => $this->t('Remove'), 'url' => Url::fromRoute('bible_admin.group_schedule_remove', $parameters)],
        ] : [
          ['title' => $this->t('Edit'), 'url' => Url::fromRoute('bible_admin.group_schedule_edit', $parameters)],
          // For one that repeats: skip its next sends, then go on (2026-12-30, the owner's request).
          ...($schedule['repeat'] === 'once' || $schedule['next_run_local'] === NULL ? [] : [
            ['title' => $this->t('Skip sends'), 'url' => Url::fromRoute('bible_admin.group_schedule_skip', $parameters)],
          ]),
          ['title' => $this->t('Remove'), 'url' => Url::fromRoute('bible_admin.group_schedule_remove', $parameters)],
          // Sends it now to the group's leader only, to check it (2026-11-17, the owner's request).
          ['title' => $this->t('Send a test'), 'url' => Url::fromRoute('bible_admin.group_schedule_test', $parameters)],
        ]]],
      ];
    }
    return [
      '#type' => 'table',
      '#header' => [$this->t('When'), $this->t('What'), $this->t('Next'), $this->t('Last time'), $this->t('Operations')],
      '#rows' => $rows,
      '#empty' => $this->t('Nothing scheduled. Use "Add a scheduled email" to send on a date, or every week or month.'),
    ];
  }

  /**
   * How the group's messages reach a member, with the scheduled emails they stopped (they stay in the group).
   */
  private function receives(array $member): string {
    $receives = $member['receives'];
    if ($member['stopped']) {
      return $receives;
    }
    if (!empty($member['schedules_stopped'])) {
      return $receives . ' ' . $this->t('(no scheduled emails: they stopped them all)');
    }
    if (!empty($member['stopped_schedules'])) {
      return $receives . ' ' . $this->formatPlural($member['stopped_schedules'], '(stopped 1 scheduled email)', '(stopped @count scheduled emails)');
    }
    return $receives;
  }

  /**
   * The copy kept of one email sent to the group (2026-11-18, the owner's request: "an exact copy of the email
   * sent (to, bcc, subject, contents: html if possible plain text otherwise)"): its headers, every address it
   * was emailed to, and the email itself. The HTML is shown in a sandboxed frame (no scripts, no access to this
   * page; links open in a new tab); without HTML, the plain text. Each member's copy had their own stop links,
   * so the copy kept shows a placeholder code in them.
   */
  public function sentCopy(string $group_id, string $message_id): array {
    $back = [
      '#type' => 'link',
      '#title' => $this->t('Back to the group'),
      '#url' => Url::fromRoute('bible_admin.group', ['group_id' => $group_id]),
    ];
    try {
      $copy = $this->manager->getGroupSentCopy((int) $group_id, (int) $message_id);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return ['back' => $back];
    }
    $bcc = $copy['bcc'];
    $bccCell = $bcc
      ? ['#theme' => 'item_list', '#items' => array_map(fn ($address) => ['#plain_text' => $address], $bcc), '#attributes' => ['style' => 'margin: 0;']]
      : ['#plain_text' => (string) $this->t('Nobody: it went to the To address only.')];
    $header = fn (string $label, array $value) => [['data' => ['#plain_text' => $label], 'header' => TRUE], ['data' => $value]];
    $rows = [
      $header((string) $this->t('Sent (UTC)'), ['#plain_text' => str_replace('T', ' ', substr($copy['sent_at'], 0, 16)) . ' ' . $this->t('by @who', ['@who' => $copy['sent_by']])]),
      $header((string) $this->t('From'), ['#plain_text' => $copy['from']]),
      $header((string) $this->t('To'), ['#plain_text' => $copy['to']]),
      $header((string) $this->t('Reply-To'), ['#plain_text' => $copy['reply_to'] ?: '—']),
      $header((string) $this->formatPlural(count($bcc), 'Bcc (1 address)', 'Bcc (@count addresses)'), $bccCell),
      $header((string) $this->t('Subject'), ['#plain_text' => $copy['subject']]),
    ];
    $notes = [];
    // An email to one member (2026-11-18) has its address as the To and no Bcc.
    if ($bcc) {
      $notes[] = $this->t('Each address under Bcc got its own copy as a hidden recipient: no member saw another member\'s address.');
    }
    if ($copy['leader_copy']) {
      $notes[] = $this->t('The leader also got their own copy, with no stop links and a line saying how many it went to.');
    }
    if ($copy['texted']) {
      $notes[] = $this->formatPlural($copy['texted'], '1 member got it as a text message instead of or as well as this email.', '@count members got it as a text message instead of or as well as this email.');
    }
    $placeholder = $copy['stop_code_placeholder'];
    if (str_contains($copy['text'], $placeholder)) {
      $notes[] = $this->t('Each member\'s stop links carried their own code; here it shows as @code, which stops nothing.', ['@code' => $placeholder]);
    }

    $build = [
      '#cache' => ['max-age' => 0],
      'headers' => ['#type' => 'table', '#rows' => $rows, '#attributes' => ['class' => ['group-sent-copy-headers']]],
      'notes' => ['#theme' => 'item_list', '#items' => $notes],
    ];
    if ($copy['html'] !== NULL && $copy['html'] !== '') {
      // srcdoc is escaped as an attribute; the sandbox has no allow-scripts or allow-same-origin, so nothing in it
      // runs or reaches this page. Links open in a new tab (base target, allow-popups).
      $document = '<base target="_blank">' . $copy['html'];
      $build['email'] = [
        '#type' => 'html_tag',
        '#tag' => 'iframe',
        '#value' => '',
        '#attributes' => [
          'srcdoc' => $document,
          'sandbox' => 'allow-popups allow-popups-to-escape-sandbox',
          'referrerpolicy' => 'no-referrer',
          'title' => (string) $this->t('The email'),
          'style' => 'width: 100%; height: 70vh; border: 1px solid #ccc; background: #fff;',
        ],
      ];
      $build['text'] = [
        '#type' => 'details',
        '#title' => $this->t('Its plain-text copy'),
        'body' => ['#type' => 'html_tag', '#tag' => 'pre', 'content' => ['#plain_text' => $copy['text']], '#attributes' => ['style' => 'white-space: pre-wrap;']],
      ];
    }
    else {
      $build['email'] = [
        '#type' => 'html_tag',
        '#tag' => 'pre',
        'content' => ['#plain_text' => $copy['text']],
        '#attributes' => ['style' => 'white-space: pre-wrap; border: 1px solid #ccc; padding: 1em; background: #fff;'],
      ];
    }
    $build['back'] = $back;
    return $build;
  }

  public function title(string $group_id): string {
    try {
      return $this->manager->getGroup((int) $group_id)['name'];
    }
    catch (BibleManagerException) {
      return (string) $this->t('Group');
    }
  }

  /**
   * One group: what it is, the send buttons, the members (with Edit and Remove) and the messages sent.
   */
  public function view(string $group_id): array {
    $back = ['#type' => 'link', '#title' => $this->t('Back to the groups'), '#url' => Url::fromRoute('bible_admin.groups')];
    try {
      $group = $this->manager->getGroup((int) $group_id);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return ['back' => $back];
    }
    $id = ['group_id' => $group['id']];
    // A team (2026-12-18) is a group with positions: the same page, in its own words.
    $isTeam = ($group['kind'] ?? 'group') === 'team';
    if ($isTeam) {
      $back = ['#type' => 'link', '#title' => $this->t('Back to the teams'), '#url' => Url::fromRoute('bible_admin.teams')];
    }
    $linkedName = $isTeam ? ($group['linked_planning_center_team_name'] ?? '') : ($group['linked_planning_center_group_name'] ?? '');
    // Nothing about Planning Center while its token is not saved (the owner's rule, 2026-12-19).
    $hasPlanningCenter = PlanningCenterAccess::isSetUp();
    $active = count(array_filter($group['members'], fn ($member) => !$member['stopped']));
    $button = fn (string $title, string $route, array $parameters, bool $primary = FALSE) => [
      '#type' => 'link',
      '#title' => $title,
      '#url' => Url::fromRoute($route, $parameters),
      '#attributes' => ['class' => array_filter(['button', 'button--small', $primary ? 'button--primary' : NULL])],
    ];

    $build = [
      '#cache' => ['max-age' => 0],
      // The Description (one line; the title of its sign-up sheet), when it has one.
      'headline' => ($group['headline'] ?? '') === '' ? [] : ['#type' => 'html_tag', '#tag' => 'p', '#value' => $group['headline'], '#attributes' => ['class' => ['group-headline'], 'style' => 'font-size: 1.15em; font-weight: 600;']],
      // The leader's notes: from the editor (cleaned HTML; #markup filters it again), or plain text from before.
      'description' => $group['description'] === '' ? [] : (GroupEditor::isHtml($group['description'])
        ? ['#type' => 'container', '#attributes' => ['class' => ['group-notes']], 'notes' => ['#markup' => $group['description']]]
        : ['#type' => 'html_tag', '#tag' => 'p', '#value' => $group['description'], '#attributes' => ['style' => 'white-space: pre-wrap;']]),
      'leader' => [
        '#type' => 'container',
        '#attributes' => ['class' => ['group-leader'], 'style' => 'margin: 1em 0;'],
        'line' => [
          '#markup' => $this->t('Led by @name. Replies to its emails go to @address.', [
            '@name' => $group['owner_name'] ?: $this->t('(no name)'),
            '@address' => $group['owner_email'] ?: $this->t('(no address: set one on your Drupal account)'),
          ]),
        ],
        // Those who administer all groups can give it another leader (on Change the group; the owner asked for
        // the link here, 2026-11-16, as the choice was easy to miss there).
        'change' => $this->currentUser()->hasPermission('administer groups') ? [
          '#prefix' => ' ',
          '#type' => 'link',
          '#title' => $this->t('Change the leader'),
          '#url' => Url::fromRoute('bible_admin.group_edit', $id, ['fragment' => 'edit-leader']),
        ] : [],
      ],
      // The Planning Center group it is linked to (Change the group; 2026-12-18), when it is.
      'planning_center_link' => !$hasPlanningCenter || empty($group[$isTeam ? 'linked_planning_center_team_id' : 'linked_planning_center_group_id']) ? [] : [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $isTeam
          ? $this->t('Linked to the Planning Center team @name.', ['@name' => $linkedName !== '' ? '“' . $linkedName . '”' : $this->t('(no longer on the site)')])
          : $this->t('Linked to the Planning Center group @name.', ['@name' => $linkedName !== '' ? '“' . $linkedName . '”' : $this->t('(no longer on the site)')]),
      ],
      // Can View Songs (Change the team; 2026-12-20).
      'can_view_songs' => !$hasPlanningCenter || !$isTeam || empty($group['can_view_songs']) ? [] : [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $this->t('Its members can view the Planning Center songs (Team songs in their account menu).'),
      ],
      // Hide from tasks (Change the team; 2026-12-25).
      'hide_from_tasks' => empty($group['hide_from_tasks']) ? [] : [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $this->t('It is hidden from tasks: its tasks are not on the Tasks list or offered to members. Untick “Hide from tasks” on Change the team to bring them back.'),
      ],
      // Birthday Reminders (Change the group; 2026-12-22).
      'birthday_reminders' => empty($group['birthday_reminders']) ? [] : [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => empty($group['owner_email'])
          ? $this->t('Birthday Reminders are on, but the leader has no email address, so none can be sent.')
          : $this->t('Birthday Reminders are on: the leader is emailed 3 days before each member’s birthday.'),
      ],
      'send_heading' => ['#type' => 'html_tag', '#tag' => 'h2', '#value' => $isTeam ? $this->t('Send to the team') : $this->t('Send to the group')],
      'send_note' => [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $this->formatPlural($active, 'Goes to the one member who has not stopped the group\'s messages.', 'Goes to the @count members who have not stopped the group\'s messages.'),
      ],
      'send' => [
        '#type' => 'container',
        '#attributes' => ['class' => ['form-actions']],
        'message' => $button((string) $this->t('Send a message'), 'bible_admin.group_send', $id + ['kind' => 'message'], TRUE),
        'verse' => $button((string) $this->t('Send a verse card'), 'bible_admin.group_send', $id + ['kind' => 'verse']),
        'picture' => $button((string) $this->t('Send a picture message'), 'bible_admin.group_send', $id + ['kind' => 'picture']),
        // A notice (2026-12-03): the banner on the site's Welcome page for each member with an account (GroupNoticeForm).
        'notice' => [
          '#type' => 'link',
          '#title' => $this->t('Send a notice'),
          '#url' => Url::fromRoute('bible_admin.group_notice', $id),
          '#attributes' => [
            'class' => ['button', 'button--small', 'use-ajax'],
            'data-dialog-type' => 'modal',
            'data-dialog-options' => json_encode(['width' => 700, 'title' => (string) $this->t('Send a notice to @group', ['@group' => $group['name']])]),
            'title' => (string) $this->t('A message on the site (the banner on its Welcome page) for each member with a site account'),
          ],
        ],
      ],
      'schedule_heading' => ['#type' => 'html_tag', '#tag' => 'h2', '#value' => $this->t('Scheduled')],
      'schedule_actions' => [
        '#type' => 'container',
        '#attributes' => ['class' => ['form-actions']],
        'add' => $button((string) $this->t('Add a scheduled email'), 'bible_admin.group_schedule_add', $id, TRUE),
      ],
      'schedules' => $this->scheduleTable($group),
      'members_heading' => ['#type' => 'html_tag', '#tag' => 'h2', '#value' => $this->t('Members (@count)', ['@count' => count($group['members'])])],
      'member_actions' => [
        '#type' => 'container',
        '#attributes' => ['class' => ['form-actions']],
        'add' => $button((string) $this->t('Add a member'), 'bible_admin.group_member_add', $id, TRUE),
        // Import (2026-12-16): everyone with the Planning Center memberships chosen (GroupImportForm).
        'import' => $hasPlanningCenter ? $button((string) $this->t('Import'), 'bible_admin.group_import', $id) : [],
        // Sync Group (2026-12-18): this group and its Planning Center group only, both ways, adding only. For a group
        // made from a Planning Center group or linked to one, and those who administer all groups.
        // Sync Team for a team (planning_center_teams.sync_one_team): its Planning Center team, adding only.
        'sync' => $hasPlanningCenter && $this->isTied($group) && $this->currentUser()->hasPermission('administer groups')
          ? $button((string) ($isTeam ? $this->t('Sync Team') : $this->t('Sync Group')), 'bible_admin.group_planning_center_sync', $id) : [],
        // Every note on this group's members on one page (2026-12-03).
        'notes' => $button((string) $this->t('Member notes'), 'bible_admin.member_notes', $id),
        'edit' => $button((string) ($isTeam ? $this->t('Change the team') : $this->t('Change the group')), 'bible_admin.group_edit', $id),
        'delete' => $button((string) ($isTeam ? $this->t('Delete the team') : $this->t('Delete the group')), 'bible_admin.group_delete', $id),
      ],
    ];
    if ($isTeam) {
      $build = $this->withPositions($build, $group);
    }

    $rows = [];
    // Each member's picture at the start of their row (2026-12-21); contacts have the outline.
    $pictures = PersonPicture::load($this->manager, array_column($group['members'], 'user_id'));
    foreach ($group['members'] as $member) {
      $links = [];
      // A team member's positions on the team (the multi-select, 2026-12-18), in a box over the page.
      if ($isTeam) {
        $links[] = ['title' => $this->t('Positions'), 'url' => Url::fromRoute('bible_admin.team_member_positions', $id + ['member_id' => $member['id']], ['attributes' => [
          'class' => ['use-ajax'],
          'data-dialog-type' => 'modal',
          'data-dialog-options' => json_encode(['width' => 550, 'title' => (string) $this->t('Positions of @name', ['@name' => $member['name'] ?: $member['email']])]),
        ]])];
      }
      if (!$member['is_account']) {
        $links[] = ['title' => $this->t('Edit'), 'url' => Url::fromRoute('bible_admin.group_member_edit', $id + ['member_id' => $member['id']])];
      }
      // The undo for scheduled emails the member stopped (2026-11-17, the owner's request).
      if (!empty($member['schedules_stopped']) || !empty($member['stopped_schedules'])) {
        $links[] = ['title' => $this->t('Start scheduled emails again'), 'url' => Url::fromRoute('bible_admin.group_member_restart_schedules', $id + ['member_id' => $member['id']])];
      }
      // Call (a voice call, 2026-12-02) for a member with a phone whose account is not closed.
      if ($member['phone'] !== '' && empty($member['closed'])
        && ($call = $this->callLink(Url::fromRoute('bible_admin.group_member_call', $id + ['member_id' => $member['id']]), $member['name'] ?: $member['email']))) {
        $links[] = $call;
      }
      // Notes on this member in this group (2026-12-03), in a box over the page.
      $links[] = ['title' => $this->t('Notes'), 'url' => Url::fromRoute('bible_admin.group_member_notes', $id + ['member_id' => $member['id']], ['attributes' => [
        'class' => ['use-ajax'],
        'data-dialog-type' => 'modal',
        'data-dialog-options' => json_encode(['width' => 650, 'title' => (string) $this->t('Notes on @name', ['@name' => $member['name'] ?: $member['email']])]),
      ]])];
      $links[] = ['title' => $this->t('Remove'), 'url' => Url::fromRoute('bible_admin.group_member_remove', $id + ['member_id' => $member['id']])];
      // The name of a member with a site account links to their entry on Site users, for those who may open
      // it (administer site users; a Group leader may not, and sees the name only). Contacts have no entry.
      $name = $member['name'] !== '' ? $member['name'] : '—';
      $nameCell = ['#plain_text' => $name];
      // A contact (no site account) has Edit among its Operations, so its name opens that Edit page (2026-12-21,
      // the owner's rule: the first column of a line with Edit links to it).
      if (!$member['is_account']) {
        $nameCell = EditLink::title($name, Url::fromRoute('bible_admin.group_member_edit', $id + ['member_id' => $member['id']]));
      }
      elseif (!empty($member['user_id'])) {
        $siteUser = Url::fromRoute('bible_admin.site_user_edit', ['user_id' => $member['user_id']]);
        if ($siteUser->access()) {
          $nameCell = ['#type' => 'link', '#title' => $name, '#url' => $siteUser];
        }
      }
      // The address opens a box to email this member alone (GroupMemberEmailForm, in a dialog); not for a
      // member who stopped the group's messages or has not confirmed their address (it would be refused).
      $emailCell = ['#plain_text' => $member['email']];
      if ($member['email'] !== '' && !$member['stopped'] && ($member['confirmed'] ?? TRUE)) {
        $emailCell = [
          '#type' => 'link',
          '#title' => $member['email'],
          '#url' => Url::fromRoute('bible_admin.group_member_email', $id + ['member_id' => $member['id']]),
          '#attributes' => [
            'class' => ['use-ajax'],
            'data-dialog-type' => 'modal',
            'data-dialog-options' => json_encode(['width' => 600, 'title' => (string) $this->t('Email @name', ['@name' => $member['name'] ?: $member['email']])]),
            'title' => (string) $this->t('Email this member only'),
          ],
        ];
      }
      // A leader of the team in Planning Center is marked beside the name (the site's own leader is the group's).
      if (!empty($member['planning_center_leader']) && $hasPlanningCenter) {
        $nameCell = ['name' => $nameCell, 'leader' => ['#markup' => ' <em>' . $this->t('(Planning Center leader)') . '</em>']];
      }
      $row = [
        PersonPicture::cell($pictures, $member['is_account'] ? (int) ($member['user_id'] ?? 0) : NULL, $member['name'] ?: $member['email']),
        ['data' => $nameCell],
        ['data' => $emailCell],
        ['data' => ['#plain_text' => $member['phone']]],
        ['data' => ['#plain_text' => (string) ($member['is_account'] ? $this->t('Site account') : $this->t('Contact'))]],
      ];
      if ($isTeam) {
        $row[] = ['data' => ['#plain_text' => implode(', ', array_map(fn ($position) => $position['name'], $member['positions'] ?? [])) ?: '—']];
      }
      $row[] = ['data' => ['#plain_text' => $this->receives($member)]];
      $row[] = ['data' => ['#type' => 'operations', '#links' => $links]];
      $rows[] = $row;
    }
    $header = [PersonPicture::header(), $this->t('Name'), $this->t('Email'), $this->t('Phone'), $this->t('Kind')];
    if ($isTeam) {
      $header[] = $this->t('Positions');
    }
    $header[] = $this->t('Gets messages by');
    $header[] = $this->t('Operations');
    $build['members'] = [
      '#type' => 'table',
      '#header' => $header,
      '#rows' => $rows,
      '#empty' => $this->t('No members yet. Use "Add a member".'),
      '#attached' => ['library' => ['core/drupal.dialog.ajax', 'bible_admin/person_pictures']],
    ];

    // The notices sent, to change or delete (2026-12-22, the owner's request).
    $build['notices_heading'] = ['#type' => 'html_tag', '#tag' => 'h2', '#value' => $this->t('Notices')];
    try {
      $build['notices'] = NoticeList::build($this->manager->listNotices('group', (int) $group['id']), 'group', (int) $group['id']);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
    }

    $sent = [];
    foreach ($group['sent'] as $message) {
      $kind = match ($message['kind']) {
        'verse' => $this->t('Verse card'),
        'picture' => $this->t('Picture message'),
        'notice' => $this->t('Notice'),
        default => $this->t('Message'),
      };
      $sent[] = [
        str_replace('T', ' ', substr($message['sent_at'], 0, 16)),
        (string) $kind,
        $message['subject'],
        $message['kind'] === 'notice' ? (string) $this->t('@count on the site@more', [
          '@count' => $message['emailed'],
          '@more' => $message['skipped'] ? ', ' . $message['skipped'] . ' without' : '',
        ]) : (string) $this->t('@emailed emailed, @texted texted@more', [
          '@emailed' => $message['emailed'],
          '@texted' => $message['texted'],
          '@more' => ($message['skipped'] ? ', ' . $message['skipped'] . ' skipped' : '') . ($message['failed'] ? ', ' . $message['failed'] . ' failed' : ''),
        ]),
        $message['sent_by'],
        // The copy kept of the email as it went out (2026-11-18, the owner's request); none for older messages
        // or a send that emailed nobody.
        ['data' => empty($message['has_copy']) ? ['#plain_text' => ''] : [
          '#type' => 'link',
          '#title' => $this->t('View'),
          '#url' => Url::fromRoute('bible_admin.group_sent_copy', $id + ['message_id' => $message['id']]),
          '#attributes' => ['title' => (string) $this->t('The email as it was sent')],
        ]],
      ];
    }
    $build['sent_heading'] = ['#type' => 'html_tag', '#tag' => 'h2', '#value' => $this->t('Sent')];
    $build['sent'] = [
      '#type' => 'table',
      '#header' => [$this->t('When (UTC)'), $this->t('Kind'), $this->t('Subject'), $this->t('Reached'), $this->t('By'), $this->t('Email')],
      '#rows' => $sent,
      '#empty' => $isTeam ? $this->t('Nothing has been sent to this team yet.') : $this->t('Nothing has been sent to this group yet.'),
    ];
    $build['back'] = $back;
    return $build;
  }

  /**
   * A team's positions, placed before its members: each position, where it came from, how many members have it,
   * and Rename and Delete for the site's own (those from Planning Center follow Planning Center and are read only).
   */
  private function withPositions(array $build, array $group): array {
    $id = ['group_id' => $group['id']];
    // The From column only while Planning Center is set up (the owner's rule, 2026-12-19).
    $hasPlanningCenter = PlanningCenterAccess::isSetUp();
    $rows = [];
    foreach ($group['positions'] ?? [] as $position) {
      $parameters = $id + ['position_id' => $position['id']];
      $rows[] = array_filter([
        ['data' => ['#plain_text' => $position['name']]],
        $hasPlanningCenter ? ['data' => ['#plain_text' => (string) ($position['from_planning_center'] ? $this->t('Planning Center') : $this->t('This site'))]] : NULL,
        ['data' => ['#plain_text' => (string) $position['member_count']]],
        ['data' => $position['from_planning_center'] ? ['#plain_text' => (string) $this->t('Read only')] : ['#type' => 'operations', '#links' => [
          ['title' => $this->t('Rename'), 'url' => Url::fromRoute('bible_admin.team_position_edit', $parameters)],
          ['title' => $this->t('Delete'), 'url' => Url::fromRoute('bible_admin.team_position_delete', $parameters)],
        ]]],
      ]);
    }
    $positions = [
      'positions_heading' => ['#type' => 'html_tag', '#tag' => 'h2', '#value' => $this->t('Positions (@count)', ['@count' => count($rows)])],
      'position_actions' => [
        '#type' => 'container',
        '#attributes' => ['class' => ['form-actions']],
        'add' => [
          '#type' => 'link',
          '#title' => $this->t('Add a position'),
          '#url' => Url::fromRoute('bible_admin.team_position_add', $id),
          '#attributes' => ['class' => ['button', 'button--small']],
        ],
        'all' => $rows ? [
          '#type' => 'link',
          '#title' => $this->t('Assign positions to all members'),
          '#url' => Url::fromRoute('bible_admin.team_all_positions', $id),
          '#attributes' => ['class' => ['button', 'button--small']],
        ] : [],
        'generate' => $this->generateTasksLink($group),
      ],
      'positions' => [
        '#type' => 'table',
        '#header' => array_values(array_filter([$this->t('Position'), $hasPlanningCenter ? $this->t('From') : NULL, $this->t('Members'), $this->t('Operations')])),
        '#rows' => array_map('array_values', $rows),
        '#empty' => $hasPlanningCenter ? $this->t('No positions yet. Add one, or link the team to a Planning Center team and sync it to bring in its positions.') : $this->t('No positions yet. Add one.'),
      ],
    ];
    // Put them just before the members.
    $result = [];
    foreach ($build as $key => $value) {
      if ($key === 'members_heading') {
        $result += $positions;
      }
      $result[$key] = $value;
    }
    return $result;
  }

  /**
   * Generate tasks (GenerateTeamTasksForm) beside the position buttons, for a team with positions from Planning Center
   * when the user may keep tasks; the same button is on the team's Change the team page.
   */
  private function generateTasksLink(array $group): array {
    // Hidden while the Planning Center token is not saved (the owner's rule, 2026-12-19).
    if (!PlanningCenterAccess::isSetUp()) {
      return [];
    }
    $fromPlanningCenter = array_filter($group['positions'] ?? [], fn(array $position): bool => !empty($position['from_planning_center']));
    if (!$fromPlanningCenter) {
      return [];
    }
    $url = Url::fromRoute('bible_admin.team_generate_tasks', ['group_id' => $group['id']]);
    if (!$url->access()) {
      return [];
    }
    return [
      '#type' => 'link',
      '#title' => $this->t('Generate tasks'),
      '#url' => $url,
      '#attributes' => ['class' => ['button', 'button--small']],
    ];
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

}
