<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Controller;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\Core\Controller\ControllerBase;
use Symfony\Component\DependencyInjection\ContainerInterface;
use Symfony\Component\HttpFoundation\JsonResponse;
use Symfony\Component\HttpFoundation\Request;

/**
 * The login for a live call from the browser (Talk now in the Call box, js/live-call.js; added 2026-12-02 at the
 * owner's request). POST with the CSRF header, for "place voice calls". Answers {token, caller_number}: a
 * short-lived Telnyx token for the site's telephony credential (voice.webrtc_token), never the connection's user
 * name or password; or {error} with status 400.
 */
class CallController extends ControllerBase {

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function token(Request $request): JsonResponse {
    $values = json_decode((string) $request->getContent(), TRUE) ?: [];
    // Who the call is to, as the Call box describes them ("site account 48", "member 3 of group 2"), for the log.
    $who = mb_substr(preg_replace('/[^\w .()-]/u', '', (string) ($values['who'] ?? '')), 0, 100);
    try {
      // An admin page listening for calls (Answer calls) asks with "listen": not logged, as every page asks.
      $answer = $this->manager->liveCallToken($who, empty($values['listen']));
      $response = new JsonResponse(['token' => $answer['token'], 'caller_number' => $answer['caller_number']]);
    }
    catch (BibleManagerException $exception) {
      $response = new JsonResponse(['error' => $exception->getMessage()], 400);
    }
    $response->headers->set('Cache-Control', 'no-store');
    return $response;
  }


  /**
   * POST {number, answered}: the name on the site account with that phone, for an incoming call ringing in an admin
   * page (js/incoming-calls.js); with answered, the answer is logged.
   */
  public function incoming(Request $request): JsonResponse {
    $values = json_decode((string) $request->getContent(), TRUE) ?: [];
    $number = preg_replace('/[^0-9+]/', '', (string) ($values['number'] ?? ''));
    try {
      $response = new JsonResponse(['name' => $this->manager->incomingCaller($number, !empty($values['answered']))]);
    }
    catch (BibleManagerException $exception) {
      $response = new JsonResponse(['name' => '']);
    }
    $response->headers->set('Cache-Control', 'no-store');
    return $response;
  }

}
