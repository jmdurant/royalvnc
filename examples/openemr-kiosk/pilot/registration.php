<?php

declare(strict_types=1);

// Private pilot operator only. Never installed in the OpenEMR web root.
use OpenEMR\Common\Auth\OpenIDConnect\Repositories\ClientRepository;
use OpenEMR\Common\Database\QueryUtils;
use OpenEMR\Modules\WorkspaceSso\StaffDirectory;

function expectRegistration(bool $ok): void
{
    if (!$ok) {
        throw new UnexpectedValueException();
    }
}

function enabledClients(): array
{
    $ids = array_column(QueryUtils::fetchRecordsNoLog(
        "SELECT client_id FROM oauth_clients WHERE is_enabled=1 ORDER BY client_id FOR UPDATE"
    ), 'client_id');
    sort($ids, SORT_STRING);
    return $ids;
}

function verifyClient(ClientRepository $repo, array $row, string $scope): bool
{
    $client = $repo->getRawClientRow($row['client']);
    expectRegistration($client && $client['client_id'] === $row['client']
        && $client['redirect_uri'] === $row['callback']
        && $client['client_role'] === 'user' && (int)$client['is_confidential'] === 1
        && $client['scope'] === $scope && $client['grant_types'] === 'authorization_code'
        && $client['site_id'] === 'default' && !$client['revoke_date']
        && (int)$client['skip_ehr_launch_authorization_flow'] === 0
        && $repo->validateClient($row['client'], $row['secret'], 'authorization_code'));
    return (int)$client['is_enabled'] === 1;
}

function changeClients(array $request): void
{
    $action = $request['action'];
    $rows = $request['rows'];
    $current = $request['current'];
    $primary = $request['primary'];
    $clinicalScope = trim(file_get_contents('scopes'));
    expectRegistration($clinicalScope === 'openid api:oemr api:port api:fhir user/Patient.read'
        && in_array($action, ['prepare', 'check', 'enable', 'disable', 'check-removal', 'retire', 'retired'], true)
        && is_array($rows) && array_is_list($rows) && $rows
        && is_array($current) && array_is_list($current) && $current
        && $current[0] === $primary['client'] && count($current) + count($rows) <= 8);
    $all = array_merge($current, array_column($rows, 'client'));
    expectRegistration(count(array_unique(array_map('strtolower', $all))) === count($current) + count($rows));
    sort($all, SORT_STRING);
    sort($current, SORT_STRING);
    $enabled = enabledClients();
    $switch = in_array($action, ['enable', 'disable', 'retire'], true);
    $on = $action === 'enable' || ($action === 'check-removal' && $enabled === $all);
    expectRegistration($enabled === $current || (($switch || $action === 'check-removal') && $enabled === $all));
    $staffRequired = in_array($action, ['prepare', 'check', 'enable'], true);
    $identities = $staffRequired ? StaffDirectory::linked() : [];
    $repo = new ClientRepository();
    foreach ($rows as $row) {
        expectRegistration(!array_key_exists('clinic_access', $row) || $row['clinic_access'] === 'credentialing');
        $credentialing = isset($row['clinic_access']);
        $scope = $credentialing
            ? 'openid api:oemr api:port api:fhir user/LicenseVerification.read user/ProviderOnboarding.read'
            : $clinicalScope;
        $id = $row['client'];
        expectRegistration(preg_match('/^[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}$/D', $id) === 1
            && $id !== 'ordinary-test' && $row['callback'] !== $primary['callback']
            && preg_match('~^https://[a-z0-9.-]+(:[0-9]+)?/workspace/callback$~D', $row['callback']) === 1);
        if ($staffRequired) {
            expectRegistration(!$credentialing || (int) sqlQueryNoLog(
                "SELECT COUNT(*) AS n FROM modules WHERE mod_directory='oe-module-provider-sync'
                AND mod_active=1 AND sql_run=1"
            )['n'] === 1);
            $matches = array_filter($identities, static fn ($who) =>
                $who['authorized'] === !$credentialing && $who['groups'] === [$credentialing ? 'Administrators' : 'Clinicians']
                && $who['email'] === $row['staffEmail'] && $who['uuid'] === $row['uuid']);
            expectRegistration(count($matches) === 1);
        }
        $existing = $repo->getRawClientRow($id);
        if (!$existing) {
            expectRegistration($action === 'prepare'
                && preg_match('/^[A-Za-z0-9_-]{86}$/D', $row['secret']) === 1
                && (int) sqlQueryNoLog('SELECT COUNT(*) AS n FROM oauth_clients WHERE redirect_uri=?', [$row['callback']])['n'] === 0);
            expectRegistration($repo->insertNewClient($id, [
                'client_secret' => $row['secret'], 'client_role' => 'user',
                'client_name' => 'Assigned OpenEMR desktop',
                'registration_access_token' => null, 'registration_client_uri_path' => null,
                'contacts' => $row['staffEmail'], 'redirect_uris' => [$row['callback']],
                'grant_types' => 'authorization_code', 'scope' => $scope,
            ], 'default'));
            // OpenEMR may auto-approve. Never commit an enabled client during staging.
            expectRegistration($repo->saveIsEnabled($repo->getClientEntity($id), false));
        }
        $wasOn = verifyClient($repo, $row, $scope);
        expectRegistration($wasOn === ($enabled === $all));
        foreach (['api_token' => 'revoked=0', 'api_refresh_token' => 'revoked=0',
                  'oauth_trusted_user' => 'persist_login=1'] as $table => $condition) {
            expectRegistration((int) sqlQueryNoLog(
                "SELECT COUNT(*) AS n FROM $table WHERE client_id=? AND $condition", [$id]
            )['n'] === 0);
        }
        if ($switch && $wasOn !== $on) {
            expectRegistration($repo->saveIsEnabled($repo->getClientEntity($id), $on));
            expectRegistration(verifyClient($repo, $row, $scope) === $on);
        }
    }
    expectRegistration(enabledClients() === ($on ? $all : $current));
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
    expectRegistration($request['primary'] == $settings);
    expectRegistration(sqlQueryNoLog('SELECT DATABASE() AS db')['db'] === 'workslab'
        && (int) sqlQueryNoLog('SELECT COUNT(*) AS n FROM patient_data')['n'] === 0
        && sqlQueryNoLog("SELECT ENGINE FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='oauth_clients'")['ENGINE'] === 'InnoDB'
        && (int) sqlQueryNoLog("SELECT mod_active FROM modules WHERE mod_directory='oe-module-workspace-sso'")['mod_active'] === 1
        && sqlQueryNoLog("SELECT gl_value FROM globals WHERE gl_name='site_addr_oath'")['gl_value'] === $settings['clinic']);
    require_once dirname(__DIR__) . '/sso/oe-module-workspace-sso/src/StaffDirectory.php';
    QueryUtils::inOuterTransaction(static fn () => changeClients($request));
    ob_end_clean();
    echo "VERIFIED\n";
} catch (Throwable) {
    ob_end_clean();
    fwrite(STDERR, "Could not verify the private clinic registrations.\n");
    exit(1);
}
