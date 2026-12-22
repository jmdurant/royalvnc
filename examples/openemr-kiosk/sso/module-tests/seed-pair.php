<?php

declare(strict_types=1);

use OpenEMR\Common\Acl\AclExtended;
use OpenEMR\Common\Auth\AuthUtils;
use OpenEMR\Common\Auth\OpenIDConnect\Repositories\ClientRepository;
use OpenEMR\Common\Uuid\UuidRegistry;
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
function clinician(string $username, string $staffEmail): array
{
    sqlStatementNoLog("INSERT INTO users(username, fname, lname, active, authorized, google_signin_email)
        VALUES (?, 'Synthetic', 'Clinician', 1, 1, ?)", [$username, $staffEmail]);
    $staff_id = (int) sqlQueryNoLog("SELECT id FROM users WHERE username=?", [$username])['id'];
    if ($staff_id <= 1) {
        exit(1);
    }
    sqlStatementNoLog("INSERT INTO users_secure(id,username,password,last_update_password) VALUES(?,?,?,NOW())",
        [$staff_id, $username, password_hash(bin2hex(random_bytes(32)), PASSWORD_DEFAULT)]);
    sqlStatementNoLog("INSERT INTO `groups` (name,user)
        SELECT name, ? FROM `groups` WHERE user=?", [$username, 'labclinician']);
    UuidRegistry::createMissingUuidForRow('users', 'id', $staff_id);
    $uuid = UuidRegistry::uuidToString(sqlQueryNoLog("SELECT uuid FROM users WHERE id=?", [$staff_id])['uuid']);
    AclExtended::setUserAro(['Clinicians'], $username, 'Synthetic', '', 'Clinician');
    if (AclExtended::aclGetGroupTitles($username) !== ['Clinicians']) {
        throw new RuntimeException('Expected clinician-only ACL');
    }
    return compact('staff_id', 'username', 'staffEmail', 'uuid');
}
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
$repo = new ClientRepository();
$secret = $repo->generateClientSecret();
$repo->insertNewClient($client, [
    'client_secret'=>$secret, 'client_role'=>'user', 'client_name'=>'Second synthetic desk',
    'registration_access_token'=>null, 'registration_client_uri_path'=>null,
    'contacts'=>'lab@example.invalid', 'redirect_uris'=>[$callback],
    'grant_types'=>'authorization_code', 'scope'=>$scopes,
], 'default');
sqlStatementNoLog('UPDATE oauth_clients SET is_enabled=1 WHERE client_id=?', [$client]);
if (!$repo->validateClient($client, $secret, 'authorization_code')
    || (int) sqlQueryNoLog('SELECT COUNT(*) AS n FROM oauth_clients WHERE is_enabled=1')['n'] !== 2) {
    exit(1);
}
$second = $secondary + compact('client','callback','secret');
file_put_contents("$base/pair.json", json_encode([$first['client']=>$primary,$client=>$second], JSON_THROW_ON_ERROR));
echo "PASS two synthetic clinicians and two dedicated registrations on one empty clinic\n";
