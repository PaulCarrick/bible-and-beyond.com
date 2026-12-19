<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\PlanningCenterAccess;
use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\Core\Form\FormBase;
use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;

/**
 * A member's positions on a team (2026-12-18, the owner's request: "for a given team and a given person ... a
 * multi-select ... that gives their positions for that team"). On the team page it opens in a box over the page;
 * without JavaScript it is a page of its own. Saving sets exactly the positions ticked; nothing changes in Planning
 * Center (Sync Team adds missing positions there). A Planning Center position taken off is not put back by the sync.
 */
class TeamMemberPositionsForm extends FormBase {

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_team_member_positions';
  }

  public function buildForm(array $form, FormStateInterface $form_state, string $group_id = '', string $member_id = ''): array {
    $form['#cache'] = ['max-age' => 0];
    try {
      $team = $this->manager->getGroup((int) $group_id);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return ['back' => ['#type' => 'link', '#title' => $this->t('Back to the teams'), '#url' => Url::fromRoute('bible_admin.teams')]];
    }
    $back = Url::fromRoute('bible_admin.group', ['group_id' => $team['id']]);
    $member = NULL;
    foreach ($team['members'] as $each) {
      if ((int) $each['id'] === (int) $member_id) {
        $member = $each;
      }
    }
    if (($team['kind'] ?? 'group') !== 'team' || $member === NULL) {
      $this->messenger()->addError($member === NULL
        ? $this->t('That member is not on the team (they may have been removed).')
        : $this->t('Only teams have positions.'));
      return ['back' => ['#type' => 'link', '#title' => $this->t('Back'), '#url' => $back]];
    }
    $form_state->set('group_id', (int) $team['id']);
    $form_state->set('member_id', (int) $member['id']);
    // Nothing about Planning Center while its token is not saved (the owner's rule, 2026-12-19).
    $hasPlanningCenter = PlanningCenterAccess::isSetUp();
    $options = [];
    foreach ($team['positions'] as $position) {
      $options[(int) $position['id']] = $position['name'] . ($position['from_planning_center'] && $hasPlanningCenter ? ' ' . $this->t('(Planning Center)') : '');
    }
    $held = array_map(fn ($position) => (int) $position['id'], $member['positions'] ?? []);
    $form['positions'] = [
      '#type' => 'checkboxes',
      '#title' => $this->t('Positions of @name on “@team”', ['@name' => $member['name'] ?: $member['email'], '@team' => $team['name']]),
      '#options' => $options,
      '#default_value' => $held,
      '#description' => $options
        ? ($hasPlanningCenter ? $this->t('Tick every position they fill on this team. Nothing changes in Planning Center from here; Sync Team adds positions there that are missing. A Planning Center position you take off is not given back by the sync.') : $this->t('Tick every position they fill on this team.'))
        : $this->t('The team has no positions yet. Add some on the team page with "Add a position".'),
    ];
    $form['actions'] = ['#type' => 'actions'];
    $form['actions']['submit'] = ['#type' => 'submit', '#value' => $this->t('Save'), '#access' => (bool) $options];
    $form['actions']['cancel'] = [
      '#type' => 'link',
      '#title' => $this->t('Cancel'),
      '#url' => $back,
      '#attributes' => ['class' => ['button', 'dialog-cancel']],
    ];
    return $form;
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    $groupId = (int) $form_state->get('group_id');
    try {
      $member = $this->manager->setTeamMemberPositions($groupId, (int) $form_state->get('member_id'), array_keys(array_filter((array) $form_state->getValue('positions'))));
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      $form_state->setRedirect('bible_admin.group', ['group_id' => $groupId]);
      return;
    }
    $names = implode(', ', array_map(fn ($position) => $position['name'], $member['positions'] ?? []));
    $this->messenger()->addStatus($names === ''
      ? $this->t('@name has no positions on the team now.', ['@name' => $member['name'] ?: $member['email']])
      : $this->t('@name: @positions.', ['@name' => $member['name'] ?: $member['email'], '@positions' => $names]));
    $form_state->setRedirect('bible_admin.group', ['group_id' => $groupId]);
  }

}
