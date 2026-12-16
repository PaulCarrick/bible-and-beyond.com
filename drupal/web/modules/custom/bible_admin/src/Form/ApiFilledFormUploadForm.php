<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\Core\Form\FormBase;
use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;
use Symfony\Component\HttpFoundation\File\UploadedFile;

/**
 * Uploads a filled-in PDF of an API form as a form sent in, for a person who filled it in and saved it but could not
 * send it. An administrator is doing it, so none of the checks a copy from the public meets apply
 * (public_forms.admin_upload): only that it is a PDF holding the form's fields.
 */
class ApiFilledFormUploadForm extends FormBase {

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_api_filled_form_upload';
  }

  public function buildForm(array $form, FormStateInterface $form_state, ?string $api_form_id = NULL): array {
    $form['#cache'] = ['max-age' => 0];
    try {
      $apiForm = $this->manager->getApiForm((string) $api_form_id);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return ['back' => ['#type' => 'link', '#title' => $this->t('Back to the API forms'), '#url' => Url::fromRoute('bible_admin.api_forms')]];
    }
    $form_state->set('api_form_id', $apiForm['id']);
    $form_state->set('api_form_title', $apiForm['title']);
    $form['about'] = [
      '#markup' => '<p>' . $this->t('Upload a filled-in copy of “@title” that someone saved but could not send. It is kept with the forms sent in, as uploaded by you, without the checks a copy sent from its Submit button meets (where it was downloaded, when, whether the form is taking submissions). If it was downloaded by a logged-in member, it shows on their My forms and they are told it came in.', ['@title' => $apiForm['title']]) . '</p>',
    ];
    $form['upload_file'] = [
      '#type' => 'file',
      '#title' => $this->t('The filled-in PDF'),
      '#description' => $this->t('A PDF of up to @size MB.', ['@size' => BibleManager::MAX_API_FORM_BYTES / 1048576]),
      '#attributes' => ['accept' => '.pdf,application/pdf'],
    ];
    $form['actions'] = ['#type' => 'actions'];
    $form['actions']['submit'] = ['#type' => 'submit', '#value' => $this->t('Upload it')];
    $form['actions']['cancel'] = ['#type' => 'link', '#title' => $this->t('Cancel'), '#url' => Url::fromRoute('bible_admin.api_forms'), '#attributes' => ['class' => ['button']]];
    return $form;
  }

  public function validateForm(array &$form, FormStateInterface $form_state): void {
    $file = $this->uploadedFile();
    if ($file === NULL) {
      $form_state->setErrorByName('upload_file', $this->t('Choose the filled-in PDF.'));
    }
    elseif (!$file->isValid()) {
      $form_state->setErrorByName('upload_file', $this->t('The file could not be uploaded: @reason', ['@reason' => $file->getErrorMessage()]));
    }
    elseif ($file->getSize() > BibleManager::MAX_API_FORM_BYTES) {
      $form_state->setErrorByName('upload_file', $this->t('The PDF is larger than @size MB.', ['@size' => BibleManager::MAX_API_FORM_BYTES / 1048576]));
    }
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    try {
      $submission = $this->manager->uploadFilledApiForm((string) $form_state->get('api_form_id'), $this->uploadedFile());
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      $form_state->setRebuild();
      return;
    }
    $this->messenger()->addStatus($this->t('The filled-in “@title” was kept with the forms sent in.', ['@title' => $form_state->get('api_form_title')]));
    $form_state->setRedirect('bible_admin.api_submission', ['submission_id' => $submission['id']]);
  }

  private function uploadedFile(): ?UploadedFile {
    $files = $this->getRequest()->files->get('files');
    $file = is_array($files) ? ($files['upload_file'] ?? NULL) : NULL;
    return $file instanceof UploadedFile ? $file : NULL;
  }

}
