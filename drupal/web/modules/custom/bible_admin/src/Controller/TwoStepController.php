<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Controller;

use Drupal\bible_admin\TwoStepLogin;
use Drupal\Core\Controller\ControllerBase;
use Drupal\Core\Url;
use Symfony\Component\HttpFoundation\JsonResponse;
use Symfony\Component\HttpFoundation\RedirectResponse;
use Symfony\Component\HttpFoundation\Request;

/**
 * Two-step login (TwoStepLogin): the page that waits for the link, and what it asks every few seconds.
 */
class TwoStepController extends ControllerBase {

  /**
   * "We sent a link ...". Logs in by itself once the link is confirmed (js/two-step.js asks status()); without
   * JavaScript, "Continue" reloads this page, which finishes the login when it has been confirmed.
   */
  public function wait(Request $request) {
    $done = TwoStepLogin::complete($request);
    if ($done !== NULL) {
      return TwoStepLogin::withCookie(new RedirectResponse($done['redirect']), $done['cookie']);
    }
    $build = ['#cache' => ['max-age' => 0]];
    if (TwoStepLogin::current($request) === NULL) {
      $build['expired'] = [
        '#markup' => '<p>' . $this->t('This login has expired. Please <a href=":login">log in again</a>.', [
          ':login' => Url::fromRoute('user.login')->toString(),
        ]) . '</p>',
      ];
      return $build;
    }
    $sentTo = (string) ($request->getSession()->get(TwoStepLogin::SESSION_KEY . '_sent_to') ?? '');
    $build['sent'] = [
      '#markup' => '<p class="bible-admin-two-step-status" role="status">' . $this->t('We sent a link to <strong>@to</strong>. Open it on any device and press <strong>Yes, log me in</strong>. This page will carry on by itself.', ['@to' => $sentTo]) . '</p>'
      . '<p>' . $this->t('The link works for @minutes minutes.', ['@minutes' => TwoStepLogin::WAIT_MINUTES]) . '</p>',
    ];
    $build['actions'] = [
      '#type' => 'container',
      '#attributes' => ['class' => ['form-actions']],
      'continue' => [
        '#type' => 'link',
        '#title' => $this->t('Continue'),
        '#url' => Url::fromRoute('bible_admin.two_step_wait'),
        '#attributes' => ['class' => ['button', 'button--primary']],
      ],
      'again' => [
        '#type' => 'link',
        '#title' => $this->t('Send it again'),
        '#url' => Url::fromRoute('bible_admin.two_step_choose'),
        '#attributes' => ['class' => ['button']],
      ],
      'cancel' => [
        '#type' => 'link',
        '#title' => $this->t('Cancel'),
        '#url' => Url::fromRoute('user.login'),
        '#attributes' => ['class' => ['button']],
      ],
    ];
    $build['#attached']['library'][] = 'bible_admin/two_step';
    $build['#attached']['drupalSettings']['bibleAdminTwoStep'] = [
      'statusUrl' => Url::fromRoute('bible_admin.two_step_status')->toString(),
    ];
    return $build;
  }

  /**
   * {"state": "waiting"}, {"state": "done", "redirect": ...} (this browser is now logged in), or
   * {"state": "expired", "message": ...}.
   */
  public function status(Request $request): JsonResponse {
    $done = TwoStepLogin::complete($request);
    if ($done !== NULL) {
      $response = new JsonResponse(['state' => 'done', 'redirect' => $done['redirect']]);
      TwoStepLogin::withCookie($response, $done['cookie']);
    }
    elseif (TwoStepLogin::current($request) === NULL) {
      $response = new JsonResponse(['state' => 'expired', 'message' => (string) $this->t('This login has expired. Please log in again.')]);
    }
    else {
      $response = new JsonResponse(['state' => 'waiting']);
    }
    $response->headers->set('Cache-Control', 'no-store');
    return $response;
  }

}
