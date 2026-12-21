<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\Core\Form\ConfirmFormBase;
use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;

/**
 * Asks before deleting a site address's branding and its icons.
 */
class DeleteSiteBrandForm extends ConfirmFormBase {

  private ?array $brand = NULL;

  public function __construct(private readonly BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_delete_site_brand';
  }

  public function buildForm(array $form, FormStateInterface $form_state, ?string $marker = NULL): array {
    try {
      $this->brand = $this->manager->getSiteBrand((string) $marker);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return ['back' => ['#type' => 'link', '#title' => $this->t('Back to the site addresses'), '#url' => $this->getCancelUrl()]];
    }
    $form_state->set('marker', $this->brand['marker']);
    $form = parent::buildForm($form, $form_state);
    $form['#cache'] = ['max-age' => 0];
    return $form;
  }

  public function getQuestion() {
    return $this->t('Delete the branding of “@title”?', ['@title' => $this->brand['title'] ?? '']);
  }

  public function getDescription() {
    return $this->t('Its name, tagline, welcome paragraph, footer line and icons are deleted. Visitors who still come with ?site=@marker then see the site as it is. The redirect on the web server is not changed: take it off there too if the address should stop working.', ['@marker' => $this->brand['marker'] ?? '']);
  }

  public function getConfirmText() {
    return $this->t('Delete');
  }

  public function getCancelUrl(): Url {
    return Url::fromRoute('bible_admin.site_brands');
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    try {
      $brand = $this->manager->deleteSiteBrand((string) $form_state->get('marker'));
      $this->messenger()->addStatus($this->t('Deleted the branding of “@title”.', ['@title' => $brand['title']]));
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
    }
    $form_state->setRedirect('bible_admin.site_brands');
  }

}
