<?php

declare(strict_types=1);

namespace OpenEMR\Modules\WorkspaceSso;

use Google\Client;
use GuzzleHttp\ClientInterface;
use OpenEMR\Common\Auth\OpenIDConnect\Entities\ClientEntity;
use Psr\Clock\ClockInterface;
use UnexpectedValueException;

/** Opt-in, per-client staff policy. A login hint is never proof of identity. */
final class DesktopGoogle
{
    public const START = '/workspace-authorize';
    public const CALLBACK = '/workspace-return';
    public const CONFIRM = '/workspace-confirm';
    public readonly GoogleMfa $mfa;

    /** Keep the ordinary OpenEMR client unchanged. Pin the optional desk client to its project. */
    public static function audience(string $ordinary, string|false $desktop): string
    {
        if ($desktop === false) {
            return $ordinary;
        }
        $pattern = '/^([0-9]+)-[a-z0-9]+\.apps\.googleusercontent\.com$/D';
        if (!preg_match($pattern, $ordinary, $main) || !preg_match($pattern, $desktop, $pilot)
            || $main[1] !== $pilot[1] || $ordinary === $desktop) {
            throw new UnexpectedValueException();
        }
        return $desktop;
    }

    public function __construct(
        private readonly string $audience,
        #[\SensitiveParameter] private readonly string $secret,
        private readonly string $issuer,
        private readonly string $client,
        private readonly array $binding,
        private readonly ?ClientInterface $transport = null,
    ) {
        $this->mfa = new GoogleMfa($binding);
        foreach (['callback', 'google_id', 'email', 'staff_email', 'hd', 'uuid'] as $key) {
            if (!is_string($binding[$key] ?? null) || $binding[$key] === '') {
                throw new UnexpectedValueException();
            }
        }
        if ($audience === '' || $secret === '' || $client === ''
            || !filter_var($issuer, FILTER_VALIDATE_URL) || !str_starts_with($issuer, 'https://')
            || !str_ends_with($issuer, '/oauth2/default')
            || !self::validCallback($binding['callback'])
            || !preg_match('/^[0-9]{1,40}$/D', $binding['google_id'])
            || !filter_var($binding['email'], FILTER_VALIDATE_EMAIL)
            || !filter_var($binding['staff_email'], FILTER_VALIDATE_EMAIL)
            || !filter_var($binding['hd'], FILTER_VALIDATE_DOMAIN, FILTER_FLAG_HOSTNAME)
            || !is_int($binding['staff_id'] ?? null) || $binding['staff_id'] < 1
            || !preg_match('/^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$/D', $binding['uuid'])) {
            throw new UnexpectedValueException();
        }
    }

    // The administrator binding and the client's single registered redirect
    // must also match byte for byte in accepts(), including the optional port.
    private static function validCallback(string $url): bool
    {
        if (!preg_match('~^https://([a-z0-9.-]+\.[a-z]{2,63})(?::([1-9][0-9]{0,4}))?/workspace/callback$~D', $url, $parts)) {
            return false;
        }
        return filter_var($parts[1], FILTER_VALIDATE_DOMAIN, FILTER_FLAG_HOSTNAME) !== false
            && (!isset($parts[2]) || (int) $parts[2] <= 65535);
    }

    public function accepts(ClientEntity $client, string $redirect, array $scopes): bool
    {
        if ($client->shouldSkipEHRLaunchAuthorizationFlow() || !$client->isEnabled() || !$client->isConfidential() || $client->getClientRole() !== 'user'
            || $client->getIdentifier() !== $this->client || $redirect !== $this->binding['callback']
            || (array) $client->getRedirectUri() !== [$redirect]
            || $client->getGrantTypes() !== ['authorization_code']
            || !in_array('openid', $scopes, true) || !in_array('api:oemr', $scopes, true)
            || count($scopes) !== count(array_unique($scopes))
            || array_diff($scopes, $client->getScopes()) || array_diff($client->getScopes(), $scopes)) {
            return false;
        }
        foreach ($scopes as $scope) {
            if (!in_array($scope, ['openid', 'api:oemr', 'api:port', 'api:fhir'], true)
                && !preg_match('~^user/[A-Za-z0-9_-]+\.(read|write)$~D', $scope)) {
                return false;
            }
        }
        return true;
    }

