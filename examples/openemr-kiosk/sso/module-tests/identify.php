<?php
declare(strict_types=1);

// First-time account selection and consent for the isolated Google lab only.
// Never install under the web root. No session, staff grant or token output.
use Google\Client;
use OpenEMR\Modules\WorkspaceSso\GoogleMfa;

if (PHP_SAPI !== 'cli' || getenv('LAB') !== getcwd() || !is_file('isolated-lab')
    || !is_file('loop.key') || !is_file('fixture.json')) {
    exit(1);
}
require 'openemr/vendor/autoload.php';
require 'openemr/interface/modules/custom_modules/oe-module-workspace-sso/src/GoogleMfa.php';
try {
    $data = json_decode(stream_get_contents(STDIN), true, 8, JSON_THROW_ON_ERROR);
    if (!preg_match('~^https://localhost:[1-9][0-9]{3,4}/oauth2/default/workspace-return$~D', $data['redirect_uri'])) {
        exit(1);
    }
    $google = new Client([
        'client_id' => $data['client_id'], 'client_secret' => $data['client_secret'],
        'redirect_uri' => $data['redirect_uri'],
    ]);
    if (!isset($data['code'])) {
        $google->setLoginHint($data['email']);
        $google->setState($data['state']);
        $verifier = $google->getOAuth2Service()->generateCodeVerifier();
        $url = $google->createAuthUrl(['openid', 'email'], [
            'nonce' => $data['nonce'], 'claims' => GoogleMfa::request(),
        ]);
        echo json_encode(compact('url', 'verifier'), JSON_THROW_ON_ERROR);
        exit;
    }
    $result = $google->fetchAccessTokenWithAuthCode($data['code'], $data['verifier']);
    if (empty($result['id_token']) || isset($result['error'])) {
        exit(2);
    }
    $claims = $google->verifyIdToken($result['id_token']);
    $now = time();
    if (!is_array($claims) || !in_array($claims['iss'] ?? '', ['https://accounts.google.com','accounts.google.com'], true)
        || ($claims['aud'] ?? null) !== $data['client_id']
        || ($claims['azp'] ?? $data['client_id']) !== $data['client_id']
        || !hash_equals($data['nonce'], $claims['nonce'] ?? '')
        || ($claims['email_verified'] ?? false) !== true || ($claims['email'] ?? null) !== $data['email']
        || !is_string($claims['sub'] ?? null) || !preg_match('/^[0-9]{1,40}$/D', $claims['sub'])
        || !is_string($claims['hd'] ?? null) || !filter_var($claims['hd'], FILTER_VALIDATE_DOMAIN, FILTER_FLAG_HOSTNAME)
        || !is_int($claims['iat'] ?? null) || $claims['iat'] > $now || $claims['iat'] < $data['start'] - 30
        || !is_int($claims['exp'] ?? null) || $claims['exp'] <= $now) {
        exit(3);
    }
    [, $decision] = (new GoogleMfa(['google_mfa' => 'observe']))->decide($claims, $now);
    echo json_encode(['google_id'=>$claims['sub'], 'hd'=>$claims['hd'], 'decision'=>$decision], JSON_THROW_ON_ERROR);
} catch (Throwable) {
    exit(4);
}
