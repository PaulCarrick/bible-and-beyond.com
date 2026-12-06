<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\bible_admin\GroupEditor;
use Drupal\Core\Form\FormBase;
use Drupal\Core\Form\FormStateInterface;
use Symfony\Component\DependencyInjection\ContainerInterface;

/**
 * Under the list on the External sites page (2026-12-06, the owner's request): the paragraph at the top of the public
 * site's External sites page and the note at its foot, each in the admin editor like the other boxes. Kept as the site
 * settings external_sites_intro and external_sites_note (site_settings.py, cleaned there); empty shows none. The
 * paragraph starts with the words the page had before.
 */
class ExternalSitesNoteForm extends FormBase {

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_external_sites_note';
  }

  public function buildForm(array $form, FormStateInterface $form_state): array {
    $form['#cache'] = ['max-age' => 0];
    try {
      $settings = $this->manager->getSiteSettings()['settings'];
      $note = (string) ($settings['external_sites_note'] ?? '');
      $intro = (string) ($settings['external_sites_intro'] ?? '');
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return $form;
    }
    $form['intro_box'] = [
      '#type' => 'details',
      '#title' => $this->t('Paragraph at the top of the External sites page'),
      '#open' => TRUE,
    ];
    $form['intro_box']['external_sites_intro'] = GroupEditor::field((string) $this->t('Paragraph'), $intro, 4, FALSE, (string) $this->t('Shown to visitors under the heading of the public site’s External sites page, above the list of sites. Leave it empty for none.'));
    $form['note_box'] = [
      '#type' => 'details',
      '#title' => $this->t('Note at the foot of the External sites page'),
      '#open' => TRUE,
    ];
    $form['note_box']['external_sites_note'] = GroupEditor::field((string) $this->t('Note'), $note, 5, FALSE, (string) $this->t('Shown to visitors under the list of sites on the public site’s External sites page. Leave it empty for no note.'));
    $form['actions'] = ['#type' => 'actions'];
    $form['actions']['submit'] = ['#type' => 'submit', '#value' => $this->t('Save the paragraph and the note')];
    return $form;
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    try {
      $this->manager->saveSiteSettings([
        'external_sites_intro' => GroupEditor::value($form_state->getValue('external_sites_intro')),
        'external_sites_note' => GroupEditor::value($form_state->getValue('external_sites_note')),
      ]);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      $form_state->setRebuild();
      return;
    }
    $this->messenger()->addStatus($this->t('The paragraph and the note were saved.'));
  }

}
