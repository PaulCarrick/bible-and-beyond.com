<?php

declare(strict_types=1);

namespace Drupal\bible_admin;

use Drupal\Core\Access\AccessResult;
use Drupal\Core\Access\AccessResultInterface;
use Drupal\Core\Cache\Cache;

/**
 * Whether Planning Center is set up: its Personal Access Token (Application ID and Secret) is saved on Site settings,
 * or given in ml-service/.env.
 *
 * The owner's rule (2026-12-19): the site must work with no Planning Center at all, so while the token is not set,
 * nothing about Planning Center shows in the admin pages: its routes are refused (so their menu entries and buttons
 * go too) and every page leaves out its Planning Center columns, boxes, buttons and words. The Site settings screen
 * itself still shows the Planning Center section, where the token is entered.
 *
 * The answer is kept in Drupal's state (bible_admin.planning_center), set whenever the service settings are saved
 * (BibleManager::saveServiceSettings) and, until then, asked of the ML service once. Anything built from it carries
 * the cache tag CACHE_TAG, which a save clears.
 */
class PlanningCenterAccess {

  public const STATE = 'bible_admin.planning_center';

  public const CACHE_TAG = 'bible_admin_planning_center';

  /**
   * Whether the Planning Center token is saved.
   */
  public static function isSetUp(): bool {
    $state = \Drupal::state();
    $known = $state->get(self::STATE);
    if ($known === NULL) {
      try {
        $known = self::fromSettings(\Drupal::service('bible_admin.manager')->getServiceSettings()['settings'] ?? []);
      }
      catch (\Throwable) {
        // The ML service could not be asked: hide it this time and ask again next time.
        return FALSE;
      }
      $state->set(self::STATE, $known);
    }
    return (bool) $known;
  }

  /**
   * Whether the token is set, from the service settings as manage_service_settings.py describes them.
   */
  public static function fromSettings(array $settings): bool {
    return !empty($settings['planning_center_app_id']['is_set']) && !empty($settings['planning_center_secret']['is_set']);
  }

  /**
   * Remembers the answer after the service settings were saved, and clears what was built from the old one.
   */
  public static function remember(array $settings): void {
    $isSetUp = self::fromSettings($settings);
    $wasSetUp = \Drupal::state()->get(self::STATE);
    \Drupal::state()->set(self::STATE, $isSetUp);
    // When it changes, every page built before is built again ("rendered"), as not every page carries the tag.
    Cache::invalidateTags($wasSetUp === $isSetUp ? [self::CACHE_TAG] : [self::CACHE_TAG, 'rendered']);
  }

  /**
   * The route requirement of every Planning Center page: _custom_access with this, beside its permission.
   */
  public static function access(): AccessResultInterface {
    return AccessResult::allowedIf(self::isSetUp())->addCacheTags([self::CACHE_TAG]);
  }

  /**
   * Adds the cache tag to a render array whose Planning Center parts depend on isSetUp().
   */
  public static function addCacheTag(array &$build): void {
    $build['#cache']['tags'][] = self::CACHE_TAG;
  }

}
