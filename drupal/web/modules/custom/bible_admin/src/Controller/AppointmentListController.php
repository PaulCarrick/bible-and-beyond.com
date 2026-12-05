<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Controller;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\Core\Controller\ControllerBase;
use Drupal\Core\Link;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;
use Symfony\Component\HttpFoundation\RequestStack;

/**
 * Appointments (added 2026-12-05 at the owner's request): the appointments members made on the site's Appointments
 * page, coming ones soonest first (with the past 30 days on request), each with its organizer and how many confirmed,
 * declined and have not answered. Open goes to AppointmentForm.
 */
class AppointmentListController extends ControllerBase {

  public function __construct(protected BibleManager $manager, protected RequestStack $requests) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'), $container->get('request_stack'));
  }

  public function list(): array {
    $past = (bool) $this->requests->getCurrentRequest()->query->get('past');
    $build = ['#cache' => ['max-age' => 0]];
    try {
      $appointments = $this->manager->listAppointments($past);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return $build;
    }
    $build['intro'] = [
      '#markup' => '<p>' . $this->t('Appointments members made on the site. Open one to record the answer of someone who replied to the email instead of pressing its Confirm or Decline button, or to add or remove people.') . '</p>',
    ];
    $build['switch'] = [
      '#markup' => '<p>' . Link::fromTextAndUrl(
        $past ? $this->t('Show only the coming appointments') : $this->t('Show the past 30 days too'),
        Url::fromRoute('bible_admin.appointments', [], $past ? [] : ['query' => ['past' => 1]]),
      )->toString() . '</p>',
    ];
    $rows = [];
    foreach ($appointments as $appointment) {
      $state = !empty($appointment['cancelled']) ? $this->t('Cancelled') : (!empty($appointment['is_past']) ? $this->t('Past') : $this->t('Coming'));
      $rows[] = [
        ['data' => ['#plain_text' => $appointment['when']], 'data-sort-value' => $appointment['starts_at']],
        ['data' => ['#plain_text' => $appointment['title']]],
        ['data' => ['#plain_text' => $appointment['organizer']]],
        (string) (int) $appointment['confirmed'],
        (string) (int) $appointment['declined'],
        (string) (int) $appointment['waiting'],
        (string) $state,
        ['data' => [
          '#type' => 'link',
          '#title' => $this->t('Open'),
          '#url' => Url::fromRoute('bible_admin.appointment_edit', ['appointment_id' => (int) $appointment['id']]),
          '#attributes' => ['class' => ['button', 'button--small']],
        ]],
      ];
    }
    $build['table'] = [
      '#type' => 'table',
      '#header' => [
        ['data' => $this->t('When'), 'data-sort-default' => 'ascending'],
        $this->t('Title'),
        $this->t('Made by'),
        $this->t('Confirmed'),
        $this->t('Declined'),
        $this->t('Not answered'),
        $this->t('Status'),
        ['data' => $this->t('Operations'), 'data-no-sort' => ''],
      ],
      '#rows' => $rows,
      '#empty' => $past ? $this->t('No appointments in the past 30 days or to come.') : $this->t('No coming appointments.'),
      '#attributes' => ['class' => ['bible-admin-sortable']],
      '#attached' => ['library' => ['bible_admin/sortable_table']],
    ];
    return $build;
  }

}
