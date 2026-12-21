<?php

declare(strict_types=1);

namespace Drupal\bible_admin;

use Drupal\Component\Utility\Crypt;
use Drupal\Component\Utility\UrlHelper;
use Drupal\Core\Site\Settings;
use Drupal\Core\Url;
use Drupal\user\Entity\User;
use Drupal\user\UserInterface;
use Symfony\Component\HttpFoundation\Cookie;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;

/**
 * Two-step login for the admin site (added 2026-12-01 at the owner's request; required for every Drupal user).
 *
 * It works as on the public site (ml-service/two_step.py): after a right password the user is not logged in.
 * They choose email or text (their Drupal address, or the cell number on their account page, kept in user.data),
 * and may have the browser remembered for a year. A link is sent (Drupal runs
 * ml-service/scripts/send_admin_login_link.py, since it cannot send email or texts itself). Opening it on any
 * device and pressing "Yes, log me in" logs in the browser that is waiting (it asks every few seconds).
 *
 * What is kept, in Drupal's expirable key-value store: each waiting login (under a random key held in the
 * waiting browser's session) and the hash of its link; each remembered browser under the hash of a token in a
 * year-long cookie, with a fingerprint of the password hash, so changing the password forgets it.
 *
 * Turned off for a whole site with $settings['bible_admin_two_step_off'] = TRUE (the containers set it when
 * OUTGOING_EMAIL or ADMIN_TWO_STEP is "off"). A locked-out administrator can always get in with
 * "drush user:login" on the server: one-time login links are not asked for a second step.
 */
final class TwoStepLogin {

  public const WAIT_MINUTES = 15;
  public const REMEMBER_DAYS = 365;
  private const RESEND_SECONDS = 30;
  private const MOST_SENDS = 5;
  public const SESSION_KEY = 'bible_admin_two_step';
  private const DEVICE_COOKIE = 'bible_admin_device';

  /**
   * Whether two-step login is turned off for this site (a test copy that cannot send email).
   */
  public static function isOff(): bool {
    return (bool) Settings::get('bible_admin_two_step_off', FALSE);
  }

  private static function waiting() {
    return \Drupal::keyValueExpirable('bible_admin_two_step');
  }

  private static function devices() {
    return \Drupal::keyValueExpirable('bible_admin_two_step_devices');
  }

  private static function hash(string $token): string {
    return hash('sha256', $token);
  }

  private static function passwordFingerprint(UserInterface $account): string {
    return self::hash((string) $account->getPassword());
  }

  /**
   * The cell number the user gave for login texts (+15551234567), or ''.
   */
  public static function phone(int $uid): string {
    return (string) (\Drupal::service('user.data')->get('bible_admin', $uid, 'login_phone') ?? '');
  }

  public static function setPhone(int $uid, string $phone): void {
    if ($phone === '') {
      \Drupal::service('user.data')->delete('bible_admin', $uid, 'login_phone');
    }
    else {
      \Drupal::service('user.data')->set('bible_admin', $uid, 'login_phone', $phone);
    }
  }

  /**
   * A US or Canadian number as +15551234567, or NULL when it is not one.
   */
  public static function normalizePhone(string $typed): ?string {
    $digits = preg_replace('/\D+/', '', $typed);
    if (strlen($digits) === 11 && $digits[0] === '1') {
      $digits = substr($digits, 1);
    }
    // NANP: the area code and the exchange do not start with 0 or 1.
    if (!preg_match('/^[2-9]\d{2}[2-9]\d{6}$/', $digits)) {
      return NULL;
    }
    return '+1' . $digits;
  }

  /**
   * The ways a link can reach the user: way => [address or number, how it is shown].
   */
  public static function ways(UserInterface $account): array {
    $ways = [];
    $email = (string) $account->getEmail();
    if ($email !== '') {
      [$name, $domain] = array_pad(explode('@', $email, 2), 2, '');
      $ways['email'] = [$email, mb_substr($name, 0, 1) . '•••@' . $domain];
    }
    $phone = self::phone((int) $account->id());
    if ($phone !== '') {
      $ways['sms'] = [$phone, '(•••) •••-' . substr($phone, -4)];
    }
    return $ways;
  }

  /**
   * Whether this browser was remembered for this user (and the password has not changed since).
   */
  public static function isTrusted(UserInterface $account, Request $request): bool {
    $token = (string) $request->cookies->get(self::DEVICE_COOKIE, '');
    if ($token === '') {
      return FALSE;
    }
    $device = self::devices()->get(self::hash($token));
    return is_array($device)
      && (int) $device['uid'] === (int) $account->id()
      && hash_equals($device['password'], self::passwordFingerprint($account));
  }

  /**
   * A login waiting for its link; the key goes in the waiting browser's session.
   */
  public static function start(UserInterface $account, Request $request, string $destination): void {
    $key = Crypt::randomBytesBase64(32);
    self::waiting()->setWithExpire($key, [
      'uid' => (int) $account->id(),
      'destination' => $destination,
      'way' => NULL,
      'remember' => FALSE,
      'sends' => 0,
      'sent_at' => 0,
      'confirmed' => FALSE,
      'expires' => time() + self::WAIT_MINUTES * 60,
    ], self::WAIT_MINUTES * 60);
    $request->getSession()->set(self::SESSION_KEY, $key);
  }

