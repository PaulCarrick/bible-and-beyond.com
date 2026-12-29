<?php

declare(strict_types=1);

namespace Drupal\bible_admin;

use Drupal\Core\StringTranslation\TranslatableMarkup;

/**
 * "Send it to" (2026-12-29, the owner's request), on every form that emails a whole group or team: a multi-select of
 * the members who can get its messages, everyone selected to start. The group itself is never changed.
 */
final class SendItTo {

  /**
   * The members who can get the group's messages (not stopped, and their address or phone confirmed), by id.
   */
  public static function recipients(array $group): array {
    $recipients = [];
    foreach ($group['members'] as $member) {
      if (!$member['stopped'] && $member['confirmed']) {
        $address = $member['email'] ?: $member['phone'];
        $recipients[(int) $member['id']] = $member['name'] ? $member['name'] . ($address ? " ($address)" : '') : $address;
      }
    }
    return $recipients;
  }

  /**
   * The list.
   *
   * @param array $group
   *   The group, with its members.
   * @param \Drupal\Core\StringTranslation\TranslatableMarkup $note
   *   A sentence on what the choice is for.
   * @param int[] $leftOut
   *   The members left out before, for something kept to be sent later.
   */
  public static function element(array $group, TranslatableMarkup $note, array $leftOut = []): array {
    $recipients = self::recipients($group);
    if (!$recipients) {
      return [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => t('Nobody in the group can get its messages now: they stopped them or have not confirmed their address, or the group has no members yet.'),
      ];
    }
    $unreachable = count($group['members']) - count($recipients);
    return [
      '#type' => 'select',
      '#title' => t('Send it to'),
      '#multiple' => TRUE,
      '#size' => min(8, max(2, count($recipients))),
      '#options' => $recipients,
      '#default_value' => array_values(array_diff(array_keys($recipients), $leftOut)),
      '#required' => TRUE,
      '#required_error' => t('Choose at least one person to send it to.'),
      '#description' => t('To leave someone out, hold Ctrl (Command on a Mac) and click their name; a click without it selects only that name. @note', ['@note' => $note])
        . ($unreachable ? ' ' . \Drupal::translation()->formatPlural($unreachable, 'One member is not listed: they stopped the group’s messages or have not confirmed their address.', '@count members are not listed: they stopped the group’s messages or have not confirmed their address.') : ''),
    ];
  }

}
