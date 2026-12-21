<?php

declare(strict_types=1);

namespace OpenEMR\Modules\WorkspaceSso;

use GuzzleHttp\ClientInterface;
use OpenEMR\BC\ServiceContainer;
use OpenEMR\Common\Auth\OpenIDConnect\Repositories\ClientRepository;
use OpenEMR\Common\Auth\OpenIDConnect\Repositories\UserRepository;
use OpenEMR\Common\Csrf\CsrfUtils;
use OpenEMR\Common\Http\CurrentRequest;
use OpenEMR\Common\Http\HttpRestRequest;
use OpenEMR\Common\Logging\EventAuditLogger;
use OpenEMR\Core\OEGlobalsBag;
use OpenEMR\Events\Core\ModuleLoadEvents;
use OpenEMR\FHIR\Config\ServerConfig;
use OpenEMR\RestControllers\AuthorizationController;
use Symfony\Component\EventDispatcher\EventDispatcherInterface;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpFoundation\Session\SessionInterface;
use Symfony\Component\HttpKernel\Event\ResponseEvent;
use Symfony\Component\HttpKernel\KernelEvents;
use Throwable;
use UnexpectedValueException;

/** OpenEMR 8.6 only. Use the original authorization server and its consent form. */
final class Bootstrap
{
    private const MFA = '/workspace-mfa';
    private const CONSENT = AuthorizationController::ENDPOINT_SCOPE_AUTHORIZE_CONFIRM;
    private const CODE = AuthorizationController::DEVICE_CODE_ENDPOINT;
    private const KEY = 'workspace_sso_v1';

    private string $issuer;
    private array $binding;
    private DesktopGoogle $google;
    private SessionInterface $session;

    public function __construct(private readonly ?ClientInterface $transport = null)
    {
    }

    public function subscribeToEvents(EventDispatcherInterface $dispatcher): void
    {
        // The current kernel.request dispatch has already started. Like patient MFA,
        // inspect the actual OAuth request when all modules have loaded.
        $dispatcher->addListener(ModuleLoadEvents::MODULES_LOADED, function () use ($dispatcher): void {
            if (!CurrentRequest::has()) {
                return;
            }
            $request = CurrentRequest::get();
            $globals = OEGlobalsBag::getInstance();
            if (!$request->attributes->get('is_oauth2_request')
                || $request->getRequestSite() !== 'default'
                || $request->getBasePath() !== $globals->getWebRoot() . '/oauth2'
                || realpath($_SERVER['SCRIPT_FILENAME'] ?? '') !== $globals->getProjectDir() . '/oauth2/authorize.php') {
                return;
            }
            $this->session = $request->getSession();
            try {
                $response = $this->route($request, $dispatcher, $globals);
            } catch (Throwable) {
                $response = $this->deny();
            }
            if ($response !== null) {
                $this->session->save();
                $response->send();
                exit;
            }
        }, 95);
    }

