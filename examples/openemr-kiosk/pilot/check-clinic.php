<?php

declare(strict_types=1);

// CLI only. Run against the private synthetic database, outside the web root.
use OpenEMR\Common\Auth\OpenIDConnect\Repositories\ClientRepository;
use OpenEMR\Common\Uuid\UuidRegistry;

$base = getcwd();
if (PHP_SAPI !== 'cli' || getenv('LAB') !== $base || !is_file('isolated-lab')
    || !is_file('clinic-ready') || !is_file('retained-clinic')
    || is_file('pair-lab') || is_file('mounted') || is_file('transport.php')
    || ini_get('pdo_mysql.default_socket') !== "$base/mysql.sock"
    || ini_get('mysqli.default_socket') !== "$base/mysql.sock") {
    exit(1);
}
$settings = json_decode(file_get_contents('assigned-desktop'), true, 8, JSON_THROW_ON_ERROR);
$ids = json_decode(stream_get_contents(STDIN), true, 8, JSON_THROW_ON_ERROR);
if (!is_array($ids) || !array_is_list($ids) || count($ids) > 7 || count(array_unique($ids)) !== count($ids)) {
    exit(1);
}
$folders = [$base];
foreach ($ids as $vmid) {
    if (!is_int($vmid) || $vmid < 100 || $vmid > 999999999) {
        exit(1);
    }
    $folders[] = "$base/registrations/$vmid";
}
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
$staff = [];
$clients = [];
foreach ($folders as $folder) {
    $fixture = json_decode(file_get_contents("$folder/fixture.json"), true, 8, JSON_THROW_ON_ERROR);
    $assignment = json_decode(file_get_contents("$folder/assigned-desktop"), true, 8, JSON_THROW_ON_ERROR);
    $credentialing = array_key_exists('clinic_access', $assignment);
    if ($credentialing && ($folder === $base || $assignment['clinic_access'] !== 'credentialing')) {
        exit(1);
    }
    $role = $credentialing ? 'Administrators' : 'Clinicians';
    $client = $repo->getRawClientRow($assignment['client']);
    $user = sqlQueryNoLog("SELECT id,uuid,google_signin_email,username FROM users
        WHERE LOWER(HEX(uuid))=? AND active=1 AND authorized=?", [str_replace('-', '', $fixture['uuid']), (int)!$credentialing]);
    $groups = sqlQueryNoLog("SELECT COUNT(*) AS n, MIN(g.name) AS role_name
        FROM gacl_aro a JOIN gacl_groups_aro_map m ON m.aro_id=a.id
        JOIN gacl_aro_groups g ON g.id=m.group_id
        WHERE a.section_value='users' AND a.value=?", [$user['username'] ?? '']);
    $checks = [
        'empty clinic' => (int) sqlQueryNoLog("SELECT COUNT(*) AS n FROM patient_data")['n'] === 0,
        'SSO module enabled' => (int) sqlQueryNoLog("SELECT mod_active FROM modules WHERE mod_directory='oe-module-workspace-sso'")['mod_active'] === 1,
        'clinic origin' => sqlQueryNoLog("SELECT gl_value FROM globals WHERE gl_name='site_addr_oath'")['gl_value'] === $settings['clinic'],
        'staff mapping' => $user && (int)$groups['n'] === 1 && $groups['role_name'] === $role
            && (!$credentialing || (int) sqlQueryNoLog("SELECT COUNT(*) AS n FROM modules
                WHERE mod_directory='oe-module-provider-sync' AND mod_active=1 AND sql_run=1")['n'] === 1)
            && ($folder !== $base || $user['username'] === 'labclinician')
            && $assignment['clinic'] === $settings['clinic'] && $assignment['google_return'] === $settings['google_return']
            && ($fixture['client'] ?? ($folder === $base ? $assignment['client'] : null)) === $assignment['client']
            && $fixture['staffEmail'] === $user['google_signin_email']
            && $fixture['uuid'] === UuidRegistry::uuidToString($user['uuid']),
        'assigned client' => $client && $client['client_role'] === 'user' && (int) $client['is_enabled'] === 1
            && (int) $client['skip_ehr_launch_authorization_flow'] === 0 && (int) $client['is_confidential'] === 1
            && $client['grant_types'] === 'authorization_code'
            && (int) sqlQueryNoLog("SELECT COUNT(*) AS n FROM oauth_clients WHERE is_enabled=1")['n'] === count($folders),
        'registered callback' => $client && $client['redirect_uri'] === $assignment['callback'] && $fixture['callback'] === $assignment['callback'],
        'client secret' => $client && $repo->validateClient($assignment['client'], $fixture['secret'], 'authorization_code'),
    ];
    $expected = explode(' ', $credentialing
        ? 'openid api:oemr api:port api:fhir user/LicenseVerification.read user/ProviderOnboarding.read'
        : trim(file_get_contents("$base/scopes")));
    $actual = explode(' ', $client['scope'] ?? '');
    sort($expected);
    sort($actual);
    $checks['provider scopes'] = $actual === $expected && !in_array('offline_access', $actual, true);
    foreach ($checks as $name => $ok) {
        echo ($ok ? 'PASS ' : 'FAIL ') . "$name\n";
    }
    if (in_array(false, $checks, true)) {
        exit(1);
    }
    if ((int)$user['id'] < 1 || in_array($user['id'], $staff, true)
        || in_array($assignment['client'], $clients, true)) {
        exit(1);
    }
    $staff[] = $user['id'];
    $clients[] = $assignment['client'];
}
if ($argc === 1) {
    exit(0);
}
// The empty clinic has its own Google client. Use it as the site's actual
// audience. The module's separate-client option is for shared installations.
if ($argc !== 2 || !in_array($argv[1], ['configure', 'verify'], true)) {
    exit(1);
}
$id = getenv('DOD_CLINIC_CLIENT');
if (!is_string($id) || !preg_match('/^[0-9]+-[a-z0-9]+\.apps\.googleusercontent\.com$/D', $id)
    || (int)sqlQueryNoLog("SELECT gl_value FROM globals WHERE gl_name='google_signin_enabled'")['gl_value'] !== 1) {
    exit(1);
}
$current = static fn (): string => sqlQueryNoLog("SELECT gl_value FROM globals WHERE gl_name='google_signin_client_id'")['gl_value'];
if ($argv[1] === 'configure' && $current() !== $id) {
    $previous = $current();
    if (!is_file('initial-audience') && file_put_contents('initial-audience', $previous, LOCK_EX) === false) {
        exit(1);
    }
    if (file_get_contents('initial-audience') !== $previous) {
        exit(1);
    }
    sqlStatementNoLog("UPDATE globals SET gl_value=? WHERE gl_name='google_signin_client_id' AND gl_value=?", [$id, $previous]);
}
if ($current() !== $id) {
    exit(1);
}
foreach ($staff as $staffId) {
    echo 'STAFF ' . (int)$staffId . "\n";
}
