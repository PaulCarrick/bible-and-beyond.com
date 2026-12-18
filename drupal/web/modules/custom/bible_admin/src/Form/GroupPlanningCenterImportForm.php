<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\Core\Form\ConfirmFormBase;
use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;

/**
 * The Groups page's "Import from Planning Center" (2026-12-18, the owner's request): imports the church's groups
 * from Planning Center Groups with their members who have site accounts connected to Planning Center
 * (planning_center_groups.py). Asks first, then shows what was done.
 */
class GroupPlanningCenterImportForm extends ConfirmFormBase {

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_group_planning_center_import';
  }

  public function buildForm(array $form, FormStateInterface $form_state): array {
    $form = parent::buildForm($form, $form_state);
    $form['#cache'] = ['max-age' => 0];
    $form['actions']['submit']['#attributes']['data-bible-admin-working'] = $this->t('Importing the groups… Keep this page open.');
    $form['#attached']['library'][] = 'bible_admin/working_spinner';
    return $form;
  }

  public function getQuestion() {
    return $this->t('Import the groups from Planning Center?');
  }

  public function getDescription() {
    return [
      '#theme' => 'item_list',
      '#items' => [
        $this->t('Each group in Planning Center Groups (not archived) becomes a group here. A group made from it before, or a group here with the same name, is used instead of making another; its name follows Planning Center.'),
        $this->t('Its members who have a site account connected to Planning Center are added. People without a connected account are left out: the Planning Center sync makes and connects their accounts, then imports the groups too.'),
        $this->t('Members the import added are taken off again when they leave the group in Planning Center. People added here by hand are never taken off, and no group is deleted.'),
        $this->t('Groups it makes are led by you; choose another leader with Change the group. Nothing is sent to anyone.'),
      ],
    ];
  }

  public function getConfirmText() {
    return $this->t('Import from Planning Center');
  }

  public function getCancelUrl(): Url {
    return Url::fromRoute('bible_admin.groups');
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    try {
      $result = $this->manager->importPlanningCenterGroups();
      $this->messenger()->addStatus((string) ($result['summary'] ?? $this->t('The groups were imported.')));
      foreach ($result['problems'] ?? [] as $problem) {
        $this->messenger()->addWarning($this->t('@group: @reason', ['@group' => $problem['group'] ?? '', '@reason' => $problem['reason'] ?? '']));
      }
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
    }
    $form_state->setRedirect('bible_admin.groups');
  }

}
