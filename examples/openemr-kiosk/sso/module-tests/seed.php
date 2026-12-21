<?php
if (PHP_SAPI !== 'cli' || getenv('LAB') !== __DIR__
    || !is_file(__DIR__ . '/isolated-lab') || ini_get('mysqli.default_socket') !== __DIR__ . '/mysql.sock') {
    exit(1);
}
$root = __DIR__ . '/openemr';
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
use OpenEMR\Common\Auth\OpenIDConnect\Repositories\ClientRepository;
use OpenEMR\Common\Uuid\UuidRegistry;
use OpenEMR\BC\ServiceContainer;
$base = __DIR__;
if (sqlQueryNoLog("SELECT DATABASE() AS db")['db'] !== 'workslab'
    || sqlQueryNoLog("SELECT username FROM users WHERE id=1")['username'] !== 'labclinician') {
    throw new RuntimeException('Expected synthetic database');
}
$client = 'workspace-test';
$callback = 'https://desk.example.invalid/workspace/callback';
$staffEmail = 'demo@alias.invalid';
$retained = is_file("$base/retained-clinic");
if ($retained && (!is_file("$base/assigned-desktop") || file_exists("$base/fixture.json"))) {
    throw new RuntimeException('Expected a fresh retained clinic');
}
if (is_file("$base/assigned-desktop")) {
    $settings = json_decode(file_get_contents("$base/assigned-desktop"), true, 8, JSON_THROW_ON_ERROR);
    $callback = $settings['callback'];
    $client = $settings['client'];
    sqlStatementNoLog("UPDATE globals SET gl_value=? WHERE gl_name='site_addr_oath'", [$settings['clinic']]);
    $staffEmail = getenv('DOD_LAB_EMAIL');
    if (!is_string($staffEmail) || !filter_var($staffEmail, FILTER_VALIDATE_EMAIL)) {
        throw new RuntimeException('Expected an assigned test identity');
    }
    sqlStatementNoLog("UPDATE users SET google_signin_email=? WHERE id=1 AND username='labclinician'", [$staffEmail]);
}
// The Practitioner service filters out users without an NPI. This is a lab-only dummy value.
sqlStatementNoLog("UPDATE users SET fname='Lab', lname='Clinician', npi='0000000000' WHERE id=1 AND username='labclinician'");
UuidRegistry::createMissingUuidForRow('users','id',1);
$uuid = UuidRegistry::uuidToString(sqlQueryNoLog("SELECT uuid FROM users WHERE id=1")['uuid']);
$rc = new ClientRepository();
$secret = $rc->generateClientSecret();
$info = ['client_secret'=>$secret,'client_role'=>'user','client_name'=>'Workspace lab',
    'registration_access_token'=>null,'registration_client_uri_path'=>null,'contacts'=>'pilot@example.invalid',
    'redirect_uris'=>[$callback], 'grant_types'=>'authorization_code',
    'scope'=>trim(file_get_contents("$base/scopes"))];
foreach ($retained ? [$client] : ['ordinary-test', $client] as $id) {
    if ($retained && $rc->getRawClientRow($id)) {
        throw new RuntimeException('Existing clinic client');
    }
    if (!$rc->getRawClientRow($id)) {
        $rc->insertNewClient($id, $info, 'default');
        sqlStatementNoLog('UPDATE oauth_clients SET is_enabled=1 WHERE client_id=?', [$id]);
    }
}
if ($retained) {
    if (!$rc->validateClient($client, $secret, 'authorization_code')) {
        throw new RuntimeException('Clinic client registration failed');
    }
    file_put_contents("$base/fixture.json", json_encode(compact('uuid','secret','callback','staffEmail','client'), JSON_THROW_ON_ERROR));
    echo "Retained clinic seeded\n";
    exit;
}
$totp=(new Totp())->getSecret();
sqlStatementNoLog("INSERT INTO login_mfa_registrations (user_id,name,method,var1,var2) VALUES(1,'Pilot','TOTP',?,'') ON DUPLICATE KEY UPDATE var1=VALUES(var1),last_used_step=NULL", [ServiceContainer::getCrypto()->encryptForDatabase($totp)]);
sqlStatementNoLog("UPDATE oauth_clients SET is_enabled=1, scope=?, client_secret=? WHERE client_id=?",[$info['scope'],ServiceContainer::getCrypto()->encryptForDatabase($secret),$client]);
file_put_contents("$base/fixture.json", json_encode(compact('uuid','secret','totp','callback','staffEmail','client')));
echo "Lab seeded\n";
