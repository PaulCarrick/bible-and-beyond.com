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
 * Under the list on the External sites page (2026-12-06, the owner's request): the note shown at the foot of the
 * public site's External sites page, in the admin editor like the other boxes. Kept as the site setting
 * external_sites_note (site_settings.py, cleaned there); empty shows no note.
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
      $note = (string) ($this->manager->getSiteSettings()['settings']['external_sites_note'] ?? '');
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return $form;
    }
    $form['note_box'] = [
      '#type' => 'details',
      '#title' => $this->t('Note at the foot of the External sites page'),
      '#open' => TRUE,
    ];
    $form['note_box']['external_sites_note'] = GroupEditor::field((string) $this->t('Note'), $note, 5, FALSE, (string) $this->t('Shown to visitors under the list of sites on the public site’s External sites page. Leave it empty for no note.'));
    $form['note_box']['actions'] = ['#type' => 'actions'];
    $form['note_box']['actions']['submit'] = ['#type' => 'submit', '#value' => $this->t('Save the note')];
    return $form;
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    try {
      $this->manager->saveSiteSettings(['external_sites_note' => GroupEditor::value($form_state->getValue('external_sites_note'))]);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      $form_state->setRebuild();
      return;
    }
    $this->messenger()->addStatus($this->t('The note was saved.'));
  }

}
