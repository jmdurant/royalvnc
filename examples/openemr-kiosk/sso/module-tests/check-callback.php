<?php

declare(strict_types=1);

use OpenEMR\Modules\WorkspaceSso\DesktopGoogle;

if (PHP_SAPI !== 'cli') {
    exit(1);
}
require __DIR__ . '/../oe-module-workspace-sso/src/GoogleMfa.php';
require __DIR__ . '/../oe-module-workspace-sso/src/DesktopGoogle.php';

function checkCallback(string $url, bool $expected): void
{
    $ok = true;
    try {
        new DesktopGoogle('test', 'test', 'https://chart.example.invalid/oauth2/default', 'test', [
            'google_id' => '123',
            'email' => 'person@example.invalid',
            'staff_email' => 'staff@example.invalid',
            'hd' => 'example.invalid',
            'staff_id' => 4,
            'uuid' => '12345678-1234-1234-1234-123456789abc',
            'callback' => $url,
        ]);
    } catch (UnexpectedValueException) {
        $ok = false;
    }
    if ($ok !== $expected) {
        throw new RuntimeException('Unexpected callback validation result');
    }
}
$domain = 'west-wing.team.example.invalid';
$path = '/workspace/callback';
checkCallback("https://$domain$path", true);
checkCallback("https://$domain:32145$path", true);
foreach ([':0', ':0032', ':65536', ':8443@other.invalid', '?a=', '#', '/', '/..', '.', '.-bad.invalid'] as $suffix) {
    checkCallback("https://$domain$suffix$path", false);
}
checkCallback("http://$domain$path", false);
checkCallback("https://$domain$path?next=https://other.invalid", false);
checkCallback("https://$domain$path\n", false);
echo "PASS deployment-independent callback syntax\n";
