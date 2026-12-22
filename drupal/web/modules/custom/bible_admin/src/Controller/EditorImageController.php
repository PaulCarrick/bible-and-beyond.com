<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Controller;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\Core\Controller\ControllerBase;
use Symfony\Component\DependencyInjection\ContainerInterface;
use Symfony\Component\HttpFoundation\File\UploadedFile;
use Symfony\Component\HttpFoundation\JsonResponse;
use Symfony\Component\HttpFoundation\Request;

/**
 * Takes a picture from the Image button of the editors (messages, notices, signatures, tasks and the other boxes with
 * the group_email format) and answers the way Drupal's own upload address does, with the picture's address on the
 * public site.
 */
class EditorImageController extends ControllerBase {

  public function __construct(private readonly BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function upload(Request $request): JsonResponse {
    $file = $request->files->get('upload');
    if (!$file instanceof UploadedFile || !$file->isValid()) {
      return $this->problem($file instanceof UploadedFile ? $file->getErrorMessage() : 'No picture was received.');
    }
    if ($file->getSize() > BibleManager::MAX_EDITOR_IMAGE_BYTES) {
      return $this->problem('The picture is too large: at most ' . (int) (BibleManager::MAX_EDITOR_IMAGE_BYTES / 1048576) . ' MB.');
    }
    try {
      $image = $this->manager->saveEditorImage($file);
    }
    catch (BibleManagerException $exception) {
      return $this->problem($exception->getMessage());
    }
    // Drupal's editor also expects the id of one of its own files; the picture is not one, so any id does. It is
    // dropped when the text is saved.
    return new JsonResponse(['url' => $image['url'], 'uuid' => $image['name'], 'entity_type' => 'file'], 201);
  }

  private function problem(string $message): JsonResponse {
    return new JsonResponse(['error' => ['message' => $message]], 422);
  }

}