    private function route(HttpRestRequest $request, EventDispatcherInterface $dispatcher, OEGlobalsBag $globals): ?Response
    {
        $path = $request->getRequestPathWithoutSite();
        $start = $path === DesktopGoogle::START;
        $session = $this->session;
        $pending = $session->get(self::KEY);
        $config = json_decode((string) getenv('OPENEMR_DESKTOP_CLIENTS'), true);
        // Native /authorize can accept GET or POST. Reserve dedicated clients for the pilot.
        if (!$start && str_contains((string) $path, '/authorize')) {
            $queryId = $request->query->all()['client_id'] ?? null;
            $postId = $request->request->all()['client_id'] ?? null;
            if ($pending !== null || (is_string($queryId) && isset($config[$queryId]))
                || (is_string($postId) && isset($config[$postId]))) {
                return $this->deny();
            }
        }
        if (!$start && $pending === null && !in_array($path, [DesktopGoogle::CALLBACK, DesktopGoogle::CONFIRM, self::MFA], true)) {
            return null;
        }
        $client = $start ? $request->query->getString('client_id') : $session->get('client_id');
        $this->issuer = AuthorizationController::getAuthBaseFullURL($globals, $session);
        if (!$globals->getBoolean('rest_api') || !$globals->getBoolean('google_signin_enabled')
            || $session->get('site_id') !== 'default' || !is_string($client)
            || $this->issuer !== $request->getSchemeAndHttpHost() . $request->getBasePath() . '/default'
            || !is_array($config[$client] ?? null)) {
            return $this->deny();
        }
        $this->binding = $config[$client];
        $this->google = new DesktopGoogle(
            DesktopGoogle::audience($globals->getString('google_signin_client_id'), getenv('OPENEMR_DESKTOP_GOOGLE_CLIENT_ID')),
            (string) getenv('OPENEMR_DESKTOP_GOOGLE_SECRET'),
            $this->issuer, $client, $this->binding, $this->transport
        );
        if ($start) {
            $this->start($request, $dispatcher);
            return null;
        }
        if (!is_array($pending) || $session->has('user_id') || $session->has('claims')
            || !hash_equals($pending['request'], $this->requestStamp())) {
            return $this->deny();
        }
        $this->google->check($pending, self::now());
        if ($path === DesktopGoogle::CONFIRM && $pending['step'] === 'confirm') {
            if (!$request->isMethod('POST') || $request->request->count() !== 1
                || !CsrfUtils::verifyCsrfToken($request->request->getString('csrf_token_form'), $session, self::KEY)) {
                return $this->deny();
            }
            $session->remove(self::KEY);
            // Keep the original OpenEMR request, broker PKCE challenge and deadline.
            // Replace all three Google proof values for this single interactive attempt.
            [$url, $next] = $this->google->begin(self::now(), true);
            $next['expires'] = $pending['expires'];
            $this->advance($next + ['step' => 'google', 'request' => $pending['request']]);
            return self::redirect($url);
        }
        if ($path === DesktopGoogle::CALLBACK && $pending['step'] === 'google' && $request->isMethod('GET')) {
            $session->remove(self::KEY);
            if ($request->query->has('error')) {
                if ($request->query->has('code') || !$this->google->canConfirm(
                    $pending, $request->query->getString('state'), $request->query->getString('error')
                )) {
                    return $this->deny();
                }
                unset($pending['nonce'], $pending['state'], $pending['verifier']);
                $pending['step'] = 'confirm';
                $this->advance($pending);
                return $this->confirmation();
            }
            [$until, $decision] = $this->google->finish(
                $pending, $request->query->getString('state'), $request->query->getString('code'), ServiceContainer::getClock()
            );
            unset($pending['nonce'], $pending['state'], $pending['verifier']);
            $staff = new Staff($this->binding, $this->google->mfa);
            $pending['staff'] = $staff->stamp;
            if ($until === null || $until <= self::now()) {
                if ($decision !== null) {
                    $staff->auditGoogleMfa($until === null ? $decision : 'stale evidence');
                }
                return $this->fallbackOrDeny($pending);
            }
            $staff->auditGoogleMfa($decision);
            $pending['google_mfa_until'] = $until;
            $pending['step'] = 'consent';
            $this->advance($pending);
            return self::redirect($this->issuer . self::CONSENT);
        }
        $staff = new Staff($this->binding, $this->google->mfa);
        if (!hash_equals($pending['staff'] ?? '', $staff->stamp)) {
            return $this->deny();
        }
        if ($path === self::MFA && $pending['step'] === 'totp' && !$this->google->mfa->googleOnly()) {
            if ($request->isMethod('GET')) {
                return $this->challenge();
            }
            if (!$request->isMethod('POST')
                || !CsrfUtils::verifyCsrfToken($request->request->getString('csrf_token_form'), $session, self::KEY)) {
                return $this->deny();
            }
            $session->remove(self::KEY);
            $staff->verify($request->request->getString('mfa_token'));
            $pending['step'] = 'consent';
            $this->advance($pending);
            return self::redirect($this->issuer . self::CONSENT);
        }
        $submit = $path === self::CODE && $request->isMethod('POST');
        if ($pending['step'] !== 'consent' || !($submit || ($path === self::CONSENT && $request->isMethod('GET')))) {
            return $this->deny();
        }
        // Recheck at both consent endpoints. Cancellation never grants a code.
        $cancel = $submit && $request->request->has('deny');
        $deadline = $pending['google_mfa_until'] ?? null;
        if ($this->google->mfa->googleOnly() && !is_int($deadline)) {
            return $this->deny();
        }
        if (!$cancel && $deadline !== null && $deadline <= self::now()) {
            $staff->auditGoogleMfa('expired during consent');
            return $this->fallbackOrDeny($pending);
        }
        if ($submit) {
            $request->request->remove('persist_login');
            // Core persists the session when issuing a code. Never persist module proof.
            $session->remove(self::KEY);
        }
        $this->prepareConsent($request, $dispatcher, $submit);
        return null;
    }

