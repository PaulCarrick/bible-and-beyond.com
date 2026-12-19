<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\bible_admin\PlanningCenterAccess;
use Drupal\Core\Form\FormBase;
use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;
use Symfony\Component\HttpKernel\Exception\AccessDeniedHttpException;

/**
 * Import people into a group (added 2026-12-16 at the owner's request). For now it takes one or more Planning
 * Center memberships ("Member", "Attender" ...) and adds every open site account that has one of them. Someone
 * already in the group is skipped, and nobody is ever taken out. Called "Import", not "membership import", as other
 * ways of choosing people are to come.
 */
class GroupImportForm extends FormBase {

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_group_import';
  }

  public function buildForm(array $form, FormStateInterface $form_state, ?int $group_id = NULL): array {
    // Only while Planning Center is set up (its token saved; the owner's rule, 2026-12-19).
    if (!PlanningCenterAccess::isSetUp()) {
      throw new AccessDeniedHttpException();
    }
    try {
      $group = $this->manager->getGroup((int) $group_id);
      $memberships = $this->manager->groupImportMemberships();
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return $form;
    }
    $form_state->set('group_id', (int) $group_id);
    $form['#title'] = $this->t('Import into @group', ['@group' => $group['name']]);
    $form['intro'] = [
      '#type' => 'html_tag',
      '#tag' => 'p',
      '#value' => $this->t('Everyone with a site account whose Planning Center membership is one of those chosen is added to the group. People already in it are skipped, and nobody is taken out. They get the group\'s messages the way they chose on My account, once their email address or phone is confirmed.'),
    ];
    if (!$memberships) {
      $form['none'] = [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $this->t('No site account has a Planning Center membership yet. Run Sync with Planning Center (Planning Center in the menu) first.'),
      ];
      $form['actions'] = ['#type' => 'actions'];
      $form['actions']['back'] = $this->backLink((int) $group_id);
      return $form;
    }
    $form['memberships'] = [
      '#type' => 'select',
      '#title' => $this->t('Membership'),
      '#description' => $this->t('Hold Ctrl (Cmd on a Mac) to choose more than one.'),
      '#options' => array_combine($memberships, $memberships),
      '#multiple' => TRUE,
      '#size' => min(10, max(4, count($memberships))),
      '#required' => TRUE,
    ];
    $form['actions'] = ['#type' => 'actions'];
    $form['actions']['submit'] = ['#type' => 'submit', '#value' => $this->t('Import'), '#button_type' => 'primary'];
    $form['actions']['back'] = $this->backLink((int) $group_id);
    return $form;
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    $groupId = (int) $form_state->get('group_id');
    $memberships = array_values(array_filter((array) $form_state->getValue('memberships'), 'strlen'));
    try {
      $result = $this->manager->importGroupMembers($groupId, $memberships);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      $form_state->setRebuild();
      return;
    }
    $added = count($result['added']);
    if ($result['matching'] === 0) {
      $this->messenger()->addWarning($this->t('No open site account has those memberships, so nobody was added.'));
    }
    else {
      $this->messenger()->addStatus($this->t('Added @added people to the group; @already were in it already and were skipped.', [
        '@added' => $added,
        '@already' => $result['already'],
      ]));
    }
    $form_state->setRedirect('bible_admin.group', ['group_id' => $groupId]);
  }

  private function backLink(int $groupId): array {
    return [
      '#type' => 'link',
      '#title' => $this->t('Cancel'),
      '#url' => Url::fromRoute('bible_admin.group', ['group_id' => $groupId]),
      '#attributes' => ['class' => ['button']],
    ];
  }

}
