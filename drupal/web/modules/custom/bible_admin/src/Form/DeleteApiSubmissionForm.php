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
 * Asks before deleting one form sent in through the external API.
 */
class DeleteApiSubmissionForm extends ConfirmFormBase {

  protected ?array $submission = NULL;

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_delete_api_submission';
  }

  public function buildForm(array $form, FormStateInterface $form_state, ?string $submission_id = NULL): array {
    try {
      $this->submission = $this->manager->getApiSubmission((int) $submission_id);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return ['back' => ['#type' => 'link', '#title' => $this->t('Back to the forms sent in'), '#url' => $this->getCancelUrl()]];
    }
    $form_state->set('submission_id', (int) $this->submission['id']);
    $form_state->set('api_form_id', $this->submission['form_id']);
    $form = parent::buildForm($form, $form_state);
    $form['#cache'] = ['max-age' => 0];
    return $form;
  }

  public function getQuestion() {
    return $this->t('Delete form number @id (“@title”)?', ['@id' => $this->submission['id'] ?? '', '@title' => $this->submission['form_title'] ?? '']);
  }

  public function getDescription() {
    return $this->t('Its data is deleted, and the application that sent it can no longer fetch it. This cannot be undone.');
  }

  public function getConfirmText() {
    return $this->t('Delete');
  }

  public function getCancelUrl(): Url {
    return Url::fromRoute('bible_admin.api_submissions');
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    try {
      $this->manager->deleteApiSubmission((int) $form_state->get('submission_id'));
      $this->messenger()->addStatus($this->t('Deleted form number @id.', ['@id' => $form_state->get('submission_id')]));
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
    }
    $form_state->setRedirect('bible_admin.api_submissions', [], ['query' => ['form' => $form_state->get('api_form_id')]]);
  }

}
