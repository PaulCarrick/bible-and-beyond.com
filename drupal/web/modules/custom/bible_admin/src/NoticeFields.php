<?php

declare(strict_types=1);

namespace Drupal\bible_admin;

use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\StringTranslation\TranslatableMarkup;

/**
 * The fields shared by the boxes that leave a message in the Welcome page's banner (Message user, Send a notice to a
 * group and to all users): the level, and the two days it shows between (2026-12-21, the owner's request). Effective on
 * starts as today and Expires on empty; either may be left empty (now, and never). The days are in the site's time zone.
 * NoticeForm uses them too, starting from the notice being changed (2026-12-22).
 */
class NoticeFields {

  /**
   * The form elements: level, effective_on, expires_on, starting from $notice (BibleManager::getNotice()) when one is
   * being changed.
   */
  public static function fields(?array $notice = NULL): array {
    return [
      'level' => [
        '#type' => 'radios',
        '#title' => new TranslatableMarkup('Level'),
        '#options' => [
          'notification' => new TranslatableMarkup('Notification (green)'),
          'warning' => new TranslatableMarkup('Warning (yellow)'),
          'important' => new TranslatableMarkup('Important (red)'),
        ],
        '#default_value' => $notice['level'] ?? 'notification',
        '#required' => TRUE,
      ],
      'effective_on' => [
        '#type' => 'date',
        '#title' => new TranslatableMarkup('Effective on'),
        '#default_value' => $notice['effective_on'] ?? self::today(),
        '#description' => new TranslatableMarkup('It is not shown before this day. Today or empty: it shows at once.'),
      ],
      'expires_on' => [
        '#type' => 'date',
        '#title' => new TranslatableMarkup('Expires on'),
        '#default_value' => $notice['expires_on'] ?? '',
        '#description' => new TranslatableMarkup('The last day it is shown, even to someone who has not seen it yet. Empty: it never expires.'),
      ],
    ];
  }

  /**
   * Refuses an Expires on before Effective on, or already passed (member_messages.py checks again). An expired $notice
   * being changed may keep the day it had.
   */
  public static function validate(FormStateInterface $formState, ?array $notice = NULL): void {
    $effectiveOn = (string) $formState->getValue('effective_on');
    $expiresOn = (string) $formState->getValue('expires_on');
    if ($expiresOn === '') {
      return;
    }
    if ($effectiveOn !== '' && $expiresOn < $effectiveOn) {
      $formState->setErrorByName('expires_on', new TranslatableMarkup('Expires on cannot be before Effective on.'));
    }
    elseif ($expiresOn < self::today() && $expiresOn !== ($notice['expires_on'] ?? '')) {
      $formState->setErrorByName('expires_on', new TranslatableMarkup('Expires on has already passed.'));
    }
  }

  /**
   * The dates for the Python tools: effective_on, expires_on (YYYY-MM-DD or '') and the site's timezone.
   */
  public static function dates(FormStateInterface $formState): array {
    return [
      'effective_on' => (string) $formState->getValue('effective_on'),
      'expires_on' => (string) $formState->getValue('expires_on'),
      'timezone' => self::timezone(),
    ];
  }

  /**
   * The dates in words for the "Saved" message: ", from January 2, 2027 through January 9, 2027", or ''.
   */
  public static function describe(FormStateInterface $formState): string {
    $dates = self::dates($formState);
    $inWords = fn (string $day) => (new \DateTimeImmutable($day))->format('F j, Y');
    $words = '';
    if ($dates['effective_on'] > self::today()) {
      $words .= ' ' . new TranslatableMarkup('from @day', ['@day' => $inWords($dates['effective_on'])]);
    }
    if ($dates['expires_on'] !== '') {
      $words .= ' ' . new TranslatableMarkup('through @day', ['@day' => $inWords($dates['expires_on'])]);
    }
    return $words === '' ? '' : ',' . $words;
  }

  private static function today(): string {
    return (new \DateTimeImmutable('now', new \DateTimeZone(self::timezone())))->format('Y-m-d');
  }

  /**
   * The site's time zone, which the days are in.
   */
  public static function timezone(): string {
    return (string) (\Drupal::config('system.date')->get('timezone.default') ?: 'UTC');
  }

}
