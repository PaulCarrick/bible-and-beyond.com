<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\TwoStepLogin;
use Drupal\Core\Form\FormBase;
use Drupal\Core\Form\FormStateInterface;

/**
 * The page a two-step login link opens (TwoStepLogin). It confirms only when the button is pressed, so a mail
 * program that opens links to check them confirms nothing; and it logs in the browser where the password was
 * typed, not this one, so the link can be opened on a phone.
 */
class TwoStepConfirmForm extends FormBase {

  public function getFormId(): string {
    return 'bible_admin_two_step_confirm';
  }

  public function buildForm(array $form, FormStateInterface $form_state, string $token = ''): array {
    $form['#cache']['max-age'] = 0;
    if ($form_state->get('done')) {
      $form['done'] = [
        '#markup' => '<p>' . $this->t('Done. You are logged in on the device where you typed your password; go back to it. You can close this page.') . '</p>',
      ];
      return $form;
    }
    $form_state->set('token', $token);
    $form['intro'] = [
      '#markup' => '<p>' . $this->t('Did you just type your password to log in to the admin site? If so, press the button and you will be logged in there.') . '</p>'
      . '<p>' . $this->t('If it was not you, do not press it: someone may know your password, so please change it.') . '</p>',
    ];
    $form['actions'] = ['#type' => 'actions'];
    $form['actions']['submit'] = [
      '#type' => 'submit',
      '#value' => $this->t('Yes, log me in'),
      '#button_type' => 'primary',
    ];
    return $form;
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    if (!TwoStepLogin::confirm((string) $form_state->get('token'))) {
      $this->messenger()->addError($this->t('This link has expired or has already been used. Please log in again.'));
      return;
    }
    $form_state->set('done', TRUE);
    $form_state->setRebuild();
  }

}
