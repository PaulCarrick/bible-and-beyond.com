<?php

declare(strict_types=1);

namespace Drupal\bible_admin;

use Drupal\Core\StringTranslation\TranslatableMarkup;
use Drupal\Core\Url;

/**
 * The table of the notices sent to all users, a group or one account (2026-12-22, the owner's request: "a way to edit
 * all fields in a notice including the dates"): on a group's page and on NoticeController's pages, each with Edit
 * (NoticeForm) and Delete (DeleteNoticeForm).
 */
final class NoticeList {

  /**
   * The start of the names of the routes of each audience.
   */
  private const ROUTES = ['all' => 'bible_admin.all_users', 'group' => 'bible_admin.group', 'user' => 'bible_admin.site_user'];

  /**
   * The table, with a line under it about the notices it leaves out. $notices is BibleManager::listNotices().
   */
  public static function build(array $notices, string $audience, ?int $targetId = NULL): array {
    $rows = [];
    foreach ($notices as $notice) {
      $editUrl = self::url('edit', $audience, $targetId, (int) $notice['id']);
      $rows[] = [
        ['data' => EditLink::title($notice['subject'], $editUrl)],
        (string) match ($notice['level']) {
          'important' => new TranslatableMarkup('Important'),
          'warning' => new TranslatableMarkup('Warning'),
          default => new TranslatableMarkup('Notification'),
        },
        (string) match ($notice['state']) {
          'waiting' => new TranslatableMarkup('Waiting'),
          'expired' => new TranslatableMarkup('Expired'),
          default => new TranslatableMarkup('Showing now'),
        },
        self::inWords($notice['effective_on']),
        $notice['expires_on'] === '' ? (string) new TranslatableMarkup('Never') : self::inWords($notice['expires_on']),
        (string) new TranslatableMarkup('@seen of @count', ['@seen' => $notice['seen'], '@count' => $notice['recipients']]),
        ['data' => ['#plain_text' => self::sentInWords($notice)]],
        ['data' => [
          '#type' => 'operations',
          '#links' => [
            'edit' => ['title' => new TranslatableMarkup('Edit'), 'url' => $editUrl],
            'delete' => ['title' => new TranslatableMarkup('Delete'), 'url' => self::url('delete', $audience, $targetId, (int) $notice['id'])],
          ],
        ]],
      ];
    }
    return [
      'table' => [
        '#type' => 'table',
        '#header' => [
          new TranslatableMarkup('Notice'),
          new TranslatableMarkup('Level'),
          new TranslatableMarkup('State'),
          new TranslatableMarkup('Effective on'),
          new TranslatableMarkup('Expires on'),
          new TranslatableMarkup('Seen by'),
          new TranslatableMarkup('Sent'),
          new TranslatableMarkup('Operations'),
        ],
        '#rows' => $rows,
        '#empty' => new TranslatableMarkup('No notices to change.'),
      ],
      'note' => [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => new TranslatableMarkup('Edit and Delete apply to everyone who got the notice. A few sent before this list was added (December 2026) may not be on it, and those cannot be changed.'),
      ],
    ];
  }

  /**
   * The Edit or Delete page of a notice.
   */
  public static function url(string $action, string $audience, ?int $targetId, int $noticeId): Url {
    return Url::fromRoute(self::ROUTES[$audience] . '_notice_' . $action, self::target($audience, $targetId) + ['notice_id' => $noticeId]);
  }

  /**
   * The page that lists the notices of an audience: a group's own page, else NoticeController's.
   */
  public static function listUrl(string $audience, ?int $targetId): Url {
    return Url::fromRoute(self::ROUTES[$audience] . ($audience === 'group' ? '' : '_notices'), self::target($audience, $targetId));
  }

  private static function target(string $audience, ?int $targetId): array {
    return match ($audience) {
      'group' => ['group_id' => $targetId],
      'user' => ['user_id' => $targetId],
      default => [],
    };
  }

  /**
   * "Dec 20, 2026 by Paul, changed Dec 22, 2026".
   */
  private static function sentInWords(array $notice): string {
    $sent = (string) new TranslatableMarkup('@day by @name', ['@day' => self::inWords($notice['sent_on']), '@name' => $notice['sent_by']]);
    return $notice['edited_on'] === '' ? $sent : $sent . ', ' . new TranslatableMarkup('changed @day', ['@day' => self::inWords($notice['edited_on'])]);
  }

  private static function inWords(string $day): string {
    return (new \DateTimeImmutable($day))->format('M j, Y');
  }

}
