<?php

declare(strict_types=1);

// Only the offline synthetic clinic and the isolated replay use this command.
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
$input = json_decode(stream_get_contents(STDIN), true, 8, JSON_THROW_ON_ERROR);
$limit = 'openid api:oemr api:port api:fhir user/Patient.read';
$before = $input['before'];
$after = $input['after'];
$current = trim(file_get_contents('scopes'));
$full = is_file('retained-clinic') ? trim(file_get_contents('previous-provider-scopes')) : $current;
if (!in_array([$before, $after], [[$full, $limit], [$limit, $full]], true)
    || !in_array($current, [$before, $after], true)
    || $full === $limit || array_diff(explode(' ', $limit), explode(' ', $full))
    || in_array('offline_access', explode(' ', $full), true)) {
    exit(1);
}
if (is_file('retained-clinic')) {
    $settings = json_decode(file_get_contents('assigned-desktop'), true, 8, JSON_THROW_ON_ERROR);
    if (!is_file('clinic-ready') || $settings['callback'] !== $fixture['callback']
        || ($fixture['client'] ?? $settings['client']) !== $settings['client']) {
        exit(1);
    }
} elseif (!is_file('mounted') || is_file('assigned-desktop')) {
    exit(1);
}
$id = $settings['client'] ?? $fixture['client'];
if ($id !== $input['client'] || !$id) {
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
    || (int) sqlQueryNoLog('SELECT COUNT(*) AS n FROM patient_data')['n'] !== 0
    || (int) sqlQueryNoLog('SELECT COUNT(*) AS n FROM users WHERE uuid=? AND active=1',
        [UuidRegistry::uuidToBytes($fixture['uuid'])])['n'] !== 1) {
    exit(1);
}
$repo = new ClientRepository();
$row = $repo->getRawClientRow($id);
if (!$row || $row['redirect_uri'] !== $fixture['callback'] || $row['client_role'] !== 'user'
    || (int) $row['is_enabled'] !== 1 || (int) $row['is_confidential'] !== 1
    || $row['grant_types'] !== 'authorization_code' || $row['scope'] !== $before) {
    exit(1);
}
$client = $repo->getClientEntity($id);
if (!$client || !$repo->saveScopes($client, explode(' ', $before), explode(' ', $after), true)
    || $repo->getRawClientRow($id)['scope'] !== $after) {
    exit(1);
}
foreach (['api_token', 'api_refresh_token'] as $table) {
    if ((int) sqlQueryNoLog("SELECT COUNT(*) AS n FROM $table WHERE client_id=? AND revoked=0", [$id])['n'] !== 0) {
        exit(1);
    }
}
echo "UPDATED\n";
