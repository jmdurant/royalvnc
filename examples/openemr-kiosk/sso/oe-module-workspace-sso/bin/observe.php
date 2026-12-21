<?php

declare(strict_types=1);

use Google\Client;
use OpenEMR\BC\ServiceContainer;
use OpenEMR\Modules\WorkspaceSso\GoogleMfa;

if (PHP_SAPI !== 'cli' || getenv('OPENEMR_WORKSPACE_SSO') !== 'observe') {
    exit(1);
}

// This one-shot process accepts no grants, client secrets or staff mappings.
// Its only input from the browser is an ID token delivered by the local helper.
ini_set('display_errors', '0');
ini_set('zend.exception_ignore_args', '1');
try {
    $_GET['site'] = 'default';
    $ignoreAuth = true;
    $sessionAllowWrite = true;
    $globals = require dirname(__DIR__, 5) . '/interface/globals.php';
    $main = $globals->getString('google_signin_client_id');
    $audience = $argv[1] ?? '';
    $email = $argv[2] ?? '';
    if (!$globals->getBoolean('google_signin_enabled') || !class_exists(GoogleMfa::class)
        || !preg_match('/^([0-9]+)-[a-z0-9]+\.apps\.googleusercontent\.com$/D', $main, $project)
        || !preg_match('/^[0-9]+-[a-z0-9]+\.apps\.googleusercontent\.com$/D', $audience)
        || !str_starts_with($audience, $project[1] . '-') || $audience === $main
        || !filter_var($email, FILTER_VALIDATE_EMAIL)) {
        throw new UnexpectedValueException();
    }
    $state = bin2hex(random_bytes(32));
    $nonce = bin2hex(random_bytes(32));
    $start = ServiceContainer::getClock()->now()->getTimestamp();
    echo json_encode([
        'client_id' => $audience, 'response_type' => 'id_token', 'response_mode' => 'form_post',
        'redirect_uri' => 'http://localhost:18446/workspace-return',
        'scope' => 'openid email', 'login_hint' => $email, 'claims' => GoogleMfa::request(),
        'state' => $state, 'nonce' => $nonce,
    ], JSON_THROW_ON_ERROR), "\n";
    fflush(STDOUT);
    $input = json_decode((string) fgets(STDIN, 20000), true, 3, JSON_THROW_ON_ERROR);
    if (!hash_equals($state, $input['state'] ?? '') || !is_string($input['id_token'] ?? null)
        || strlen($input['id_token']) > 16384 || substr_count($input['id_token'], '.') !== 2) {
        throw new UnexpectedValueException();
    }
    $claims = (new Client(['client_id' => $audience]))->verifyIdToken($input['id_token']);
    $now = ServiceContainer::getClock()->now()->getTimestamp();
    if (!is_array($claims) || !in_array($claims['iss'] ?? '', ['accounts.google.com', 'https://accounts.google.com'], true)
        || ($claims['aud'] ?? null) !== $audience || ($claims['azp'] ?? $audience) !== $audience
        || !hash_equals($nonce, $claims['nonce'] ?? '') || ($claims['email_verified'] ?? false) !== true
        || ($claims['email'] ?? null) !== $email || empty($claims['hd']) || empty($claims['sub'])
        || !is_int($claims['iat'] ?? null) || $claims['iat'] < $start - 30 || $claims['iat'] > $now
        || !is_int($claims['exp'] ?? null) || $claims['exp'] <= $now || $now >= $start + 300) {
        throw new UnexpectedValueException();
    }
    [$until, $reason] = (new GoogleMfa(['google_mfa' => 'observe']))->decide($claims, $now);
    if ($until !== null) {
        throw new UnexpectedValueException();
    }
    echo json_encode([
        'verified' => true, 'amr_present' => array_key_exists('amr', $claims),
        'auth_time_present' => array_key_exists('auth_time', $claims),
        'observation' => $reason,
    ], JSON_THROW_ON_ERROR), "\n";
} catch (Throwable) {
    fwrite(STDERR, "Google observation refused. No OpenEMR access was requested.\n");
    exit(1);
}
