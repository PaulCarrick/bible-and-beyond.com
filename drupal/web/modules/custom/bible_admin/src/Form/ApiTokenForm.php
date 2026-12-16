<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\Component\Utility\Html;
use Drupal\Core\Form\FormBase;
use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\Render\Markup;
use Symfony\Component\DependencyInjection\ContainerInterface;

/**
 * Makes an API token for the current user, on the API tokens page. The token is shown once, in the message after
 * saving; only its hash is kept, so it cannot be shown again.
 */
class ApiTokenForm extends FormBase {

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_api_token';
  }

  public function buildForm(array $form, FormStateInterface $form_state): array {
    $form['#cache'] = ['max-age' => 0];
    $form['make'] = [
      '#type' => 'details',
      '#title' => $this->t('Make a token'),
      '#open' => TRUE,
    ];
    $form['make']['name'] = [
      '#type' => 'textfield',
      '#title' => $this->t('What it is for'),
      '#description' => $this->t('For example the name of the application that will use it.'),
      '#maxlength' => 100,
      '#required' => TRUE,
    ];
    $form['make']['expires_in_days'] = [
      '#type' => 'select',
      '#title' => $this->t('Stops working'),
      '#options' => [
        30 => $this->t('In 30 days'),
        90 => $this->t('In 90 days'),
        365 => $this->t('In a year'),
        0 => $this->t('Never (until revoked)'),
      ],
      '#default_value' => 365,
    ];
    $form['make']['submit'] = ['#type' => 'submit', '#value' => $this->t('Make the token')];
    return $form;
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    try {
      $token = $this->manager->createApiToken((string) $form_state->getValue('name'), (int) $form_state->getValue('expires_in_days'));
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return;
    }
    // Shown this once: only its hash is kept.
    $this->messenger()->addWarning(Markup::create(
      Html::escape((string) $this->t('Your new token “@name”. Copy it now: it will not be shown again.', ['@name' => $token['name']]))
      . '<br><code style="user-select: all; word-break: break-all;">' . Html::escape($token['token']) . '</code>'
    ));
  }

}
