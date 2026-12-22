<?php

declare(strict_types=1);

// Test on a disposable installation in the retained clinic layout only.
$base = getcwd();
if (PHP_SAPI !== 'cli' || getenv('LAB') !== $base || !is_file('retained-drill')
    || !is_file('isolated-lab') || !is_file('retained-clinic') || !is_file('clinic-ready')
    || is_file('transport.php') || is_file('pair-lab') || is_file('mounted')
    || !preg_match('~^/(private/)?tmp/dod-sso\.[a-zA-Z0-9]{8}$~D', $base)
    || ini_get('mysqli.default_socket') !== "$base/mysql.sock"
    || ini_get('pdo_mysql.default_socket') !== "$base/mysql.sock") {
    exit(1);
}
$folder = "$base/registrations/3422";
$assignment = json_decode(file_get_contents("$folder/assigned-desktop"), true, 8, JSON_THROW_ON_ERROR);
$root = "$base/openemr";
$_SERVER['DOCUMENT_ROOT'] = $root;
$_SERVER['SCRIPT_FILENAME'] = "$root/oauth2/authorize.php";
$_SERVER['SCRIPT_NAME'] = '/oauth2/authorize.php';
$_SERVER['REMOTE_ADDR'] = '127.0.0.1';
$_SERVER['HTTP_HOST'] = 'clinic.example.invalid';
$_SERVER['REQUEST_URI'] = '/oauth2/authorize.php/default/authorize';
$_SERVER['HTTPS'] = 'on';
$_SERVER['REQUEST_METHOD'] = 'GET';
$_GET['site'] = 'default';
$ignoreAuth = true;
$sessionAllowWrite = true;
require "$root/interface/globals.php";
if (sqlQueryNoLog("SELECT DATABASE() AS db")['db'] !== 'workslab'
    || (int)sqlQueryNoLog('SELECT COUNT(*) AS n FROM patient_data')['n'] !== 0
    || (int)sqlQueryNoLog('SELECT COUNT(*) AS n FROM oauth_clients WHERE is_enabled=1')['n'] !== 1
    || file_exists("$folder/fixture.json")) {
    exit(1);
}
require __DIR__ . '/pair-fixtures.php';
$staff = clinician('labsecond', 'two@example.invalid');
$client = $assignment['client'];
$callback = $assignment['callback'];
$secret = secondClient($client, $callback, trim(file_get_contents('scopes')));
$record = array_intersect_key($staff, array_flip(['staffEmail', 'uuid'])) + compact('client', 'callback', 'secret');
file_put_contents("$folder/fixture.json", json_encode($record, JSON_THROW_ON_ERROR));
