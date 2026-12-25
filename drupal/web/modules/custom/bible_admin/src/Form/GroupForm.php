<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\bible_admin\PlanningCenterAccess;
use Drupal\bible_admin\GroupEditor;
use Drupal\Core\Entity\EntityTypeManagerInterface;
use Drupal\Core\Form\FormBase;
use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;

/**
 * Makes a group (led by the user making it) or changes its name and description; someone who administers all
 * groups can also give it another leader (the owner's request, 2026-11-16). The same form makes and changes a team
 * (2026-12-18: kind 'team', from Make a team), which may be linked to a Planning Center team instead of a group.
 */
class GroupForm extends FormBase {

  public function __construct(protected BibleManager $manager, protected EntityTypeManagerInterface $entityTypes) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'), $container->get('entity_type.manager'));
  }

  /**
   * The Drupal users who can lead groups (active, with "lead groups" or "administer groups"), by name, and the
   * group's own leader in any case.
   */
  protected function leaderOptions(int $currentLeader): array {
    $options = [];
    foreach ($this->entityTypes->getStorage('user')->loadByProperties(['status' => 1]) as $user) {
      if ($user->id() && ((int) $user->id() === $currentLeader || $user->hasPermission('lead groups') || $user->hasPermission('administer groups'))) {
        $options[(int) $user->id()] = $user->getDisplayName() . ($user->getEmail() ? ' (' . $user->getEmail() . ')' : '');
      }
    }
    natcasesort($options);
    return $options;
  }

  public function getFormId(): string {
    return 'bible_admin_group';
  }

  public function buildForm(array $form, FormStateInterface $form_state, ?string $group_id = NULL, string $kind = 'group'): array {
    $form['#cache'] = ['max-age' => 0];
    $group = NULL;
    $kind = $kind === 'team' ? 'team' : 'group';
    if ($group_id !== NULL) {
      try {
        $group = $this->manager->getGroup((int) $group_id);
      }
      catch (BibleManagerException $exception) {
        $this->messenger()->addError($exception->getMessage());
        return ['back' => ['#type' => 'link', '#title' => $this->t('Back to the groups'), '#url' => Url::fromRoute('bible_admin.groups')]];
      }
      $form_state->set('group_id', (int) $group['id']);
      $kind = ($group['kind'] ?? 'group') === 'team' ? 'team' : 'group';
    }
    $form_state->set('kind', $kind);
    $isTeam = $kind === 'team';
    if ($group === NULL && $isTeam) {
      $form['#title'] = $this->t('Make a team');
    }
    $form['name'] = [
      '#type' => 'textfield',
      '#title' => $this->t('Name'),
      '#default_value' => $group['name'] ?? '',
      '#maxlength' => 200,
      '#required' => TRUE,
      '#description' => $this->t('Shown in the subject of verse cards and at the foot of every email, such as “Smith family care group”.'),
    ];
    // The Description (2026-11-27, the owner's request): one line, the title of the group's sign-up sheet.
    $form['headline'] = [
      '#type' => 'textfield',
      '#title' => $this->t('Description'),
      '#default_value' => $group['headline'] ?? '',
      '#maxlength' => 120,
      '#description' => $this->t('One line, such as “After Church Fellowship Time - Thank you for Serving the Body”. It is the title of the group’s sign-up sheet (Scheduled tasks); with none, the name is used.'),
    ];
    if ($group !== NULL && $this->currentUser()->hasPermission('administer groups')) {
      $form['leader'] = [
        '#type' => 'select',
        '#title' => $this->t('Leader'),
        '#options' => $this->leaderOptions((int) $group['owner_uid']),
        '#default_value' => (int) $group['owner_uid'],
        '#required' => TRUE,
        '#description' => $this->t('The group moves to the person chosen: only they (and those who administer all groups) see it, and replies to its emails go to their address. The list holds the Drupal users who can lead groups; give someone the Group leader role to add them.'),
      ];
    }
    // A group made on the site can be linked to a Planning Center group (2026-12-18, the owner's request), and a team
    // to a Planning Center team: only when Planning Center is set up and some were imported from it; none to start.
    // Never by name (the owner's rule).
    $linkField = $isTeam ? 'linked_planning_center_team_id' : 'linked_planning_center_group_id';
    if (PlanningCenterAccess::isSetUp() && empty($group[$isTeam ? 'planning_center_team_id' : 'planning_center_group_id'])) {
      try {
        $choices = $this->manager->planningCenterGroupLinkChoices($kind);
      }
      catch (BibleManagerException $exception) {
        $choices = ['set_up' => FALSE, 'groups' => []];
      }
      if ($choices['set_up'] && $choices['groups']) {
        $options = [];
        foreach ($choices['groups'] as $choice) {
          $options[(string) $choice['id']] = $choice['name'];
        }
        $current = (string) ($group[$linkField] ?? '');
        if ($current !== '' && !isset($options[$current])) {
          $options[$current] = (string) ($isTeam ? $this->t('(a Planning Center team no longer on the site)') : $this->t('(a Planning Center group no longer on the site)'));
        }
        $form[$linkField] = [
          '#type' => 'select',
          '#title' => $isTeam ? $this->t('Planning Center team') : $this->t('Planning Center group'),
          '#options' => $options,
          '#empty_option' => $this->t('- No association -'),
          '#empty_value' => '',
          '#default_value' => $current,
          '#description' => $isTeam
            ? $this->t('Optionally link this team to one of the teams imported from Planning Center Services. Sync Team then works on that team, and the sync brings in its members and their positions.')
            : $this->t('Optionally link this group to one of the groups imported from Planning Center.'),
        ];
      }
    }
    // The editor (GroupEditor; the owner's request, 2026-11-17).
    $form['description'] = GroupEditor::field((string) $this->t('Notes (only the leader and those who administer all groups see them)'), (string) ($group['description'] ?? ''), 3, FALSE);
    // Birthday Reminders (2026-12-22, the owner's request), for groups and teams.
    $form['birthday_reminders'] = [
      '#type' => 'checkbox',
      '#title' => $this->t('Birthday Reminders'),
      '#default_value' => !empty($group['birthday_reminders']),
      '#description' => $isTeam
        ? $this->t('Email the leader of the team 3 days before each member’s birthday, with the member’s name and the date. Members with no birthday on their site account are left out.')
        : $this->t('Email the leader of the group 3 days before each member’s birthday, with the member’s name and the date. Members with no birthday on their site account are left out.'),
    ];
    // Hide from tasks (2026-12-25, the owner's request), for a team; with or without Planning Center.
    if ($isTeam) {
      $form['hide_from_tasks'] = [
        '#type' => 'checkbox',
        '#title' => $this->t('Hide from tasks'),
        '#default_value' => !empty($group['hide_from_tasks']),
        '#description' => $this->t('While it is ticked, the team is not offered when a task is added or changed, its tasks are left out of the Tasks list, and members are not offered them under Add a task on My schedule. Nothing is deleted: people already scheduled keep their places and reminders. Untick it to bring everything back.'),
      ];
    }
    // Can View Songs (2026-12-20, the owner's request): a team's members may view the Planning Center songs on the
    // site (Team songs in their account menu), never download them. Not synced with Planning Center.
    if ($isTeam && PlanningCenterAccess::isSetUp()) {
      $form['can_view_songs'] = [
        '#type' => 'checkbox',
        '#title' => $this->t('Can View Songs'),
        '#default_value' => !empty($group['can_view_songs']),
        '#description' => $this->t('Members of this team with a site account may view the Planning Center songs (lyrics, chord charts and attachments) on Team songs in their account menu. They cannot download them. This is never sent to Planning Center.'),
      ];
    }
    // Generate tasks (2026-12-19, the owner's request: on each team's own edit page, for that team only): for a team
    // tied to a Planning Center team, and those who keep tasks.
    if ($group !== NULL && $isTeam && PlanningCenterAccess::isSetUp() && (!empty($group['planning_center_team_id']) || !empty($group['linked_planning_center_team_id']))) {
      $generate = Url::fromRoute('bible_admin.team_generate_tasks', ['group_id' => $group['id']]);
      if ($generate->access()) {
        $form['generate_tasks'] = [
          '#type' => 'details',
          '#title' => $this->t('Tasks for this team’s positions'),
          '#open' => TRUE,
          'about' => [
            '#type' => 'html_tag',
            '#tag' => 'p',
            '#value' => $this->t('Makes a task, every Sunday with no notices, for each of this team’s Planning Center positions that has no task yet. Only this team is changed.'),
          ],
          'button' => [
            '#type' => 'link',
            '#title' => $this->t('Generate tasks'),
            '#url' => $generate,
            '#attributes' => ['class' => ['button', 'button--small']],
          ],
        ];
      }
    }
    $form['actions'] = ['#type' => 'actions'];
    $form['actions']['submit'] = ['#type' => 'submit', '#value' => $group === NULL ? ($isTeam ? $this->t('Make the team') : $this->t('Make the group')) : $this->t('Save')];
    $form['actions']['cancel'] = [
      '#type' => 'link',
      '#title' => $this->t('Cancel'),
      '#url' => $group === NULL ? Url::fromRoute($isTeam ? 'bible_admin.teams' : 'bible_admin.groups') : Url::fromRoute('bible_admin.group', ['group_id' => $group['id']]),
      '#attributes' => ['class' => ['button']],
    ];
    return $form;
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    $groupId = $form_state->get('group_id');
    $kind = (string) ($form_state->get('kind') ?: 'group');
    try {
      $leaderId = $form_state->getValue('leader');
      $leader = $leaderId ? $this->entityTypes->getStorage('user')->load((int) $leaderId) : NULL;
      $group = $this->manager->saveGroup($groupId === NULL ? NULL : (int) $groupId, (string) $form_state->getValue('name'), GroupEditor::value($form_state->getValue('description')), $leader, (string) $form_state->getValue('headline'),
        // NULL (no drop-down shown) keeps the link as it is.
        $form_state->hasValue('linked_planning_center_group_id') ? (string) $form_state->getValue('linked_planning_center_group_id') : NULL,
        $kind,
        $form_state->hasValue('linked_planning_center_team_id') ? (string) $form_state->getValue('linked_planning_center_team_id') : NULL,
        $form_state->hasValue('can_view_songs') ? (bool) $form_state->getValue('can_view_songs') : NULL,
        (bool) $form_state->getValue('birthday_reminders'),
        $form_state->hasValue('hide_from_tasks') ? (bool) $form_state->getValue('hide_from_tasks') : NULL);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      $form_state->setRebuild();
      return;
    }
    $this->messenger()->addStatus($groupId === NULL
      ? ($kind === 'team'
        ? $this->t('Made the team “@name”. Now add its positions and members.', ['@name' => $group['name']])
        : $this->t('Made the group “@name”. Now add its members.', ['@name' => $group['name']]))
      : $this->t('Saved “@name”.', ['@name' => $group['name']]));
    $form_state->setRedirect('bible_admin.group', ['group_id' => $group['id']]);
  }

}
