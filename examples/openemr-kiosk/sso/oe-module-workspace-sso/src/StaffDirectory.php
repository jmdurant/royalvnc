<?php

declare(strict_types=1);

namespace OpenEMR\Modules\WorkspaceSso;

use OpenEMR\Common\Acl\AclExtended;
use OpenEMR\Common\Auth\UuidUserAccount;
use OpenEMR\Common\Database\QueryUtils;
use OpenEMR\Common\Uuid\UuidRegistry;
use OpenEMR\Services\UserService;
use UnexpectedValueException;

/** Direct ACL memberships for operator review. Never a sign-in decision. */
final class StaffDirectory
{
    public static function linked(): array
    {
        // Count inactive and incomplete records when checking for ambiguous links.
        $rows = QueryUtils::fetchRecordsNoLog(
            "SELECT u.uuid, u.username, u.active, u.authorized, u.google_signin_email AS email,
                    (s.id IS NOT NULL AND s.password <> '') AS configured
             FROM users u LEFT JOIN users_secure s ON s.id = u.id AND BINARY s.username = u.username
             WHERE u.google_signin_email IS NOT NULL AND TRIM(u.google_signin_email) <> ''
             ORDER BY u.id LIMIT 501"
        );
        if (count($rows) > 500) {
            throw new UnexpectedValueException();
        }
        $counts = array_count_values(array_map(static fn ($row) => strtolower(trim($row['email'])), $rows));
        $staff = [];
        $service = new UserService();
        foreach ($rows as $row) {
            $email = $row['email'];
            if ((int) $row['active'] !== 1 || (int) $row['configured'] !== 1
                || !$row['username'] || !$row['uuid'] || !filter_var($email, FILTER_VALIDATE_EMAIL)
                || $counts[strtolower($email)] !== 1 || !$service->getAuthGroupForUser($row['username'])) {
                continue;
            }
            $uuid = UuidRegistry::uuidToString($row['uuid']);
            $groups = AclExtended::aclGetGroupTitles($row['username']);
            if (!is_array($groups) || !$groups
                || (new UuidUserAccount($uuid))->getUserRole() !== UuidUserAccount::USER_ROLE_USERS) {
                continue;
            }
            $staff[] = [
                'email' => $email,
                'uuid' => $uuid,
                'groups' => array_values(array_unique($groups)),
                'authorized' => (int) $row['authorized'] === 1,
            ];
        }
        return $staff;
    }
}
