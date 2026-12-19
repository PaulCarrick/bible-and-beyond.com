<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\PlanningCenterAccess;
use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\Core\Form\ConfirmFormBase;
use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;

/**
 * Asks before deleting one of the site's own positions from a team (the members who had it lose it; they stay on
 * the team). Positions from Planning Center are not deleted here.
 */
class DeleteTeamPositionForm extends ConfirmFormBase {

  protected ?array $team = NULL;

  protected ?array $position = NULL;

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_delete_team_position';
  }

  public function buildForm(array $form, FormStateInterface $form_state, string $group_id = '', string $position_id = ''): array {
    try {
      $this->team = $this->manager->getGroup((int) $group_id);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return ['back' => ['#type' => 'link', '#title' => $this->t('Back to the teams'), '#url' => Url::fromRoute('bible_admin.teams')]];
    }
    foreach ($this->team['positions'] ?? [] as $position) {
      if ((int) $position['id'] === (int) $position_id) {
        $this->position = $position;
      }
    }
    if ($this->position === NULL || $this->position['from_planning_center']) {
      $this->messenger()->addError($this->position === NULL
        ? $this->t('That position is not on the team (it may have been deleted).')
        : (PlanningCenterAccess::isSetUp() ? $this->t('That position comes from Planning Center and is not deleted here.') : $this->t('That position is read only and is not deleted here.')));
      return ['back' => ['#type' => 'link', '#title' => $this->t('Back to the team'), '#url' => $this->getCancelUrl()]];
    }
    $form_state->set('group_id', (int) $this->team['id']);
    $form_state->set('position_id', (int) $this->position['id']);
    $form = parent::buildForm($form, $form_state);
    $form['#cache'] = ['max-age' => 0];
    return $form;
  }

  public function getQuestion() {
    return $this->t('Delete the position “@position” from “@team”?', [
      '@position' => $this->position['name'] ?? '',
      '@team' => $this->team['name'] ?? '',
    ]);
  }

  public function getDescription() {
    return $this->formatPlural((int) ($this->position['member_count'] ?? 0),
      'One member has it; they lose it and stay on the team.',
      '@count members have it; they lose it and stay on the team.');
  }

  public function getConfirmText() {
    return $this->t('Delete');
  }

  public function getCancelUrl(): Url {
    return $this->team ? Url::fromRoute('bible_admin.group', ['group_id' => $this->team['id']]) : Url::fromRoute('bible_admin.teams');
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    $groupId = (int) $form_state->get('group_id');
    try {
      $position = $this->manager->deleteTeamPosition($groupId, (int) $form_state->get('position_id'));
      $this->messenger()->addStatus($this->t('Deleted the position “@name”.', ['@name' => $position['name']]));
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
    }
    $form_state->setRedirect('bible_admin.group', ['group_id' => $groupId]);
  }

}
