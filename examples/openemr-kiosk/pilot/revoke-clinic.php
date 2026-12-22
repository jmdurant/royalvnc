<?php

declare(strict_types=1);

// Private synthetic clinic only. The browser cannot select the user or client.
use OpenEMR\Common\Auth\AuthUtils;
use OpenEMR\Common\Auth\OpenIDConnect\Repositories\ClientRepository;
use OpenEMR\Common\Uuid\UuidRegistry;

$base = getcwd();
if (PHP_SAPI !== 'cli' || $argc !== 1 || getenv('LAB') !== $base
    || !is_file('isolated-lab') || !is_file('fixture.json')
    || ini_get('mysqli.default_socket') !== "$base/mysql.sock"
    || ini_get('pdo_mysql.default_socket') !== "$base/mysql.sock") {
    exit(1);
}
$fixture = json_decode(file_get_contents('fixture.json'), true, 8, JSON_THROW_ON_ERROR);
$expected = json_decode(stream_get_contents(STDIN), true, 8, JSON_THROW_ON_ERROR);
if (is_file('retained-clinic')) {
    if (is_file('pair-lab') || is_file('mounted') || is_file('transport.php')) {
        exit(1);
    }
    $settings = json_decode(file_get_contents('assigned-desktop'), true, 8, JSON_THROW_ON_ERROR);
    if (array_key_exists('vmid', $expected)) {
        $vmid = $expected['vmid'];
        if (!is_int($vmid) || $vmid < 100 || $vmid > 999999999) {
            exit(1);
        }
        $folder = "$base/registrations/$vmid";
        $other = json_decode(file_get_contents("$folder/assigned-desktop"), true, 8, JSON_THROW_ON_ERROR);
        $fixture = json_decode(file_get_contents("$folder/fixture.json"), true, 8, JSON_THROW_ON_ERROR);
        if ($other['clinic'] !== $settings['clinic'] || $other['client'] === $settings['client']
            || $fixture['client'] !== $other['client']) {
            exit(1);
        }
        $settings = $other;
    }
    // The first retained kit stores its client only in assigned-desktop.
    if (!array_key_exists('client', $fixture)) {
        $fixture['client'] = $settings['client'];
    }
    if (!is_file('clinic-ready') || $settings['client'] !== $fixture['client']
        || $settings['callback'] !== $fixture['callback']) {
        exit(1);
    }
}
if (is_file('pair-lab')) {
    // The pair is created only by the offline CGI harness. Never mix its
    // registrations with the commissioned pilot.
    if (is_file('retained-clinic') || is_file('assigned-desktop') || !is_file('mounted')) {
        exit(1);
    }
    $pairRecords = json_decode(file_get_contents('pair.json'), true, 8, JSON_THROW_ON_ERROR);
    $fixture = $pairRecords[$expected['client']] ?? null;
    if (!$fixture) {
        exit(1);
    }
}
if (!is_string($expected['client']) || $expected['client'] === ''
    || $expected['client'] !== $fixture['client'] || $expected['uuid'] !== $fixture['uuid']) {
    exit(1);
}
$root = "$base/openemr";
$_SERVER['DOCUMENT_ROOT'] = $root;
$_SERVER['SCRIPT_FILENAME'] = "$root/oauth2/authorize.php";
$_SERVER['SCRIPT_NAME'] = '/oauth2/authorize.php';
$_SERVER['REMOTE_ADDR'] = '127.0.0.1';
$_SERVER['HTTP_HOST'] = isset($settings) ? substr($settings['clinic'], strlen('https://')) : 'clinic.invalid';
$_SERVER['REQUEST_URI'] = '/oauth2/authorize.php/default/authorize';
$_SERVER['HTTPS'] = 'on';
$_SERVER['REQUEST_METHOD'] = 'GET';
$_GET['site'] = 'default';
$ignoreAuth = true;
$sessionAllowWrite = true;
require "$root/interface/globals.php";

if (sqlQueryNoLog("SELECT DATABASE() AS db")['db'] !== 'workslab'
    || (int) sqlQueryNoLog("SELECT COUNT(*) AS n FROM patient_data")['n'] !== 0) {
    exit(1);
}
// Revocation must also work after an employee was disabled or renamed.
$user = sqlQueryNoLog("SELECT uuid FROM users WHERE LOWER(HEX(uuid))=?", [str_replace('-', '', $fixture['uuid'])]);
$client = (new ClientRepository())->getRawClientRow($fixture['client']);
if (!$user || !$client || $client['redirect_uri'] !== $fixture['callback']
    || UuidRegistry::uuidToString($user['uuid']) !== $fixture['uuid']) {
    exit(1);
}
$pair = [$fixture['uuid'], $fixture['client']];
AuthUtils::revokeOAuthTokensForUserUuidAndClient(...$pair);
foreach (['api_token', 'api_refresh_token'] as $table) {
    $row = sqlQueryNoLog("SELECT COUNT(*) AS n FROM $table WHERE user_id=? AND client_id=? AND revoked=0", $pair);
    if (!$row || (int) $row['n'] !== 0) {
        exit(1);
    }
}
echo "CLEARED\n";
