<?php

declare(strict_types=1);

// CLI only. Run against the private synthetic database, outside the web root.
use OpenEMR\Common\Auth\OpenIDConnect\Repositories\ClientRepository;
use OpenEMR\Common\Uuid\UuidRegistry;

$base = getcwd();
if (PHP_SAPI !== 'cli' || getenv('LAB') !== $base || !is_file('isolated-lab')
    || !is_file('clinic-ready') || !is_file('retained-clinic')
    || ini_get('mysqli.default_socket') !== "$base/mysql.sock") {
    exit(1);
}
$settings = json_decode(file_get_contents('assigned-desktop'), true, 8, JSON_THROW_ON_ERROR);
$fixture = json_decode(file_get_contents('fixture.json'), true, 8, JSON_THROW_ON_ERROR);
$root = "$base/openemr";
$_SERVER['DOCUMENT_ROOT'] = $root;
$_SERVER['SCRIPT_FILENAME'] = "$root/oauth2/authorize.php";
$_SERVER['SCRIPT_NAME'] = '/oauth2/authorize.php';
$_SERVER['REMOTE_ADDR'] = '127.0.0.1';
$_SERVER['HTTP_HOST'] = substr($settings['clinic'], strlen('https://'));
$_SERVER['REQUEST_URI'] = '/oauth2/authorize.php/default/authorize';
$_SERVER['HTTPS'] = 'on';
$_SERVER['REQUEST_METHOD'] = 'GET';
$_GET['site'] = 'default';
$ignoreAuth = true;
$sessionAllowWrite = true;
require "$root/interface/globals.php";
if (sqlQueryNoLog("SELECT DATABASE() AS db")['db'] !== 'workslab') {
    exit(1);
}
$repo = new ClientRepository();
$client = $repo->getRawClientRow($settings['client']);
$user = sqlQueryNoLog("SELECT uuid,google_signin_email FROM users WHERE username='labclinician' AND active=1");
$checks = [
    'empty clinic' => (int) sqlQueryNoLog("SELECT COUNT(*) AS n FROM patient_data")['n'] === 0,
    'SSO module enabled' => (int) sqlQueryNoLog("SELECT mod_active FROM modules WHERE mod_directory='oe-module-workspace-sso'")['mod_active'] === 1,
    'clinic origin' => sqlQueryNoLog("SELECT gl_value FROM globals WHERE gl_name='site_addr_oath'")['gl_value'] === $settings['clinic'],
    'staff mapping' => $fixture['staffEmail'] === $user['google_signin_email']
        && $fixture['uuid'] === UuidRegistry::uuidToString($user['uuid']),
    'assigned client' => $client && $client['client_role'] === 'user' && (int) $client['is_enabled'] === 1
        && (int) $client['skip_ehr_launch_authorization_flow'] === 0 && (int) $client['is_confidential'] === 1
        && $client['grant_types'] === 'authorization_code'
        && (int) sqlQueryNoLog("SELECT COUNT(*) AS n FROM oauth_clients WHERE is_enabled=1")['n'] === 1,
    'registered callback' => $client && $client['redirect_uri'] === $settings['callback'] && $fixture['callback'] === $settings['callback'],
    'client secret' => $client && $repo->validateClient($settings['client'], $fixture['secret'], 'authorization_code'),
];
$expected = explode(' ', trim(file_get_contents("$base/scopes")));
$actual = explode(' ', $client['scope'] ?? '');
sort($expected);
sort($actual);
$checks['provider scopes'] = $actual === $expected && !in_array('offline_access', $actual, true);
foreach ($checks as $name => $ok) {
    echo ($ok ? 'PASS ' : 'FAIL ') . "$name\n";
}
exit(in_array(false, $checks, true) ? 1 : 0);
