<?php

declare(strict_types=1);

// Component checks for pilot_admin.php only. No token, route or permanent schema.
use OpenEMR\Common\Acl\AccessDeniedException;
use OpenEMR\Common\Auth\OpenIDConnect\Validators\ScopeValidatorFactory;
use OpenEMR\Common\Database\QueryUtils;
use OpenEMR\Common\Http\HttpRestParsedRoute;
use OpenEMR\Common\Http\HttpRestRequest;
use OpenEMR\Common\Logging\SystemLogger;
use OpenEMR\Events\RestApiExtend\RestApiSecurityCheckEvent;
use OpenEMR\Modules\ProviderSync\ProviderOnboardingApiBoundary;
use OpenEMR\Modules\ProviderSync\ProviderOnboardingController;
use OpenEMR\Modules\ProviderSync\ProviderScopeBoundary;

function checkReadScope(HttpRestRequest $request, string $resource, string $suffix): void
{
    $route = '/fhir/' . $resource . $suffix;
    $parsed = new HttpRestParsedRoute('GET', $route, "GET $route");
    ensurePilot($parsed->isValid() && $parsed->getResource() === $resource && !$parsed->getInstanceIdentifier());
    $event = new RestApiSecurityCheckEvent($request);
    $event->setScopeType('user');
    $event->setResource($resource);
    $event->setPermission('s'); // Non-instance GET in HttpRestRouteHandler.
    $factory = new ScopeValidatorFactory();
    $request->setAccessTokenScopeValidationArray($factory->buildScopeValidatorArray(['user/Patient.read']));
    $denied = false;
    try {
        ProviderScopeBoundary::authorize($event);
    } catch (AccessDeniedException $e) {
        $denied = true;
    }
    ensurePilot($denied);
    $request->setAccessTokenScopeValidationArray($factory->buildScopeValidatorArray(["user/$resource.read"]));
    ProviderScopeBoundary::authorize($event);
}

function checkPilotQueue(HttpRestRequest $admin, HttpRestRequest $clinical): void
{
    $empty = static fn () => countPilot('SELECT COUNT(*) AS n FROM provider_onboarding_status') === 0;
    ensurePilot($empty());
    readPilotQueue($admin, $clinical, 0);
    // Shadow the installed queue for this connection only. No patient or
    // application is created, even on failure. Only temporary tables can drop.
    QueryUtils::sqlStatementThrowException(
        'CREATE TEMPORARY TABLE dod_empty_queue LIKE provider_onboarding_status', [], true);
    QueryUtils::sqlStatementThrowException(
        'CREATE TEMPORARY TABLE provider_onboarding_status LIKE dod_empty_queue', [], true);
    try {
        $ddl = QueryUtils::fetchRecordsNoLog('SHOW CREATE TABLE provider_onboarding_status')[0]['Create Table'];
        ensurePilot(str_starts_with($ddl, 'CREATE TEMPORARY TABLE '));
        QueryUtils::sqlStatementThrowException(
            "INSERT INTO provider_onboarding_status (provider_id, state) VALUES (?, 'ready_for_review')",
            [$clinical->getRequestUserId()], true);
        readPilotQueue($admin, $clinical, 1);
    } finally {
        QueryUtils::sqlStatementThrowException('DROP TEMPORARY TABLE provider_onboarding_status', [], true);
        QueryUtils::sqlStatementThrowException('DROP TEMPORARY TABLE dod_empty_queue', [], true);
    }
    ensurePilot($empty());
}

function readPilotQueue(HttpRestRequest $admin, HttpRestRequest $clinical, int $total): void
{
    foreach ([$admin, $clinical] as $request) {
        checkReadScope($request, 'ProviderOnboarding', '');
        $response = ProviderOnboardingApiBoundary::handleRead(
            $request, static fn () => (new ProviderOnboardingController())->listByState($request), new SystemLogger()
        );
        ensurePilot($response->getHeaderLine('Cache-Control') === 'no-store');
        $body = json_decode((string) $response->getBody(), true, 16, JSON_THROW_ON_ERROR);
        if ($request === $admin) {
            ensurePilot($response->getStatusCode() === 200 && $body['resourceType'] === 'Parameters');
            $entries = array_column($body['parameter'], null, 'name');
            ensurePilot($entries['total']['valueInteger'] === $total);
            $rows = json_decode($entries['entries']['valueString'], true, 16, JSON_THROW_ON_ERROR);
            ensurePilot(count($rows) === $total && (!$total || $rows[0]['provider_id'] === $clinical->getRequestUserId()
                && $rows[0]['state'] === 'ready_for_review'));
        } else {
            ensurePilot($response->getStatusCode() === 403 && $body['resourceType'] === 'OperationOutcome'
                && $body['issue'][0]['code'] === 'forbidden' && !isset($body['parameter']));
        }
    }
}
