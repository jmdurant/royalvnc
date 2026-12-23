<?php

declare(strict_types=1);

use OpenEMR\Common\Acl\AclExtended;
use OpenEMR\Common\Auth\AuthUtils;
use OpenEMR\Modules\WorkspaceSso\StaffDirectory;

$base = getcwd();
if (PHP_SAPI !== 'cli' || getenv('LAB') !== $base || !is_file('pair-lab')
    || !is_file('isolated-lab') || !is_file('mounted') || !is_file('transport.php')
    || is_file('assigned-desktop') || is_file('retained-clinic') || file_exists('pair.json')
    || ini_get('mysqli.default_socket') !== "$base/mysql.sock"
    || ini_get('pdo_mysql.default_socket') !== "$base/mysql.sock") {
    exit(1);
}
$first = json_decode(file_get_contents('fixture.json'), true, 8, JSON_THROW_ON_ERROR);
$scopes = trim(file_get_contents('scopes'));
if ($first['client'] !== 'workspace-test' || $scopes !== 'openid api:oemr api:port api:fhir user/Patient.read') {
    exit(1);
}
$root = "$base/openemr";
$_SERVER['DOCUMENT_ROOT'] = $root;
$_SERVER['SCRIPT_FILENAME'] = "$root/oauth2/authorize.php";
$_SERVER['SCRIPT_NAME'] = '/oauth2/authorize.php';
$_SERVER['REMOTE_ADDR'] = '127.0.0.1';
$_SERVER['HTTP_HOST'] = 'clinic.invalid';
$_SERVER['REQUEST_URI'] = '/oauth2/authorize.php/default/authorize';
$_SERVER['HTTPS'] = 'on';
$_SERVER['REQUEST_METHOD'] = 'GET';
$_GET['site'] = 'default';
$ignoreAuth = true;
$sessionAllowWrite = true;
require "$root/interface/globals.php";
if (sqlQueryNoLog("SELECT DATABASE() AS db")['db'] !== 'workslab'
    || (int) sqlQueryNoLog('SELECT COUNT(*) AS n FROM patient_data')['n'] !== 0
    || sqlQueryNoLog("SELECT username FROM users WHERE id=1")['username'] !== 'labclinician') {
    exit(1);
}
// Initialize stock OpenEMR's lazy login globals once before concurrent logins.
new AuthUtils('api');
// Preserve the installer account and its administrator ACL. Neither
// employee may inherit the installer's login or permissions.
$client = 'workspace-secondary';
$callback = 'https://second.example.invalid/workspace/callback';
sqlStatementNoLog("UPDATE oauth_clients SET is_enabled=0 WHERE client_id='ordinary-test'");
require __DIR__ . '/pair-fixtures.php';
$primary = clinician('labfirst', 'first@alias.invalid');
$secondary = clinician('labsecond', 'second@alias.invalid');
// The retained clinical account is never touched. Only the disposable
// installer's account is temporarily linked for the directory exercise.
require_once "$root/interface/modules/custom_modules/oe-module-workspace-sso/src/StaffDirectory.php";
$original = sqlQueryNoLog("SELECT google_signin_email,authorized FROM users WHERE id=1");
// As in SimClinic's QA reviewer fixture, administrative and clinical privileges differ.
sqlStatementNoLog("UPDATE users SET authorized=0,google_signin_email=? WHERE id=1", ['operator@example.invalid']);
try {
    $linked = array_column(StaffDirectory::linked(), null, 'email');
    if (count($linked) !== 3 || $linked['operator@example.invalid']['groups'] !== ['Administrators']
        || $linked[$primary['staffEmail']]['groups'] !== ['Clinicians']
        || $linked[$secondary['staffEmail']]['groups'] !== ['Clinicians']
        || $linked['operator@example.invalid']['authorized']
        || !$linked[$primary['staffEmail']]['authorized']
        || $linked[$primary['staffEmail']]['uuid'] !== $primary['uuid']) {
        throw new RuntimeException('Unexpected OpenEMR groups');
    }
    file_put_contents("$base/staff-review.json", json_encode(array_values($linked), JSON_THROW_ON_ERROR));
    sqlStatementNoLog("UPDATE users SET active=0 WHERE id=1");
    if (count(StaffDirectory::linked()) !== 2) {
        throw new RuntimeException('Inactive operator listed');
    }
    sqlStatementNoLog("UPDATE users SET active=1 WHERE id=1");
    AclExtended::addUserAros('labclinician', ['Clinicians']);
    if (array_column(StaffDirectory::linked(), 'groups', 'email')['operator@example.invalid'] !== ['Administrators', 'Clinicians']) {
        throw new RuntimeException('Multiple group memberships missing');
    }
} finally {
    AclExtended::setUserAro(['Administrators'], 'labclinician', 'Lab', '', 'Clinician');
    sqlStatementNoLog("UPDATE users SET active=1, authorized=?,google_signin_email=? WHERE id=1",
        [$original['authorized'], $original['google_signin_email']]);
}
echo "PASS administrator, clinician, multiple groups and inactive exclusion\n";
$primary['callback'] = $first['callback'];
$primary['client'] = $first['client'];
$primary['secret'] = $first['secret'];
if (is_file('credentialing-lab')) {
    // Only this disposable client's identity changes. Keep the installer separate.
    assignAdministrator($secondary);
    $linked = array_column(StaffDirectory::linked(), null, 'email');
    if ($linked[$secondary['staffEmail']]['groups'] !== ['Administrators']
        || $linked[$secondary['staffEmail']]['authorized']
        || (int) sqlQueryNoLog("SELECT COUNT(*) AS n FROM provider_onboarding_status")['n'] !== 0) {
        throw new RuntimeException('Expected a dedicated administrator and an empty queue');
    }
    // Snapshot only the two actual assignments after the directory exclusions above.
    file_put_contents("$base/staff-review.json", json_encode(array_values($linked), JSON_THROW_ON_ERROR));
    $scopes = 'openid api:oemr api:port api:fhir user/LicenseVerification.read user/ProviderOnboarding.read';
}
$secret = secondClient($client, $callback, $scopes);
$second = $secondary + compact('client','callback','secret');
file_put_contents("$base/pair.json", json_encode([$first['client']=>$primary,$client=>$second], JSON_THROW_ON_ERROR));
if (is_file('credentialing-lab')) { echo "PASS clinician and non-provider administrator with separate clients\n"; exit; }
echo "PASS two synthetic clinicians and two dedicated registrations on one empty clinic\n";
