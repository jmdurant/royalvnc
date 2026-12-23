<?php

declare(strict_types=1);

use OpenEMR\Common\Acl\AclExtended;
use OpenEMR\Common\Auth\OpenIDConnect\Repositories\ClientRepository;
use OpenEMR\Common\Uuid\UuidRegistry;

// Included only after the disposable clinic and database checks.
if (PHP_SAPI !== 'cli' || !is_file('isolated-lab') || (!is_file('pair-lab') && !is_file('retained-drill'))) {
    exit(1);
}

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

function assignAdministrator(array $account): void
{
    if (!is_file('credentialing-lab') || $account['staff_id'] <= 1 || $account['username'] !== 'labsecond') {
        exit(1);
    }
    sqlStatementNoLog('UPDATE users SET authorized=0,calendar=0 WHERE id=?', [$account['staff_id']]);
    AclExtended::setUserAro(['Administrators'], $account['username'], 'Synthetic', '', 'Administrator');
    if (AclExtended::aclGetGroupTitles($account['username']) !== ['Administrators']
        || (int) sqlQueryNoLog("SELECT COUNT(*) AS n FROM provider_onboarding_status")['n'] !== 0) {
        throw new RuntimeException('Expected a dedicated administrator and an empty queue');
    }
}

function secondClient(string $client, string $callback, string $scopes): string
{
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
    return $secret;
}