    public static function response(string $callback, string $redirect): string
    {
        [$base, $query] = array_pad(explode('?', $redirect, 2), 2, '');
        if ($base !== $callback || $query === '' || str_contains($query, '#') || preg_match('/[\x00-\x20\x7f]/', $query) || strlen($query) > 24576) {
            throw new UnexpectedValueException();
        }
        return $base . '#' . $query;
    }

    private function google(): Client
    {
        $google = new Client([
            'client_id' => $this->audience, 'client_secret' => $this->secret,
            'redirect_uri' => $this->issuer . self::CALLBACK,
        ]);
        if ($this->transport !== null) {
            $google->setHttpClient($this->transport);
        }
        return $google;
    }

    public function begin(int $now, bool $interactive = false): array
    {
        $google = $this->google();
        if (!$interactive) {
            $google->setPrompt('none');
        }
        $google->setLoginHint($this->binding['google_id']);
        $google->setState($state = bin2hex(random_bytes(32)));
        $nonce = bin2hex(random_bytes(32));
        $verifier = $google->getOAuth2Service()->generateCodeVerifier();
        $params = ['nonce' => $nonce];
        if ($this->mfa->mode !== 'off') {
            $params['claims'] = GoogleMfa::request();
        }
        $url = $google->createAuthUrl(['openid', 'email'], $params);
        return [$url, compact('state', 'nonce', 'verifier', 'interactive') + [
            'expires' => $now + 180, 'client' => $this->client, 'binding' => $this->binding,
            'issuer' => $this->issuer, 'audience' => $this->audience,
        ]];
    }

    public function canConfirm(array $pending, string $state, string $error): bool
    {
        return ($pending['interactive'] ?? null) === false
            && !empty($pending['state']) && hash_equals($pending['state'], $state)
            && in_array($error, [
                'login_required', 'consent_required', 'interaction_required', 'account_selection_required',
            ], true);
    }

    public function check(array $pending, int $now): void
    {
        if ($pending['expires'] <= $now || $pending['binding'] !== $this->binding
            || $pending['client'] !== $this->client || $pending['issuer'] !== $this->issuer
            || $pending['audience'] !== $this->audience) {
            throw new UnexpectedValueException();
        }
    }

    /** Return only an MFA deadline and audit classification, never the Google token. */
    public function finish(array $pending, string $state, #[\SensitiveParameter] string $code, ClockInterface $clock): array
    {
        $this->check($pending, $clock->now()->getTimestamp());
        if (empty($pending['state']) || !hash_equals($pending['state'], $state)
            || $code === '' || strlen($code) > 4096) {
            throw new UnexpectedValueException();
        }
        $google = $this->google();
        $result = $google->fetchAccessTokenWithAuthCode($code, $pending['verifier']);
        if (empty($result['id_token']) || isset($result['error'])) {
            throw new UnexpectedValueException();
        }
        $claims = $google->verifyIdToken($result['id_token']);
        if (!is_array($claims)) {
            throw new UnexpectedValueException();
        }
        // The ID token may have been issued after this HTTP request began.
        $now = $clock->now()->getTimestamp();
        $this->checkClaims($pending, $claims, $now);
        return $this->mfa->decide($claims, $now);
    }

    /** Accept only the result of Google Client's signature verification. */
    private function checkClaims(array $pending, #[\SensitiveParameter] array $claims, int $now): void
    {
        $this->check($pending, $now);
        if (!in_array($claims['iss'] ?? null, ['https://accounts.google.com', 'accounts.google.com'], true)
            || ($claims['aud'] ?? null) !== $this->audience
            || (isset($claims['azp']) && $claims['azp'] !== $this->audience)
            || ($claims['email_verified'] ?? false) !== true || ($claims['hd'] ?? null) !== $this->binding['hd']
            || ($claims['email'] ?? null) !== $this->binding['email']
            || ($claims['sub'] ?? null) !== $this->binding['google_id']
            || !is_int($claims['exp'] ?? null) || $claims['exp'] <= $now
            || empty($pending['nonce']) || !hash_equals($pending['nonce'], $claims['nonce'] ?? '')) {
            throw new UnexpectedValueException();
        }
    }
}
