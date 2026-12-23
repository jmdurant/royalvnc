<?php

declare(strict_types=1);

// Private operator CLI for the empty pilot only. Never install under the web root.
use OpenEMR\Common\Acl\AclMain;
use OpenEMR\Common\Database\QueryUtils;
use OpenEMR\Common\Http\HttpRestRequest;
use OpenEMR\Common\Uuid\UuidRegistry;
use OpenEMR\Core\OEGlobalsBag;
use OpenEMR\Gacl\GaclApi;
use OpenEMR\Modules\ProviderSync\ProviderAdminAccessController;
use OpenEMR\Modules\WorkspaceSso\StaffDirectory;

function ensurePilot(bool $ok): void
{
    if (!$ok) {
        throw new UnexpectedValueException();
    }
}

function countPilot(string $sql, array $bind = []): int
{
    return (int) QueryUtils::fetchRecordsNoLog($sql, $bind)[0]['n'];
}

function checkFree(string $username, string $email): void
{
    ensurePilot(countPilot('SELECT COUNT(*) AS n FROM users
        WHERE TRIM(username)=? OR TRIM(google_signin_email)=? OR TRIM(email)=?', [$username, $email, $email]) === 0);
    ensurePilot(countPilot('SELECT COUNT(*) AS n FROM users_secure WHERE username=?', [$username]) === 0);
    ensurePilot(countPilot('SELECT COUNT(*) AS n FROM `groups` WHERE user=?', [$username]) === 0);
    ensurePilot(countPilot("SELECT COUNT(*) AS n FROM gacl_aro WHERE section_value='users' AND value=?", [$username]) === 0);
}

function checkAccess(string $username, string $email): void
{
    ensurePilot(countPilot("SELECT COUNT(*) AS n FROM users u
        JOIN users_secure s ON s.id=u.id AND BINARY s.username=u.username
        JOIN gacl_aro a ON a.section_value='users' AND a.value=u.username
        JOIN gacl_groups_aro_map m ON m.aro_id=a.id
        JOIN gacl_aro_groups g ON g.id=m.group_id
        WHERE BINARY u.username=? AND BINARY u.google_signin_email=? AND u.active=1
          AND u.authorized=0 AND u.calendar=0 AND u.portal_user=0 AND u.uuid IS NOT NULL
          AND s.password<>'' AND g.value='admin' AND g.name='Administrators'
          AND (SELECT COUNT(*) FROM gacl_groups_aro_map WHERE aro_id=a.id)=1",
        [$username, $email]) === 1);
}

// Component test using real records in the empty clinic. This does not exercise
// OAuth scope admission or publish a route to either workspace.
function checkProviderCapability(string $username, bool $admin): HttpRestRequest
{
    $rows = QueryUtils::fetchRecordsNoLog('SELECT id,uuid FROM users WHERE active=1 AND BINARY username=?', [$username]);
    ensurePilot(count($rows) === 1);
    $uuid = UuidRegistry::uuidToString($rows[0]['uuid']);
    $request = new HttpRestRequest();
    $request->setRequestUserRole('users');
    $request->setRequestUser($uuid, ['id' => (int) $rows[0]['id']]);
    require_once __DIR__ . '/pilot_queue.php';
    checkReadScope($request, 'LicenseVerification', '/access');
    http_response_code(200);
    $response = (new ProviderAdminAccessController())->read($request);
    if ($admin) {
        ensurePilot(http_response_code() === 200 && $response === [
            'resourceType' => 'Parameters', 'parameter' => [
                ['name' => 'administrator', 'valueBoolean' => true],
                ['name' => 'openemr_id', 'valueString' => $uuid],
            ],
        ]);
    } else {
        ensurePilot(http_response_code() === 403 && $response['resourceType'] === 'OperationOutcome'
            && $response['issue'][0]['code'] === 'forbidden' && !isset($response['parameter']));
    }
    return $request;
}

function createPilotAdmin(string $username, string $email, string $clinician): void
{
    // Keep the user, UUID and ACL on one connection. The default ACL API opens
    // another connection which would commit its changes outside this transaction.
    $db = OEGlobalsBag::getInstance()->get('adodb')['db'];
    $gacl = new GaclApi(['db' => $db]);
    ensurePilot($gacl->db === $db && $gacl->_db_table_prefix === 'gacl_');
    checkFree($username, $email);
    QueryUtils::sqlStatementThrowException(
        "INSERT INTO users(username,password,fname,lname,active,authorized,calendar,portal_user,google_signin_email)
         VALUES (?, 'NoLongerUsed', 'Pilot', 'Administrator', 1, 0, 0, 0, ?)", [$username, $email], true);
    $inserted = QueryUtils::fetchRecordsNoLog(
        'SELECT id FROM users WHERE BINARY username=? AND BINARY google_signin_email=?', [$username, $email]);
    ensurePilot(count($inserted) === 1 && (int) $inserted[0]['id'] > 1);
    $id = (int) $inserted[0]['id'];
    QueryUtils::sqlStatementThrowException(
        "INSERT INTO users_secure(id,username,password,last_update_password) VALUES (?,?,?,NOW())",
        [$id, $username, password_hash(bin2hex(random_bytes(32)), PASSWORD_DEFAULT)], true);
    QueryUtils::sqlStatementThrowException(
        "INSERT INTO `groups` (name,user) SELECT name,? FROM `groups` WHERE user=?", [$username, $clinician], true);
    ensurePilot(QueryUtils::affectedRows() === 1);
    UuidRegistry::createMissingUuidForRow('users', 'id', $id);
    $mode = $db->SetFetchMode(ADODB_FETCH_NUM);
    try {
        $group = $gacl->get_group_id('admin', 'Administrators', 'ARO');
        ensurePilot((int) $group > 0);
        ensurePilot((int) $gacl->add_object('users', 'Pilot Administrator', $username, 10, 0, 'ARO') > 1);
        ensurePilot($gacl->add_group_object($group, 'users', $username, 'ARO'));
    } finally {
        $db->SetFetchMode($mode);
    }
    checkAccess($username, $email);
}

$base = getcwd();
if (PHP_SAPI !== 'cli' || $argc !== 1 || getenv('LAB') !== $base
    || !is_file('isolated-lab') || !is_file('retained-clinic') || !is_file('clinic-ready')
    || is_file('pair-lab') || is_file('mounted') || is_file('transport.php')
    || ini_get('mysqli.default_socket') !== "$base/mysql.sock"
    || ini_get('pdo_mysql.default_socket') !== "$base/mysql.sock") {
    exit(1);
}
ob_start();
try {
    $settings = json_decode(file_get_contents('assigned-desktop'), true, 8, JSON_THROW_ON_ERROR);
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
    $request = json_decode(stream_get_contents(STDIN, 65537), true, 8, JSON_THROW_ON_ERROR);
    ensurePilot($request['primary'] == $settings);
    ensurePilot(sqlQueryNoLog('SELECT DATABASE() AS db')['db'] === 'workslab'
        && (int) sqlQueryNoLog('SELECT COUNT(*) AS n FROM patient_data')['n'] === 0
        && (int) sqlQueryNoLog("SELECT mod_active FROM modules WHERE mod_directory='oe-module-workspace-sso'")['mod_active'] === 1
        && sqlQueryNoLog("SELECT gl_value FROM globals WHERE gl_name='site_addr_oath'")['gl_value'] === $settings['clinic']);
    require_once dirname(__DIR__) . '/sso/oe-module-workspace-sso/src/StaffDirectory.php';
    $username = $request['username'];
    $email = $request['email'];
    ensurePilot(preg_match('/^pilot[a-z0-9_]{2,20}$/D', $username) === 1 && filter_var($email, FILTER_VALIDATE_EMAIL));
    ensurePilot(countPilot("SELECT COUNT(*) AS n FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE()
        AND TABLE_NAME IN ('users','users_secure','groups','uuid_registry','gacl_aro','gacl_groups_aro_map','gacl_aro_seq')
        AND ENGINE='InnoDB'") === 7);
    $fixture = json_decode(file_get_contents('fixture.json'), true, 8, JSON_THROW_ON_ERROR);
    ensurePilot($fixture['callback'] === $settings['callback']);
    $linked = QueryUtils::fetchRecordsNoLog(
        'SELECT username FROM users WHERE LOWER(HEX(uuid))=? AND BINARY google_signin_email=? AND active=1 AND authorized=1',
        [str_replace('-', '', $fixture['uuid']), $fixture['staffEmail']]);
    ensurePilot(count($linked) === 1);
    $clinician = $linked[0]['username'];
    ensurePilot(countPilot("SELECT COUNT(*) AS n FROM `groups` WHERE user=?", [$clinician]) === 1);
    ensurePilot(!AclMain::aclCheckCore('admin', 'super', $clinician));
    ensurePilot(countPilot("SELECT COUNT(*) AS n FROM gacl_aro_groups WHERE name='Administrators' AND value='admin'") === 1);
    ensurePilot(countPilot("SELECT COUNT(*) AS n FROM gacl_aro_seq") === 1);
    ensurePilot(countPilot("SELECT COUNT(*) AS n FROM api_token WHERE revoked=0") === 0);
    ensurePilot(countPilot("SELECT COUNT(*) AS n FROM api_refresh_token WHERE revoked=0") === 0);
    ensurePilot(countPilot("SELECT COUNT(*) AS n FROM oauth_trusted_user WHERE persist_login=1") === 0);
    if ($request['action'] === 'check') {
        checkFree($username, $email);
    } elseif ($request['action'] === 'create') {
        QueryUtils::inOuterTransaction(static fn () => createPilotAdmin($username, $email, $clinician));
    } elseif (in_array($request['action'], ['verify', 'capabilities'], true)) {
        checkAccess($username, $email);
        $linked = array_filter(StaffDirectory::linked(), static fn ($entry) => $entry['email'] === $email);
        ensurePilot(count($linked) === 1 && array_values($linked)[0]['groups'] === ['Administrators']);
        ensurePilot(AclMain::aclCheckCore('admin', 'users', $username) && AclMain::aclCheckCore('admin', 'super', $username));
        if ($request['action'] === 'capabilities') {
            ensurePilot(countPilot("SELECT COUNT(*) AS n FROM modules WHERE mod_directory='oe-module-provider-sync' AND mod_active=1 AND sql_run=1") === 1);
            $adminRequest = checkProviderCapability($username, true);
            $clinicalRequest = checkProviderCapability($clinician, false);
            checkPilotQueue($adminRequest, $clinicalRequest);
        }
    } else {
        throw new UnexpectedValueException();
    }
    ob_end_clean();
    echo "VERIFIED\n";
} catch (Throwable $error) {
    ob_end_clean();
    fwrite(STDERR, "Pilot administrator operation failed at line " . $error->getLine() . ".\n");
    exit(1);
}
