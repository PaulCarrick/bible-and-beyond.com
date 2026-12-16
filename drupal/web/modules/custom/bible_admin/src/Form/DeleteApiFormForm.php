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
 * Asks before deleting a form template of the external API, with every form sent in for it.
 */
class DeleteApiFormForm extends ConfirmFormBase {

  protected ?array $apiForm = NULL;

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_delete_api_form';
  }

  public function buildForm(array $form, FormStateInterface $form_state, ?string $api_form_id = NULL): array {
    try {
      $this->apiForm = $this->manager->getApiForm((string) $api_form_id);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return ['back' => ['#type' => 'link', '#title' => $this->t('Back to the API forms'), '#url' => $this->getCancelUrl()]];
    }
    $form_state->set('api_form_id', $this->apiForm['id']);
    $form = parent::buildForm($form, $form_state);
    $form['#cache'] = ['max-age' => 0];
    return $form;
  }

  public function getQuestion() {
    return $this->t('Delete the form “@title”?', ['@title' => $this->apiForm['title'] ?? '']);
  }

  public function getDescription() {
    $count = (int) ($this->apiForm['submission_count'] ?? 0);
    $what = $count
      ? $this->formatPlural($count, 'Its PDF and the 1 form sent in for it are deleted too. This cannot be undone.', 'Its PDF and the @count forms sent in for it are deleted too. This cannot be undone.')
      : $this->t('Its PDF is deleted. No forms have been sent in for it. Applications asking for it are told it is not found.');
    return $this->t('@what Copies people have already downloaded stop working: their Submit button is refused. To change the form, upload a new PDF on its Edit page instead, which keeps the copies already downloaded working.', ['@what' => $what]);
  }

  public function getConfirmText() {
    return $this->t('Delete');
  }

  public function getCancelUrl(): Url {
    return Url::fromRoute('bible_admin.api_forms');
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    try {
      $deleted = $this->manager->deleteApiForm((string) $form_state->get('api_form_id'));
      $this->messenger()->addStatus($this->t('Deleted the form “@title”.', ['@title' => $deleted['title']]));
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
    }
    $form_state->setRedirect('bible_admin.api_forms');
  }

}