  /**
   * The waiting login of this browser: [key, record, account], or NULL when there is none (or it expired).
   */
  public static function current(Request $request): ?array {
    $key = (string) ($request->getSession()->get(self::SESSION_KEY) ?? '');
    if ($key === '') {
      return NULL;
    }
    $record = self::waiting()->get($key);
    if (!is_array($record) || $record['expires'] < time()) {
      return NULL;
    }
    $account = User::load($record['uid']);
    if (!$account || $account->isBlocked()) {
      return NULL;
    }
    return [$key, $record, $account];
  }

  /**
   * Makes a link for the waiting login and sends it. Returns how the destination is shown; throws
   * BibleManagerException with a message for the user when it cannot.
   */
  public static function send(Request $request, string $way, bool $remember): string {
    $current = self::current($request);
    if ($current === NULL) {
      throw new BibleManagerException('This login has expired. Please log in again.');
    }
    [$key, $record, $account] = $current;
    $ways = self::ways($account);
    if (!isset($ways[$way])) {
      throw new BibleManagerException('Please choose one of the ways shown.');
    }
    // The wait is only for asking again the same way: switching to the other way sends at once.
    if (($record['way'] ?? NULL) === $way && $record['sent_at'] > time() - self::RESEND_SECONDS) {
      throw new BibleManagerException('A link was just sent. Please wait a moment before asking for another.');
    }
    if ($record['sends'] >= self::MOST_SENDS) {
      throw new BibleManagerException('That is as many links as we can send for one login. Please log in again later.');
    }
    $token = Crypt::randomBytesBase64(32);
    $link = Url::fromRoute('bible_admin.two_step_confirm', ['token' => $token], ['absolute' => TRUE])->toString();
    \Drupal::service('bible_admin.manager')->sendLoginLink($way, $ways[$way][0], $link, self::WAIT_MINUTES);

    // The previous link no longer works.
    if (!empty($record['link'])) {
      self::waiting()->delete('link:' . $record['link']);
    }
    $left = max(60, $record['expires'] - time());
    $record = ['way' => $way, 'remember' => $remember, 'sends' => $record['sends'] + 1, 'sent_at' => time(), 'link' => self::hash($token)] + $record;
    self::waiting()->setWithExpire($key, $record, $left);
    self::waiting()->setWithExpire('link:' . self::hash($token), $key, $left);
    \Drupal::logger('bible_admin')->notice('Two-step login: a link was sent to @name by @way.', [
      '@name' => $account->getAccountName(),
      '@way' => $way === 'email' ? 'email' : 'text',
    ]);
    return $ways[$way][1];
  }

  /**
   * "Yes, log me in" on the link's page. Returns FALSE when the link is not good (used, expired, made up).
   */
  public static function confirm(string $token): bool {
    $key = self::waiting()->get('link:' . self::hash($token));
    $record = is_string($key) ? self::waiting()->get($key) : NULL;
    if (!is_array($record) || $record['confirmed'] || $record['expires'] < time()) {
      return FALSE;
    }
    self::waiting()->delete('link:' . self::hash($token));
    $record['confirmed'] = TRUE;
    $record['link'] = NULL;
    self::waiting()->setWithExpire($key, $record, max(60, $record['expires'] - time()));
    return TRUE;
  }

  /**
   * Finishes the waiting login once its link was confirmed: logs this browser in and returns where to go
   * (with the remembered-browser cookie to set, when asked for). NULL while it is still waiting.
   */
  public static function complete(Request $request): ?array {
    $current = self::current($request);
    if ($current === NULL || !$current[1]['confirmed']) {
      return NULL;
    }
    [$key, $record, $account] = $current;
    self::waiting()->delete($key);
    $request->getSession()->remove(self::SESSION_KEY);
    user_login_finalize($account);
    \Drupal::logger('bible_admin')->notice('Two-step login: @name logged in.', ['@name' => $account->getAccountName()]);

    $cookie = NULL;
    if ($record['remember']) {
      $token = Crypt::randomBytesBase64(32);
      self::devices()->setWithExpire(self::hash($token), [
        'uid' => (int) $account->id(),
        'password' => self::passwordFingerprint($account),
      ], self::REMEMBER_DAYS * 86400);
      $cookie = Cookie::create(self::DEVICE_COOKIE, $token, time() + self::REMEMBER_DAYS * 86400, '/', NULL, $request->isSecure(), TRUE, FALSE, Cookie::SAMESITE_LAX);
    }
    return ['redirect' => self::destination($record['destination'], $account), 'cookie' => $cookie];
  }

  /**
   * Where to go once logged in: the page asked for when it is on this site, else the landing page.
   */
  private static function destination(string $destination, UserInterface $account): string {
    if ($destination !== '' && !UrlHelper::isExternal($destination) && str_starts_with($destination, '/') && !str_starts_with($destination, '//')) {
      return $destination;
    }
    return self::landingPage($account);
  }

  /**
   * The page an admin opens on after logging in (the owner's request, 2026-12-21, for everyone): Tasks for
   * whoever may see it, else the admin pages.
   */
  public static function landingPage(\Drupal\Core\Session\AccountInterface $account): string {
    $tasks = Url::fromRoute('bible_admin.tasks');
    return $tasks->access($account) ? $tasks->toString() : Url::fromRoute('system.admin')->toString();
  }

  /**
   * Adds the remembered-browser cookie to a response, when there is one.
   */
  public static function withCookie(Response $response, ?Cookie $cookie): Response {
    if ($cookie !== NULL) {
      $response->headers->setCookie($cookie);
    }
    return $response;
  }

}