    private function start(HttpRestRequest $request, EventDispatcherInterface $dispatcher): void
    {
        $q = $request->query;
        if (!$request->isMethod('GET') || $request->getContent() !== '' || $q->has('launch')
            || $q->get('response_type') !== 'code' || $q->get('response_mode') !== 'fragment'
            || $q->get('code_challenge_method') !== 'S256'
            || !preg_match('/^[A-Za-z0-9_-]{43}$/D', $q->getString('code_challenge'))
            || !preg_match('/^[A-Za-z0-9_-]{32,128}$/D', $q->getString('state'))) {
            throw new UnexpectedValueException();
        }
        $this->checkClient($q->getString('client_id'), $q->getString('redirect_uri'), $q->getString('scope'));
        if (!$this->session->invalidate()) {
            throw new UnexpectedValueException();
        }
        $this->session->set('site_id', 'default');
        // Let the stock listener validate the entire request, including the PKCE challenge.
        $request->setRequestPath('/default/authorize');
        $dispatcher->addListener(KernelEvents::RESPONSE, function (ResponseEvent $event) use ($request): void {
            if ($event->getRequest() !== $request) {
                return;
            }
            try {
                $result = $event->getResponse();
                $login = $request->getBasePath() . '/default/provider/login';
                if ($result->getStatusCode() !== 307 || $result->headers->get('Location') !== $login) {
                    throw new UnexpectedValueException();
                }
                $stamp = $this->requestStamp();
                [$url, $pending] = $this->google->begin(self::now());
                $this->session->set(self::KEY, $pending + ['step' => 'google', 'request' => $stamp]);
                $event->setResponse(self::redirect($url));
            } catch (Throwable) {
                $event->setResponse($this->deny());
            }
        });
    }

    private function checkClient(string $id, string $redirect, string $scope): void
    {
        $client = (new ClientRepository())->getClientEntity($id);
        if (!$client || !$this->google->accepts($client, $redirect, explode(' ', $scope))) {
            throw new UnexpectedValueException();
        }
    }

    private function requestStamp(): string
    {
        $s = $this->session;
        $serial = $s->get('authRequestSerial');
        if (!is_string($serial) || $serial === '' || $s->get('oauth2_in_progress') !== true
            || $s->get('launch') !== null || $s->get('client_role') !== 'user') {
            throw new UnexpectedValueException();
        }
        $this->checkClient($s->get('client_id'), $s->get('redirect_uri'), $s->get('scopes'));
        return hash('sha256', json_encode([$serial, $s->get('csrf'), $s->get('scopes')], JSON_THROW_ON_ERROR));
    }

    private function fallbackOrDeny(array $pending): Response
    {
        if ($this->google->mfa->googleOnly()) {
            return $this->deny('Recent Google multi-factor sign-in is required. Sign in to Google again, then restart from your assigned desktop.');
        }
        unset($pending['google_mfa_until']);
        $pending['step'] = 'totp';
        $this->advance($pending);
        return self::redirect($this->issuer . self::MFA);
    }

    private function advance(array $pending): void
    {
        $this->google->check($pending, self::now());
        if (!$this->session->migrate(true)) {
            throw new UnexpectedValueException();
        }
        CsrfUtils::setupCsrfKey($this->session);
        $this->session->set(self::KEY, $pending);
    }

