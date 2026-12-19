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
 * Assign positions to all members: asks, then gives every member of the team every one of its positions (the
 * owner's request, 2026-12-18). Only adds, and only on the site; Planning Center is changed only by Sync Team.
 */
class TeamAllPositionsForm extends ConfirmFormBase {

  protected ?array $team = NULL;

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_team_all_positions';
  }

  public function buildForm(array $form, FormStateInterface $form_state, string $group_id = ''): array {
    try {
      $this->team = $this->manager->getGroup((int) $group_id);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return ['back' => ['#type' => 'link', '#title' => $this->t('Back to the teams'), '#url' => Url::fromRoute('bible_admin.teams')]];
    }
    if (($this->team['kind'] ?? 'group') !== 'team') {
      $this->messenger()->addError($this->t('Only a team has positions.'));
      return ['back' => ['#type' => 'link', '#title' => $this->t('Back to the group'), '#url' => $this->getCancelUrl()]];
    }
    $form_state->set('group_id', (int) $this->team['id']);
    $form = parent::buildForm($form, $form_state);
    $form['#cache'] = ['max-age' => 0];
    return $form;
  }

  public function getQuestion() {
    return $this->t('Give every member of “@team” every position?', ['@team' => $this->team['name'] ?? '']);
  }

  public function getDescription() {
    $names = array_map(fn ($position) => $position['name'], $this->team['positions'] ?? []);
    $arguments = [
      '@members' => count($this->team['members'] ?? []),
      '@positions' => implode(', ', $names),
    ];
    // Nothing about Planning Center while its token is not saved (the owner's rule, 2026-12-19).
    return PlanningCenterAccess::isSetUp()
      ? $this->t('Each of the @members members will hold every position: @positions. Positions they already hold stay; nothing is taken off. This changes the site only: Planning Center changes only if you press Sync Team, which then adds the Planning Center positions there too.', $arguments)
      : $this->t('Each of the @members members will hold every position: @positions. Positions they already hold stay; nothing is taken off.', $arguments);
  }

  public function getConfirmText() {
    return $this->t('Assign every position');
  }

  public function getCancelUrl(): Url {
    return $this->team ? Url::fromRoute('bible_admin.group', ['group_id' => $this->team['id']]) : Url::fromRoute('bible_admin.teams');
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    $groupId = (int) $form_state->get('group_id');
    try {
      $result = $this->manager->giveTeamEveryPosition($groupId);
      $this->messenger()->addStatus($this->formatPlural((int) $result['added'],
        'Every member now holds every position (one position was added).',
        'Every member now holds every position (@count positions were added).'));
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
    }
    $form_state->setRedirect('bible_admin.group', ['group_id' => $groupId]);
  }

}
