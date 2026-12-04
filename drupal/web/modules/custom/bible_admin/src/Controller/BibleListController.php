<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Controller;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\Core\Controller\ControllerBase;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;

/**
 * The list of Bibles in the search database.
 */
class BibleListController extends ControllerBase {

  public function __construct(private readonly BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function build(): array {
    $build = [
      '#cache' => ['max-age' => 0],
      'intro' => [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $this->t('These are the Bibles of the site: those in its own database (only published ones appear on the public site; a newly uploaded Bible stays hidden until you publish it) and those that come from YouVersion and API.Bible (shown on the public site unless you hide them).'),
      ],
    ];

    try {
      $translations = $this->manager->listTranslations();
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return $build;
    }

    $rows = [];
    foreach ($translations as $translation) {
      $code = $translation['code'];
      $links = [
        $translation['is_published']
          ? ['title' => $this->t('Hide'), 'url' => Url::fromRoute('bible_admin.change', ['action' => 'unpublish', 'code' => $code])]
          : ['title' => $this->t('Publish'), 'url' => Url::fromRoute('bible_admin.change', ['action' => 'publish', 'code' => $code])],
        ['title' => $this->t('Delete'), 'url' => Url::fromRoute('bible_admin.change', ['action' => 'delete', 'code' => $code])],
      ];
      $rows[] = [
        ['data' => ['#plain_text' => $code]],
        ['data' => ['#plain_text' => $translation['name']]],
        ['data' => ['#plain_text' => $this->t('This site')]],
        ['data' => ['#plain_text' => $translation['language']]],
        ['data' => ['#plain_text' => $translation['license']]],
        ['data' => ['#plain_text' => number_format((int) $translation['verse_count'])]],
        ['data' => ['#plain_text' => $translation['is_published'] ? $this->t('Published') : $this->t('Hidden')]],
        ['data' => ['#type' => 'operations', '#links' => $links]],
      ];
    }

    // The Bibles from outside the site (YouVersion, API.Bible), which can be hidden or shown on the public site
    // (2026-12-04). Their text is not kept here, so they have no verse count and cannot be deleted.
    try {
      foreach ($this->manager->listOutsideBibles() as $bible) {
        $code = $bible['code'];
        $rows[] = [
          ['data' => ['#plain_text' => $code]],
          ['data' => ['#plain_text' => $bible['name']]],
          ['data' => ['#plain_text' => $bible['source'] === 'youversion' ? $this->t('YouVersion') : $this->t('API.Bible')]],
          ['data' => ['#plain_text' => 'en']],
          ['data' => ['#plain_text' => $this->t('Licensed')]],
          ['data' => ['#plain_text' => '—'], 'data-sort-value' => '0'],
          ['data' => ['#plain_text' => $bible['hidden'] ? $this->t('Hidden') : $this->t('Shown')]],
          ['data' => ['#type' => 'operations', '#links' => [
            $bible['hidden']
              ? ['title' => $this->t('Show'), 'url' => Url::fromRoute('bible_admin.change_outside', ['action' => 'show', 'code' => $code])]
              : ['title' => $this->t('Hide'), 'url' => Url::fromRoute('bible_admin.change_outside', ['action' => 'hide', 'code' => $code])],
          ]]],
        ];
      }
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addWarning($this->t('The Bibles from YouVersion and API.Bible could not be listed: @problem', ['@problem' => $exception->getMessage()]));
    }

    $build['table'] = [
      '#type' => 'table',
      '#header' => [
        $this->t('Code'),
        $this->t('Name'),
        $this->t('From'),
        $this->t('Language'),
        $this->t('License'),
        $this->t('Verses'),
        $this->t('Status'),
        ['data' => $this->t('Operations'), 'data-no-sort' => 'true'],
      ],
      '#rows' => $rows,
      // Click a header to sort by it (js/sortable-table.js): again to reverse, a third time to clear.
      '#attributes' => ['class' => ['bible-admin-sortable']],
      '#attached' => ['library' => ['bible_admin/sortable_table']],
      '#empty' => $this->t('There are no Bibles in the search database.'),
    ];
    return $build;
  }

}
