<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Routing;

use Drupal\bible_admin\TwoStepLogin;
use Drupal\Core\Routing\RouteSubscriberBase;
use Symfony\Component\Routing\RouteCollection;

/**
 * Two-step login (TwoStepLogin): Drupal's JSON login (POST /user/login?_format=json) logs in with a password alone,
 * so it is closed while two-step login is on. Nothing on this site uses it.
 */
class TwoStepRouteSubscriber extends RouteSubscriberBase {

  protected function alterRoutes(RouteCollection $collection): void {
    if (TwoStepLogin::isOff()) {
      return;
    }
    $route = $collection->get('user.login.http');
    if ($route !== NULL) {
      $route->setRequirements(['_access' => 'FALSE']);
    }
  }

}