    private function confirmation(): Response
    {
        $csrf = htmlspecialchars(CsrfUtils::collectCsrfToken($this->session, self::KEY), ENT_QUOTES, 'UTF-8');
        $action = htmlspecialchars($this->issuer . DesktopGoogle::CONFIRM, ENT_QUOTES, 'UTF-8');
        return new Response(<<<HTML
            <!doctype html><html lang="en"><meta charset="utf-8">
            <meta name="viewport" content="width=device-width,initial-scale=1">
            <title>Confirm your Google account · OpenEMR</title>
            <style>
            body{margin:0;background:#f4f7fa;color:#17334a;font:1rem/1.5 system-ui,sans-serif}
            main{max-width:26rem;margin:12vh auto;padding:1.75rem;background:white;border-radius:1rem}
            h1{font-size:1.5rem;line-height:1.25}button{background:#0b5e82;color:white;border:0;border-radius:.5rem;
            padding:.85rem 1rem;font:inherit;font-weight:600;cursor:pointer}button:focus-visible{outline:3px solid #142d43;outline-offset:3px}
            </style><main><strong>OpenEMR</strong><h1>Confirm your Google account</h1>
            <p>Use the same Google Workspace account you used to open your desktop.
            You’ll review OpenEMR permissions next.</p>
            <form method="post" action="$action"><input type="hidden" name="csrf_token_form" value="$csrf">
            <button type="submit">Continue with Google</button></form></main></html>
            HTML, 200, self::headers() + [
                'Content-Type' => 'text/html; charset=utf-8',
                'Content-Security-Policy' => "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'self' https://accounts.google.com; frame-ancestors 'none'",
            ]);
    }

    private function challenge(): Response
    {
        $csrf = htmlspecialchars(CsrfUtils::collectCsrfToken($this->session, self::KEY), ENT_QUOTES, 'UTF-8');
        return new Response(<<<HTML
            <!doctype html><html lang="en"><meta charset="utf-8">
            <meta name="viewport" content="width=device-width,initial-scale=1">
            <title>OpenEMR verification</title><main><h1>Verify your sign-in</h1>
            <form method="post"><label>OpenEMR authenticator code
            <input name="mfa_token" required inputmode="numeric" autocomplete="one-time-code" pattern="[0-9]{6}"></label>
            <input type="hidden" name="csrf_token_form" value="$csrf"><button>Continue</button></form></main></html>
            HTML, 200, self::headers() + ['Content-Security-Policy' => "default-src 'none'; form-action 'self'; frame-ancestors 'none'"]);
    }

    private function prepareConsent(HttpRestRequest $request, EventDispatcherInterface $dispatcher, bool $submit): void
    {
        $id = $this->binding['uuid'];
        $user = (new UserRepository((new ServerConfig())->getFhirUrl()))->getUserEntityByIdentifier($id);
        $claims = $user->getClaims();
        // This is the version-dependent seam. Expose identity only during these two
        // native calls. Never put an authenticated user in a pending login session.
        $dispatcher->addListener(KernelEvents::RESPONSE, function (ResponseEvent $event) use ($request, $submit): void {
            if ($event->getRequest() !== $request) {
                return;
            }
            $request->setSession($this->session);
            $response = $event->getResponse();
            $response->headers->add(self::headers());
            if (!$submit && $response->getStatusCode() === 200) {
                return;
            }
            try {
                if (!$submit || !$response->isRedirect()) {
                    throw new UnexpectedValueException();
                }
                $location = DesktopGoogle::response($this->binding['callback'], $response->headers->get('Location'));
                $event->setResponse(self::redirect($location));
            } catch (Throwable) {
                $event->setResponse($this->deny());
            }
        });
        $request->setSession(new ConsentSession($this->session, $id, $claims));
    }

    private static function now(): int
    {
        return ServiceContainer::getClock()->now()->getTimestamp();
    }

    private static function headers(): array
    {
        return ['Cache-Control' => 'no-store', 'Referrer-Policy' => 'no-referrer'];
    }

    private static function redirect(string $url): Response
    {
        return new Response('', 303, self::headers() + ['Location' => $url]);
    }

    private function deny(string $message = 'Workspace sign-in refused. Restart from your assigned desktop.'): Response
    {
        $this->session->invalidate();
        EventAuditLogger::getInstance()->newEvent('api', '', '', 0, 'Workspace sign-in refused');
        return new Response($message, 403, self::headers() + ['Content-Type' => 'text/plain; charset=utf-8']);
    }
}
