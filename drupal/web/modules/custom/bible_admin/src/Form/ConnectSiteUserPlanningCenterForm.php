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
 * Connect from Find in Planning Center (2026-12-05, the owner's request): asks before connecting an existing site
 * account to a person in Planning Center People. The tool reads the person again and connects only the account
 * that has their email address or phone, so the account can import its Planning Center schedule on My schedule.
 * Untick Connected to Planning Center on the account's Edit to undo it.
 */
class ConnectSiteUserPlanningCenterForm extends ConfirmFormBase {

  private ?array $user = NULL;

  private string $personId = '';

  public function __construct(private readonly BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_connect_site_user_planning_center';
  }

  public function buildForm(array $form, FormStateInterface $form_state, ?int $user_id = NULL, ?string $person_id = NULL): array {
    try {
      $this->user = $this->manager->getSiteUser((int) $user_id);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return ['back' => ['#type' => 'link', '#title' => $this->t('Back to Find in Planning Center'), '#url' => $this->getCancelUrl()]];
    }
    $this->personId = (string) $person_id;
    $form_state->set('user_id', (int) $this->user['id']);
    $form_state->set('person_id', $this->personId);
    $form = parent::buildForm($form, $form_state);
    $form['#cache'] = ['max-age' => 0];
    return $form;
  }

  public function getQuestion() {
    return $this->t('Connect the account @account to Planning Center person @person?', [
      '@account' => ($this->user['email'] ?? '') ?: ($this->user['phone'] ?? ''),
      '@person' => $this->personId,
    ]);
  }

  public function getDescription() {
    return $this->t('The person is read from Planning Center again, and the account is connected only if it has their email address or phone. The account can then use Import from Planning Center on My schedule. To undo it, untick Connected to Planning Center on the account\'s Edit page.');
  }

  public function getConfirmText() {
    return $this->t('Connect');
  }

  public function getCancelUrl(): Url {
    return Url::fromRoute('bible_admin.site_user_find');
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    $userId = (int) $form_state->get('user_id');
    try {
      $this->manager->connectSiteUserToPlanningCenter($userId, (string) $form_state->get('person_id'));
      $this->messenger()->addStatus($this->t('The account is now connected to Planning Center.'));
      $form_state->setRedirect('bible_admin.site_user_edit', ['user_id' => $userId]);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      $form_state->setRedirect('bible_admin.site_user_find');
    }
  }

}
