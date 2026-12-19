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
 * Adds one of the site's own positions to a team, or renames one (teams, 2026-12-18). Positions from Planning
 * Center follow Planning Center and cannot be renamed here.
 */
class TeamPositionForm extends FormBase {

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_team_position';
  }

  public function buildForm(array $form, FormStateInterface $form_state, string $group_id = '', ?string $position_id = NULL): array {
    $form['#cache'] = ['max-age' => 0];
    try {
      $team = $this->manager->getGroup((int) $group_id);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return ['back' => ['#type' => 'link', '#title' => $this->t('Back to the teams'), '#url' => Url::fromRoute('bible_admin.teams')]];
    }
    $back = Url::fromRoute('bible_admin.group', ['group_id' => $team['id']]);
    if (($team['kind'] ?? 'group') !== 'team') {
      $this->messenger()->addError($this->t('Only teams have positions.'));
      return ['back' => ['#type' => 'link', '#title' => $this->t('Back to the group'), '#url' => $back]];
    }
    $position = NULL;
    if ($position_id !== NULL) {
      foreach ($team['positions'] as $each) {
        if ((int) $each['id'] === (int) $position_id) {
          $position = $each;
        }
      }
      if ($position === NULL || $position['from_planning_center']) {
        $this->messenger()->addError($position === NULL
          ? $this->t('That position is not on the team (it may have been deleted).')
          : (PlanningCenterAccess::isSetUp() ? $this->t('That position comes from Planning Center: its name follows Planning Center.') : $this->t('That position is read only.')));
        return ['back' => ['#type' => 'link', '#title' => $this->t('Back to the team'), '#url' => $back]];
      }
      $form_state->set('position_id', (int) $position['id']);
    }
    $form_state->set('group_id', (int) $team['id']);
    $form['name'] = [
      '#type' => 'textfield',
      '#title' => $this->t('Position on “@team”', ['@team' => $team['name']]),
      '#default_value' => $position['name'] ?? '',
      '#maxlength' => 100,
      '#required' => TRUE,
      '#description' => $this->t('Such as Greeter, Usher or Coffee. Then give it to members with Positions beside each member.'),
    ];
    $form['actions'] = ['#type' => 'actions'];
    $form['actions']['submit'] = ['#type' => 'submit', '#value' => $position === NULL ? $this->t('Add the position') : $this->t('Save')];
    $form['actions']['cancel'] = [
      '#type' => 'link',
      '#title' => $this->t('Cancel'),
      '#url' => $back,
      '#attributes' => ['class' => ['button']],
    ];
    return $form;
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    $groupId = (int) $form_state->get('group_id');
    $positionId = $form_state->get('position_id');
    try {
      $position = $this->manager->saveTeamPosition($groupId, $positionId === NULL ? NULL : (int) $positionId, (string) $form_state->getValue('name'));
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      $form_state->setRebuild();
      return;
    }
    $this->messenger()->addStatus($positionId === NULL
      ? $this->t('Added the position “@name”.', ['@name' => $position['name']])
      : $this->t('Renamed it “@name”.', ['@name' => $position['name']]));
    $form_state->setRedirect('bible_admin.group', ['group_id' => $groupId]);
  }

}
