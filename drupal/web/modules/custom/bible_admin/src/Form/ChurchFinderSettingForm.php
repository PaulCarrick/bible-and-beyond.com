<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\Core\Form\FormBase;
use Drupal\Core\Form\FormStateInterface;
use Symfony\Component\DependencyInjection\ContainerInterface;

/**
 * At the top of the Connecting page (2026-12-04): whether the public site offers Find a church. On to start; a church
 * running its own copy of the site may not want to point its visitors to other churches. Kept as the site setting
 * church_finder (site_settings.py).
 */
class ChurchFinderSettingForm extends FormBase {

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_church_finder_setting';
  }

  public function buildForm(array $form, FormStateInterface $form_state): array {
    $form['#cache'] = ['max-age' => 0];
    try {
      $enabled = (bool) ($this->manager->getSiteSettings()['settings']['church_finder'] ?? TRUE);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return $form;
    }
    $form['church_finder'] = [
      '#type' => 'checkbox',
      '#title' => $this->t('Search for churches'),
      '#default_value' => $enabled,
      '#description' => $this->t('When ticked, the site has a <em>Find a church</em> page (under Connecting in its sidebar), where visitors type a city or ZIP code and an AI suggests mainstream Protestant churches near it. Clear it if this site should not point visitors to other churches: the page and its menu entry then disappear.'),
    ];
    $form['actions'] = ['#type' => 'actions'];
    $form['actions']['submit'] = ['#type' => 'submit', '#value' => $this->t('Save')];
    return $form;
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    $enabled = (bool) $form_state->getValue('church_finder');
    try {
      $this->manager->saveSiteSettings(['church_finder' => $enabled ? 'yes' : 'no']);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return;
    }
    $this->messenger()->addStatus($enabled
      ? $this->t('The site offers Find a church.')
      : $this->t('Find a church is turned off: its page and menu entry are gone from the site.'));
  }

}
