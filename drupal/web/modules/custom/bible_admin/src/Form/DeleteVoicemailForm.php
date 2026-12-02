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
 * Deletes one voicemail and its recording (voicemail.py), after asking.
 */
class DeleteVoicemailForm extends ConfirmFormBase {

  protected int $voicemailId = 0;

  protected string $caller = '';

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_delete_voicemail';
  }

  public function buildForm(array $form, FormStateInterface $form_state, string $voicemail_id = ''): array {
    $this->voicemailId = (int) $voicemail_id;
    try {
      $message = $this->manager->getVoicemail($this->voicemailId);
      $this->caller = $message['name'] !== '' ? $message['name'] . ' (' . $message['number'] . ')' : $message['number'];
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return ['back' => ['#type' => 'link', '#title' => $this->t('Back to Voicemail'), '#url' => $this->getCancelUrl()]];
    }
    return parent::buildForm($form, $form_state);
  }

  public function getQuestion() {
    return $this->t('Delete the message from @caller?', ['@caller' => $this->caller]);
  }

  public function getDescription() {
    return $this->t('The recording is deleted from the server and cannot be brought back.');
  }

  public function getConfirmText() {
    return $this->t('Delete it');
  }

  public function getCancelUrl(): Url {
    return Url::fromRoute('bible_admin.voicemail');
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    try {
      $this->manager->deleteVoicemail($this->voicemailId);
      $this->messenger()->addStatus($this->t('The message was deleted.'));
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
    }
    $form_state->setRedirectUrl($this->getCancelUrl());
  }

}
