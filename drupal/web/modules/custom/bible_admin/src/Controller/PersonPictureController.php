<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Controller;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\Core\Controller\ControllerBase;
use Symfony\Component\DependencyInjection\ContainerInterface;
use Symfony\Component\HttpFoundation\BinaryFileResponse;
use Symfony\Component\HttpKernel\Exception\NotFoundHttpException;

/**
 * The larger picture of a site account, opened from the picture at the start of a row in the admin lists
 * (PersonPicture): its Planning Center photo when it is connected (fetched the first time and kept on the server),
 * else its head shot. Read from the server by Drupal itself; never public.
 */
class PersonPictureController extends ControllerBase {

  private const MEDIA_TYPES = ['image/jpeg', 'image/png', 'image/webp', 'image/gif'];

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function photo(string $user_id): BinaryFileResponse {
    try {
      $photo = $this->manager->personPhoto((int) $user_id);
    }
    catch (BibleManagerException $exception) {
      throw new NotFoundHttpException();
    }
    $path = (string) ($photo['path'] ?? '');
    $mediaType = (string) ($photo['media_type'] ?? '');
    if (!in_array($mediaType, self::MEDIA_TYPES, TRUE) || !is_file($path)) {
      throw new NotFoundHttpException();
    }
    return new BinaryFileResponse($path, 200, [
      'Content-Type' => $mediaType,
      'Cache-Control' => 'private, max-age=3600',
      'X-Content-Type-Options' => 'nosniff',
    ], FALSE);
  }

}
