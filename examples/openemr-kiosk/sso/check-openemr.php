<?php

declare(strict_types=1);

use OpenEMR\Common\Auth\DesktopGoogle;
use OpenEMR\Common\Auth\OpenIDConnect\Entities\ClientEntity;
use Twig\Environment;
use Twig\Loader\ArrayLoader;
use Twig\TwigFilter;

$root = $argv[1] ?? '';
require ($argv[2] ?? $root . '/vendor/autoload.php');
require_once $root . '/src/Common/Auth/DesktopGoogle.php';
require_once $root . '/src/Common/Auth/OpenIDConnect/Entities/ClientEntity.php';

$count = 0;
function check(bool $ok, string $name): void
{
    global $count;
    ++$count;
    if (!$ok) {
        throw new RuntimeException($name);
    }
}

function deny(callable $attempt, string $name): void
{
    try {
        $attempt();
    } catch (UnexpectedValueException) {
        check(true, $name);
        return;
    }
    check(false, $name);
}

$binding = [
    'google_id' => '123456789', 'email' => 'demo@example.invalid',
    'staff_email' => 'demo@alias.invalid', 'hd' => 'example.invalid', 'staff_id' => 12,
    'uuid' => 'b04bef14-0627-42dc-826b-f2bb60e6403c',
    'callback' => 'https://desk.example.invalid/workspace/callback',
];
$issuer = 'https://clinic.invalid/openemr/oauth2/default';
$redirect = $binding['callback'];
$large = 'code=' . str_repeat('a', 8500) . '&state=state';
check(DesktopGoogle::response($redirect, "$redirect?$large") === "$redirect#$large", 'fragment mode');
deny(fn() => DesktopGoogle::response($redirect, "https://other.invalid/?$large"), 'wrong callback');
$policy = new DesktopGoogle('demo-google', 'never-forward', $issuer, 'web', $binding);
[$url, $pending] = $policy->begin(100);
parse_str(parse_url($url, PHP_URL_QUERY), $query);
check(parse_url($url, PHP_URL_HOST) === 'accounts.google.com', 'Google authorization host');
check(!str_contains($url, 'never-forward') && !str_contains($url, $pending['verifier']), 'browser URL');
foreach ([
    'state' => $pending['state'], 'nonce' => $pending['nonce'], 'prompt' => 'none',
    'client_id' => 'demo-google', 'redirect_uri' => $issuer . '/workspace-return',
    'code_challenge_method' => 'S256', 'login_hint' => $binding['google_id'],
    'code_challenge' => rtrim(strtr(base64_encode(hash('sha256', $pending['verifier'], true)), '+/', '-_'), '='),
] as $field => $expected) {
    check($query[$field] === $expected, $field);
}
deny(fn() => $policy->finish($pending, 'wrong', 'test', 101), 'wrong OAuth state');
deny(fn() => $policy->finish($pending, $pending['state'], '', 101), 'missing OAuth code');
deny(fn() => $policy->check($pending, 280), 'expired login');
$claims = ['iss' => 'https://accounts.google.com', 'sub' => $binding['google_id'],
    'email' => $binding['email'], 'email_verified' => true, 'hd' => $binding['hd'],
    'nonce' => $pending['nonce'], 'aud' => 'demo-google', 'exp' => 270];
$policy->checkClaims($pending, $claims, 101);
foreach (['sub' => '123456788', 'email' => $binding['staff_email'], 'hd' => 'alias.invalid',
          'email_verified' => 1, 'aud' => 'other', 'iss' => 'other', 'nonce' => 'other',
          'azp' => 'other', 'exp' => 101] as $key => $bad) {
    deny(fn() => $policy->checkClaims($pending, [$key => $bad] + $claims, 101), $key);
}
$other = new DesktopGoogle('demo-google', 'never-forward', $issuer, 'web', ['staff_id' => 13] + $binding);
deny(fn() => $other->check($pending, 101), 'reassigned staff');
$client = new ClientEntity();
$client->setIdentifier('web');
$client->setIsEnabled(true);
$client->setIsConfidential(true);
$client->setClientRole('user');
$client->setRedirectUri($binding['callback']);
$client->setGrantTypes(['authorization_code']);
$client->setScopes(['openid', 'api:oemr', 'user/Patient.read']);
check($policy->accepts($client, $binding['callback'], $client->getScopes()), 'dedicated registration');
foreach (['setIsEnabled' => false, 'setIsConfidential' => false, 'setClientRole' => 'patient',
          'setIdentifier' => 'other', 'setGrantTypes' => ['authorization_code', 'password'],
          'setRedirectUri' => [$binding['callback'], 'https://other.invalid']] as $method => $value) {
    $bad = clone $client;
    $bad->$method($value);
    check(!$policy->accepts($bad, $binding['callback'], $client->getScopes()), $method);
}
foreach (['offline_access', 'patient/Patient.read', 'system/Patient.read', 'user/*.read'] as $extra) {
    $bad = clone $client;
    $bad->setScopes([...$client->getScopes(), $extra]);
    check(!$policy->accepts($bad, $binding['callback'], $bad->getScopes()), $extra);
}
$twig = new Environment(new ArrayLoader([
    'oauth2/oauth2-base.html.twig' => '{% block content %}{% endblock %}',
    'login' => file_get_contents($root . '/templates/oauth2/oauth2-login.html.twig'),
]));
foreach (['attr', 'xlt', 'xla', 'text'] as $filter) {
    $twig->addFilter(new TwigFilter($filter, fn($value) => $value));
}
foreach ([true, false] as $desktop) {
    $html = $twig->render('login', compact('desktop') + [
        'mfaRequired' => true, 'isTOTP' => true, 'csrfToken' => 'fixture', 'user' => [], 'appId' => '',
    ]);
    check(str_contains($html, 'name="mfa_token"') && str_contains($html, 'value="fixture"'), 'MFA and CSRF');
    foreach (['username', 'password', 'persist_login'] as $name) {
        check(str_contains($html, 'name="' . $name . '"') !== $desktop, $name);
    }
}
echo $count . " offline policy and template checks passed\n";
