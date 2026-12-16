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
 * Asks before revoking an API token: the user's own, or anyone's for those with "administer api tokens".
 */
class RevokeApiTokenForm extends ConfirmFormBase {

  protected ?array $token = NULL;

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_revoke_api_token';
  }

  public function buildForm(array $form, FormStateInterface $form_state, ?string $token_id = NULL): array {
    try {
      $this->token = $this->manager->getApiToken((int) $token_id);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return ['back' => ['#type' => 'link', '#title' => $this->t('Back to the API tokens'), '#url' => $this->getCancelUrl()]];
    }
    $form_state->set('token_id', (int) $this->token['id']);
    $form = parent::buildForm($form, $form_state);
    $form['#cache'] = ['max-age' => 0];
    return $form;
  }

  public function getQuestion() {
    return $this->t('Revoke the token “@name” of @owner?', ['@name' => $this->token['name'] ?? '', '@owner' => $this->token['drupal_name'] ?? '']);
  }

  public function getDescription() {
    return $this->t('Any application using it is refused from now on. This cannot be undone: make a new token if it is needed again.');
  }

  public function getConfirmText() {
    return $this->t('Revoke');
  }

  public function getCancelUrl(): Url {
    return Url::fromRoute('bible_admin.api_tokens');
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    try {
      $token = $this->manager->revokeApiToken((int) $form_state->get('token_id'));
      $this->messenger()->addStatus($this->t('Revoked the token “@name”.', ['@name' => $token['name']]));
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
    }
    $form_state->setRedirect('bible_admin.api_tokens');
  }

}
