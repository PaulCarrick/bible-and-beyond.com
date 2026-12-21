<?php

declare(strict_types=1);

namespace Drupal\bible_admin;

use Drupal\Core\StringTranslation\TranslatableMarkup;
use Drupal\Core\Url;

/**
 * The picture at the start of each row of an admin list of site users (added 2026-12-21 at the owner's request):
 * the account's head shot, small, or an outline of a person without one. A click opens the larger picture over the
 * page (js/person-pictures.js): the account's Planning Center photo when it is connected (fetched from Planning
 * Center the first time and kept on the server, people_pictures.py), else its head shot. Also the person's name as a
 * link to their Site users entry, for those who may open it, as on a group's members.
 *
 * A page asks for all its pictures at once (load), then puts header() first in its table header and cell() first
 * in each row, and attach()es the library.
 */
final class PersonPicture {

  /**
   * An outline of a head and shoulders, for an account with no picture and for contacts.
   */
  private const OUTLINE = '<svg viewBox="0 0 32 32" width="32" height="32" aria-hidden="true" focusable="false"><circle cx="16" cy="16" r="15" fill="#e8eef5" stroke="#9aaabb"/><circle cx="16" cy="12.5" r="5" fill="none" stroke="#5b6b7c" stroke-width="1.6"/><path d="M7.5 26.5c1.6-4.6 4.8-7 8.5-7s6.9 2.4 8.5 7" fill="none" stroke="#5b6b7c" stroke-width="1.6"/></svg>';

  /**
   * The small pictures of these accounts. A problem leaves the rows with the outline rather than stopping the page.
   */
  public static function load(BibleManager $manager, array $userIds): array {
    try {
      return $manager->personPictures($userIds);
    }
    catch (BibleManagerException $exception) {
      \Drupal::logger('bible_admin')->warning('The pictures of a list could not be read: @message', ['@message' => $exception->getMessage()]);
      return [];
    }
  }

  /**
   * The header cell over the pictures (its words read only by screen readers; the column does not sort).
   */
  public static function header(): array {
    return [
      'data' => ['#markup' => '<span class="visually-hidden">' . new TranslatableMarkup('Picture') . '</span>'],
      'data-no-sort' => '',
      'class' => ['bible-admin-person-picture-column'],
    ];
  }

  /**
   * The table cell with the picture of the account (NULL for a contact with no account).
   */
  public static function cell(array $pictures, ?int $userId, string $name): array {
    return ['data' => self::icon($pictures, $userId, $name), 'class' => ['bible-admin-person-picture-column']];
  }

  /**
   * The picture itself: a button that opens the larger one when there is one, else just the picture.
   */
  public static function icon(array $pictures, ?int $userId, string $name): array {
    $known = $userId ? ($pictures[(string) $userId] ?? NULL) : NULL;
    $picture = $known['picture'] ?? NULL;
    $name = trim($name) !== '' ? trim($name) : (string) new TranslatableMarkup('This person');
    if ($userId && !empty($known['photo'])) {
      return [
        '#type' => 'inline_template',
        '#template' => '<button type="button" class="bible-admin-person-picture" data-photo-url="{{ address }}" data-name="{{ name }}" title="{{ label }}" aria-label="{{ label }}">{% if picture %}<img src="{{ picture }}" alt="" width="32" height="32">{% else %}{{ outline|raw }}{% endif %}</button>',
        '#context' => [
          'address' => Url::fromRoute('bible_admin.person_photo', ['user_id' => $userId])->toString(),
          'name' => $name,
          'label' => (string) new TranslatableMarkup('Show the picture of @name', ['@name' => $name]),
          'picture' => $picture,
          'outline' => self::OUTLINE,
        ],
      ];
    }
    return [
      '#type' => 'inline_template',
      '#template' => '<span class="bible-admin-person-picture is-still">{% if picture %}<img src="{{ picture }}" alt="" width="32" height="32">{% else %}{{ outline|raw }}{% endif %}</span>',
      '#context' => ['picture' => $picture, 'outline' => self::OUTLINE],
    ];
  }

  /**
   * The name, linked to the account's Site users entry when there is one and this user may open it.
   */
  public static function nameLink(?int $userId, string $name): array {
    if ($userId) {
      $url = Url::fromRoute('bible_admin.site_user_edit', ['user_id' => $userId]);
      if ($url->access()) {
        return ['#type' => 'link', '#title' => $name, '#url' => $url];
      }
    }
    return ['#plain_text' => $name];
  }

  /**
   * The picture followed by the name (linked as nameLink does), for a list whose rows are not people themselves
   * (an appointment's maker, a post's author, a voicemail's caller), where the picture goes beside the name.
   */
  public static function nameWithPicture(array $pictures, ?int $userId, string $name): array {
    return [
      '#type' => 'container',
      '#attributes' => ['class' => ['bible-admin-person-name']],
      'picture' => self::icon($pictures, $userId, $name),
      'name' => self::nameLink($userId, $name),
    ];
  }

  /**
   * The account's picture shown large at the top of its Site users Edit page (added 2026-12-21 at the owner's
   * request; not editable there). It is the same picture a click on a list's icon opens, through the same route, so
   * the same rules apply: the Planning Center photo for a connected account while Planning Center is set up, fetched
   * the first time and kept on the server, else the head shot; an outline when there is neither. A click shows it at
   * full size over the page.
   */
  public static function portrait(BibleManager $manager, int $userId, string $name): array {
    $pictures = self::load($manager, [$userId]);
    $name = trim($name) !== '' ? trim($name) : (string) new TranslatableMarkup('This person');
    $build = [
      '#type' => 'container',
      '#attributes' => ['class' => ['bible-admin-person-portrait']],
      '#weight' => -100,
    ];
    if (!empty($pictures[(string) $userId]['photo'])) {
      $build['picture'] = [
        '#type' => 'inline_template',
        '#template' => '<button type="button" class="bible-admin-person-picture is-large" data-photo-url="{{ address }}" data-name="{{ name }}" title="{{ label }}" aria-label="{{ label }}"><img src="{{ address }}" alt="{{ name }}" width="160" height="160"></button>',
        '#context' => [
          'address' => Url::fromRoute('bible_admin.person_photo', ['user_id' => $userId])->toString(),
          'name' => $name,
          'label' => (string) new TranslatableMarkup('Show the picture of @name at full size', ['@name' => $name]),
        ],
      ];
    }
    else {
      $build['picture'] = [
        '#type' => 'inline_template',
        '#template' => '<span class="bible-admin-person-picture is-large is-still">{{ outline|raw }}</span><span class="bible-admin-person-portrait-none">{{ words }}</span>',
        '#context' => ['outline' => self::OUTLINE, 'words' => (string) new TranslatableMarkup('No picture')],
      ];
    }
    self::attach($build);
    return $build;
  }

  /**
   * Adds the overlay's script and the pictures' style to a page.
   */
  public static function attach(array &$build): void {
    $build['#attached']['library'][] = 'bible_admin/person_pictures';
  }

}
