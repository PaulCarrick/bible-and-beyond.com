<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\bible_admin\GroupEditor;
use Drupal\Core\Form\FormBase;
use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;
use Symfony\Component\HttpFoundation\File\UploadedFile;

/**
 * Adds a site address with its own branding, or changes one (site_brands.py): the marker (new only), the addresses
 * that redirect to it, the name, tagline, welcome paragraph, footer line and the two icons. Empty ones use the
 * site's own from Site settings.
 */
class SiteBrandForm extends FormBase {

  private const ICONS = [
    'header' => 'Header emblem',
    'tab' => 'Browser-tab icon',
  ];

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_site_brand';
  }

  public function buildForm(array $form, FormStateInterface $form_state, ?string $marker = NULL): array {
    $form['#cache'] = ['max-age' => 0];
    $form['#attributes']['enctype'] = 'multipart/form-data';
    $brand = NULL;
    if ($marker !== NULL) {
      try {
        $brand = $this->manager->getSiteBrand($marker);
      }
      catch (BibleManagerException $exception) {
        $this->messenger()->addError($exception->getMessage());
        return ['back' => ['#type' => 'link', '#title' => $this->t('Back to the site addresses'), '#url' => Url::fromRoute('bible_admin.site_brands')]];
      }
      $form_state->set('marker', $brand['marker']);
    }

    if ($brand === NULL) {
      $form['marker'] = [
        '#type' => 'textfield',
        '#title' => $this->t('Marker'),
        '#maxlength' => 40,
        '#required' => TRUE,
        '#placeholder' => 'community',
        '#description' => $this->t('The word the web server adds to the address, as in <code>https://freestudy.bible/?site=community</code>: lower-case letters, digits and hyphens. It cannot be changed later, since links and bookmarks carry it.'),
      ];
    }
    else {
      $form['marker_shown'] = [
        '#type' => 'item',
        '#title' => $this->t('Marker'),
        '#markup' => '<code>?site=' . htmlspecialchars($brand['marker'], ENT_QUOTES) . '</code>',
        '#description' => $this->t('It cannot be changed: links and bookmarks carry it.'),
      ];
    }
    $form['addresses'] = [
      '#type' => 'textfield',
      '#title' => $this->t('Addresses that redirect here (optional)'),
      '#default_value' => $brand['addresses'] ?? '',
      '#maxlength' => 500,
      '#placeholder' => 'community.orcas.church',
      '#description' => $this->t('For your own reference, such as community.orcas.church. The redirect itself is set up on the web server.'),
    ];
    $form['title'] = [
      '#type' => 'textfield',
      '#title' => $this->t('Name shown in the header'),
      '#default_value' => $brand['title'] ?? '',
      '#maxlength' => 60,
      '#required' => TRUE,
      '#description' => $this->t('Shown beside the emblem, on the browser tab and on the welcome page, such as “Orcas Church Community”.'),
    ];
    $form['tagline'] = [
      '#type' => 'textfield',
      '#title' => $this->t('Tagline (optional)'),
      '#default_value' => $brand['tagline'] ?? '',
      '#maxlength' => 120,
      '#description' => $this->t('The short line under the name. Empty: “Read, search and study the Bible”, as on the site itself.'),
    ];
    $form['welcome'] = GroupEditor::field(
      (string) $this->t('Welcome paragraph (optional)'),
      (string) ($brand['welcome_html'] ?? ''),
      6,
      FALSE,
      (string) $this->t('The opening words of the welcome page. Empty: the site’s own welcome paragraph, with the site’s name in it changed to the name above.'),
    );
    $form['copyright'] = [
      '#type' => 'textfield',
      '#title' => $this->t('Footer line (optional)'),
      '#default_value' => $brand['copyright'] ?? '',
      '#maxlength' => 300,
      '#description' => $this->t('The line at the foot of every page. Empty: the site’s own copyright line.'),
    ];

    $descriptions = [
      'header' => $this->t('The emblem beside the name, shown 44 pixels square: a square picture of at least 88 by 88 pixels looks best.'),
      'tab' => $this->t('The small picture on the browser tab: a square picture of at least 32 by 32 pixels.'),
    ];
    foreach (self::ICONS as $kind => $label) {
      $icon = $brand['icons'][$kind] ?? NULL;
      $form[$kind . '_icon_group'] = ['#type' => 'fieldset', '#title' => $this->t($label)];
      $form[$kind . '_icon_group']['current'] = [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $icon === NULL ? $this->t('The site’s icon is used.') : $this->t('This address has its own:'),
      ];
      if ($icon !== NULL) {
        // A data: address made by the tool from the stored file; an SVG drawn by <img> cannot run anything.
        $form[$kind . '_icon_group']['preview'] = [
          '#type' => 'html_tag',
          '#tag' => 'img',
          '#attributes' => [
            'src' => $icon['data_uri'],
            'alt' => $this->t('The @label in use', ['@label' => mb_strtolower($label)]),
            'width' => 64,
            'height' => 64,
            'style' => 'object-fit: contain; border: 1px solid #ccc; padding: 4px; background: #fff;',
          ],
        ];
      }
      $form[$kind . '_icon_group'][$kind . '_icon'] = [
        '#type' => 'file',
        '#title' => $icon === NULL ? $this->t('Upload one for this address') : $this->t('Upload a different one'),
        '#description' => $descriptions[$kind] . ' ' . $this->t('PNG, JPEG, WebP, GIF, ICO or SVG, up to @size KB. Leave empty to keep what is used now.', ['@size' => (int) (BibleManager::MAX_ICON_BYTES / 1024)]),
        '#attributes' => ['accept' => '.png,.jpg,.jpeg,.webp,.gif,.ico,.svg'],
        '#attached' => ['library' => ['bible_admin/paste_picture']],
      ];
      if ($icon !== NULL) {
        $form[$kind . '_icon_group'][$kind . '_icon_remove'] = [
          '#type' => 'checkbox',
          '#title' => $this->t('Use the site’s icon instead'),
        ];
      }
    }

    $form['actions'] = ['#type' => 'actions'];
    $form['actions']['submit'] = ['#type' => 'submit', '#value' => $brand === NULL ? $this->t('Add the address') : $this->t('Save')];
    $form['actions']['cancel'] = [
      '#type' => 'link',
      '#title' => $this->t('Cancel'),
      '#url' => Url::fromRoute('bible_admin.site_brands'),
      '#attributes' => ['class' => ['button']],
    ];
    return $form;
  }

  public function validateForm(array &$form, FormStateInterface $form_state): void {
    if ($form_state->get('marker') === NULL && !preg_match('/^[a-z0-9][a-z0-9-]{0,39}$/', trim((string) $form_state->getValue('marker')))) {
      $form_state->setErrorByName('marker', $this->t('The marker must be lower-case letters, digits and hyphens, starting with a letter or digit, such as community.'));
    }
    foreach (self::ICONS as $kind => $label) {
      $file = $this->uploadedIcon($kind);
      if ($file === NULL) {
        continue;
      }
      if (!$file->isValid()) {
        $form_state->setErrorByName($kind . '_icon', $this->t('The @label could not be uploaded: @reason', ['@label' => mb_strtolower($label), '@reason' => $file->getErrorMessage()]));
      }
      elseif (!in_array(strtolower($file->getClientOriginalExtension()), BibleManager::ICON_EXTENSIONS, TRUE)) {
        $form_state->setErrorByName($kind . '_icon', $this->t('The @label must be a PNG, JPEG, WebP, GIF, ICO or SVG file.', ['@label' => mb_strtolower($label)]));
      }
      elseif ($file->getSize() > BibleManager::MAX_ICON_BYTES) {
        $form_state->setErrorByName($kind . '_icon', $this->t('The @label is larger than @size KB.', ['@label' => mb_strtolower($label), '@size' => (int) (BibleManager::MAX_ICON_BYTES / 1024)]));
      }
    }
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    $marker = $form_state->get('marker');
    $details = [
      'addresses' => (string) $form_state->getValue('addresses'),
      'title' => (string) $form_state->getValue('title'),
      'tagline' => (string) $form_state->getValue('tagline'),
      'welcome' => GroupEditor::value($form_state->getValue('welcome')),
      'copyright' => (string) $form_state->getValue('copyright'),
    ];
    if ($marker === NULL) {
      $details['marker'] = trim((string) $form_state->getValue('marker'));
    }
    try {
      $brand = $this->manager->saveSiteBrand($marker, $details);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      $form_state->setRebuild();
      return;
    }

    // The icons: a new upload replaces what is used; "Use the site's icon instead" removes this address's own.
    foreach (self::ICONS as $kind => $label) {
      try {
        $file = $this->uploadedIcon($kind);
        if ($file !== NULL) {
          $this->manager->saveSiteBrandIcon($brand['marker'], $kind, $file);
        }
        elseif ($form_state->getValue($kind . '_icon_remove')) {
          $this->manager->removeSiteBrandIcon($brand['marker'], $kind);
        }
      }
      catch (BibleManagerException $exception) {
        $this->messenger()->addError($this->t('The @label was not changed: @message', ['@label' => mb_strtolower($label), '@message' => $exception->getMessage()]));
      }
    }

    $this->messenger()->addStatus($marker === NULL
      ? $this->t('Added “@title”. Visitors who come with ?site=@marker now see it.', ['@title' => $brand['title'], '@marker' => $brand['marker']])
      : $this->t('Saved “@title”.', ['@title' => $brand['title']]));
    $form_state->setRedirect('bible_admin.site_brands');
  }

  private function uploadedIcon(string $kind): ?UploadedFile {
    $files = $this->getRequest()->files->get('files');
    $file = is_array($files) ? ($files[$kind . '_icon'] ?? NULL) : NULL;
    return $file instanceof UploadedFile ? $file : NULL;
  }

}
