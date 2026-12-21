<?php

declare(strict_types=1);

namespace OpenEMR\Modules\WorkspaceSso;

use OpenEMR\Common\Acl\AclExtended;
use OpenEMR\Common\Auth\AuthUtils;
use OpenEMR\Common\Auth\MfaUtils;
use OpenEMR\Common\Auth\UuidUserAccount;
use OpenEMR\Common\Database\QueryUtils;
use OpenEMR\Common\Logging\EventAuditLogger;
use OpenEMR\Common\Uuid\UuidRegistry;
use OpenEMR\Core\OEGlobalsBag;
use OpenEMR\Services\UserService;
use UnexpectedValueException;

/** All policies enforce the same account, assignment and lockout checks. */
final readonly class Staff
{
    private ?MfaUtils $mfa;
    private string $username;
    private string $ip;
    public string $stamp;

    public function __construct(array $binding, GoogleMfa $policy)
    {
        $globals = OEGlobalsBag::getInstance();
        $rows = QueryUtils::fetchRecordsNoLog(
            "SELECT u.id, u.uuid, u.username, u.active, u.google_signin_email, s.login_fail_counter
             FROM users u JOIN users_secure s ON s.id = u.id AND BINARY s.username = u.username
             WHERE u.google_signin_email = ? AND s.password <> '' LIMIT 2",
            [$binding['staff_email']]
        );
        $row = $rows[0] ?? [];
        if (count($rows) !== 1 || (int) $row['id'] !== $binding['staff_id'] || (int) $row['active'] !== 1
            || empty($row['username']) || empty($row['uuid']) || $row['google_signin_email'] !== $binding['staff_email']
            || UuidRegistry::uuidToString($row['uuid']) !== $binding['uuid']
            || (new UuidUserAccount($binding['uuid']))->getUserRole() !== UuidUserAccount::USER_ROLE_USERS) {
            throw new UnexpectedValueException();
        }
        $this->username = $row['username'];
        $this->ip = collectIpAddresses()['ip'];
        $acl = AclExtended::aclGetGroupTitles($this->username);
        $group = (new UserService())->getAuthGroupForUser($this->username);
        if (!$group || !is_array($acl) || !$acl || !$this->ip) {
            throw new UnexpectedValueException();
        }

        // Core's password and IP lockout helpers are private. Be stricter here:
        // don't reset or age out those counters on a federated sign-in.
        $ipRows = QueryUtils::fetchRecordsNoLog(
            'SELECT ip_force_block, ip_login_fail_counter FROM ip_tracking WHERE ip_string = ?', [$this->ip]
        );
        $userLimit = $globals->getInt('password_max_failed_logins');
        $ipLimit = $globals->getInt('ip_max_failed_logins');
        if (count($ipRows) > 1 || !empty($ipRows[0]['ip_force_block'])
            || ($userLimit > 0 && (int) $row['login_fail_counter'] >= $userLimit)
            || ($ipLimit > 0 && (int) ($ipRows[0]['ip_login_fail_counter'] ?? 0) >= $ipLimit)
            || (new AuthUtils('api'))->isMfaChallengeBlocked($this->username, $this->ip)) {
            throw new UnexpectedValueException();
        }

        $this->mfa = $policy->googleOnly() ? null : new MfaUtils($binding['staff_id']);
        $devices = QueryUtils::fetchRecordsNoLog(
            'SELECT name, method, var1 FROM login_mfa_registrations WHERE user_id = ? ORDER BY name',
            [$binding['staff_id']]
        );
        if ($this->mfa !== null && (!$devices || !$this->mfa->isMfaRequired()
            || !in_array(MfaUtils::TOTP, $this->mfa->getType(), true))) {
            throw new UnexpectedValueException();
        }
        foreach ($devices as $device) {
            if ($device['method'] !== MfaUtils::TOTP || empty($device['var1']) || empty($device['name'])) {
                throw new UnexpectedValueException();
            }
        }
        sort($acl);
        $this->stamp = hash('sha256', json_encode([$this->username, $group, $acl, $devices], JSON_THROW_ON_ERROR));
    }

    public function auditGoogleMfa(string $decision): void
    {
        // A decision about one factor is distinct from an approved OAuth grant.
        EventAuditLogger::getInstance()->newEvent(
            'api', $this->username, '', 1, 'Workspace Google MFA decision - ' . $decision
        );
    }

    public function verify(#[\SensitiveParameter] string $code): void
    {
        if ($this->mfa === null) {
            throw new UnexpectedValueException();
        }
        $valid = preg_match('/^[0-9]{6}$/D', $code);
        if (!$valid) {
            (new AuthUtils('api'))->recordFailedMfaChallenge($this->username);
        }
        $ok = $valid && $this->mfa->check($code, MfaUtils::TOTP);
        EventAuditLogger::getInstance()->newEvent('api', $this->username, '', (int) $ok, 'Workspace Google and staff TOTP');
        if (!$ok) {
            throw new UnexpectedValueException();
        }
        AuthUtils::resetMfaChallengeCounters($this->username, $this->ip);
    }
}
