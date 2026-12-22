<?php

declare(strict_types=1);

namespace Drupal\bible_admin;

use Drupal\Core\StringTranslation\TranslatableMarkup;

/**
 * "Send me a copy" (2026-12-22, the owner's request), on every form that sends or schedules an email: unticked to
 * start, and left out when the user leads the group or team the email goes to, as the leader gets a copy already
 * (email_copies.py in the ML service).
 */
final class SendMeACopy {

  /**
   * The checkbox.
   *
   * @param bool $isTicked
   *   The choice saved before, for something kept to be sent later.
   * @param \Drupal\Core\StringTranslation\TranslatableMarkup|null $when
   *   A sentence on when the copy goes, for something sent later or more than once.
   */
  public static function element(bool $isTicked = FALSE, ?TranslatableMarkup $when = NULL): array {
    $address = (string) \Drupal::currentUser()->getEmail();
    $goesTo = $address !== ''
      ? t('To your own address, @address.', ['@address' => $address])
      : t('Your Drupal account has no email address, so no copy can be sent.');
    return [
      '#type' => 'checkbox',
      '#title' => t('Send me a copy'),
      '#default_value' => $isTicked && $address !== '',
      '#disabled' => $address === '',
      '#description' => $when === NULL ? $goesTo : t('@address @when', ['@address' => $goesTo, '@when' => $when]),
    ];
  }

  /**
   * Whether the current user is the group's leader on the site, the one every group email is copied to.
   */
  public static function isLeader(array $group): bool {
    return (int) $group['owner_uid'] === (int) \Drupal::currentUser()->id();
  }

  /**
   * Whether the current user ticked the box on something kept (its copy_uids).
   */
  public static function isTicked(?array $kept): bool {
    return in_array((int) \Drupal::currentUser()->id(), array_map('intval', $kept['copy_uids'] ?? []), TRUE);
  }

  /**
   * Says whether the copy went, after a send (nothing when none was asked for).
   */
  public static function report(array $result): void {
    if (!isset($result['copied'])) {
      return;
    }
    if ($result['copied']) {
      \Drupal::messenger()->addStatus(t('A copy was sent to you.'));
    }
    else {
      \Drupal::messenger()->addWarning(t('No copy was sent to you.'));
    }
  }

}
