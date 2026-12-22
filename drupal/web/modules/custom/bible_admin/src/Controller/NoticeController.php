<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Controller;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\bible_admin\NoticeList;
use Drupal\Core\Controller\ControllerBase;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;

/**
 * The notices sent to all users (Notices sent, on the Groups page) and to one account (Messages sent, in its Operations
 * on Site users), to change or delete (2026-12-22). A group's are on the group's own page.
 */
class NoticeController extends ControllerBase {

  public function __construct(private readonly BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function allUsers(): array {
    $build = [
      '#cache' => ['max-age' => 0],
      'back' => ['#type' => 'link', '#title' => $this->t('Back to the groups'), '#url' => Url::fromRoute('bible_admin.groups')],
    ];
    try {
      $build['list'] = NoticeList::build($this->manager->listNotices('all'), 'all');
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
    }
    return $build;
  }

  public function siteUser(string $user_id): array {
    $build = [
      '#cache' => ['max-age' => 0],
      'back' => ['#type' => 'link', '#title' => $this->t('Back to Site users'), '#url' => Url::fromRoute('bible_admin.site_users')],
    ];
    try {
      $user = $this->manager->getSiteUser((int) $user_id);
      $name = trim(($user['first_name'] ?? '') . ' ' . ($user['last_name'] ?? ''));
      $build['who'] = [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $this->t('The messages sent to @name with Message user. Notices to a group or to all users are on the Groups pages.', [
          '@name' => $name !== '' ? $name : BibleManager::accountLabel($user),
        ]),
      ];
      $build['list'] = NoticeList::build($this->manager->listNotices('user', (int) $user_id), 'user', (int) $user_id);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
    }
    return $build;
  }

}
