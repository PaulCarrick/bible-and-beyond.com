<?php

namespace Drupal\bible_admin;

use Drupal\Core\Url;

/**
 * The first column of an admin list as a link to the row's Edit page (2026-12-21, the owner's request: on every list
 * whose Operations offer Edit, and whose first column is not already a member's link, the first column opens Edit).
 */
final class EditLink {

  /**
   * The title linked to the Edit page when this user may open it, else as plain text. $smallText, when given, is
   * shown on a line of its own under the title, not linked (a song's or map's link on the site, for example).
   */
  public static function title(string $title, Url $editUrl, string $smallText = ''): array {
    $element = $editUrl->access()
      ? ['title' => ['#type' => 'link', '#title' => $title, '#url' => $editUrl]]
      : ['title' => ['#plain_text' => $title]];
    if ($smallText !== '') {
      $element['small'] = ['#type' => 'html_tag', '#tag' => 'small', '#value' => $smallText, '#prefix' => '<br>'];
    }
    return $element;
  }

}
