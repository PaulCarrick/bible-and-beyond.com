<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\TwoStepLogin;
use Drupal\Core\Form\FormBase;
use Drupal\Core\Form\FormStateInterface;
use Symfony\Component\HttpFoundation\RedirectResponse;

/**
 * The page a two-step login link opens (TwoStepLogin). It confirms only when the button is pressed, so a mail
 * program that opens links to check them confirms nothing. Opened in the browser where the password was typed, it
 * logs that browser in and goes to the page asked for (the admin pages by default); on another device (a phone),
 * the waiting browser logs in by itself and this one goes to the home page.
 */
class TwoStepConfirmForm extends FormBase {

  public function getFormId(): string {
    return 'bible_admin_two_step_confirm';
  }

  public function buildForm(array $form, FormStateInterface $form_state, string $token = ''): array {
    $form['#cache']['max-age'] = 0;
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
    // Opened in the same browser where the password was typed (it holds the waiting login): log it in here and go
    // to the page asked for, the admin pages by default (the owner's request, 2026-12-01).
    $done = TwoStepLogin::complete($this->getRequest());
    if ($done !== NULL) {
      $form_state->setResponse(TwoStepLogin::withCookie(new RedirectResponse($done['redirect']), $done['cookie']));
      return;
    }
    if ($this->currentUser()->isAuthenticated()) {
      // Logged in already: the waiting page in another tab of this browser finished first.
      $form_state->setRedirectUrl(\Drupal\Core\Url::fromUserInput(TwoStepLogin::landingPage($this->currentUser())));
      return;
    }
    // Another device (a phone): the browser that is waiting logs in by itself; this one goes to the home page.
    $this->messenger()->addStatus($this->t('Done. You are logged in on the device where you typed your password.'));
    $form_state->setRedirect('<front>');
  }

}
