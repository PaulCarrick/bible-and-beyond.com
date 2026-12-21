<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Controller;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\bible_admin\EditLink;
use Drupal\Core\Controller\ControllerBase;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;

/**
 * The site addresses with their own branding (site_brands.py; the owner's request, 2026-12-21, for
 * bible.orcas.church and community.orcas.church): each with its marker, the addresses that redirect to it, its name
 * and which parts are its own; Edit and Delete.
 */
class SiteBrandListController extends ControllerBase {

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
        '#value' => $this->t('Other addresses of this same site, such as bible.orcas.church, each with its own name, tagline, welcome paragraph, footer line and icons. The web server sends every visit to such an address on to this site with <code>?site=<em>marker</em></code> added, and the site keeps that marker in the address of every page, so the visitor keeps seeing that branding. Logins are the same everywhere: it is one site. Whatever an address leaves empty is the site’s own from Site settings. The redirect itself is set up on the server (nginx), not here.'),
      ],
    ];
    try {
      $brands = $this->manager->listSiteBrands();
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return $build;
    }

    $rows = [];
    foreach ($brands as $brand) {
      $editUrl = Url::fromRoute('bible_admin.site_brand_edit', ['marker' => $brand['marker']]);
      $own = [];
      if ($brand['tagline'] !== NULL) {
        $own[] = (string) $this->t('tagline');
      }
      if ($brand['welcome_html'] !== NULL) {
        $own[] = (string) $this->t('welcome paragraph');
      }
      if ($brand['copyright'] !== NULL) {
        $own[] = (string) $this->t('footer line');
      }
      if (($brand['icons']['header'] ?? NULL) !== NULL) {
        $own[] = (string) $this->t('header emblem');
      }
      if (($brand['icons']['tab'] ?? NULL) !== NULL) {
        $own[] = (string) $this->t('browser-tab icon');
      }
      $rows[] = [
        ['data' => EditLink::title((string) $brand['title'], $editUrl)],
        ['data' => ['#markup' => '<code>?site=' . htmlspecialchars($brand['marker'], ENT_QUOTES) . '</code>']],
        ['data' => ['#plain_text' => $brand['addresses'] !== '' ? $brand['addresses'] : '—']],
        ['data' => ['#plain_text' => $own === [] ? (string) $this->t('Only the name') : implode(', ', $own)]],
        ['data' => ['#type' => 'operations', '#links' => [
          ['title' => $this->t('Edit'), 'url' => $editUrl],
          ['title' => $this->t('Delete'), 'url' => Url::fromRoute('bible_admin.site_brand_delete', ['marker' => $brand['marker']])],
        ]]],
      ];
    }
    $build['table'] = [
      '#type' => 'table',
      '#header' => [$this->t('Name shown'), $this->t('Marker'), $this->t('Addresses'), $this->t('Its own'), $this->t('Operations')],
      '#rows' => $rows,
      '#empty' => $this->t('There are no other addresses yet. Use Add a site address.'),
    ];
    return $build;
  }

}
