<?php

declare(strict_types=1);

use OpenEMR\Modules\WorkspaceSso\StaffDirectory;

// Operator CLI invoked over the retained clinic's private socket only.
// No browser route, session cookie, Google credentials or HTTP parameters.
$base = getcwd();
if (PHP_SAPI !== 'cli' || $argc !== 1 || getenv('LAB') !== $base
    || !is_file('isolated-lab') || !is_file('retained-clinic') || !is_file('clinic-ready')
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
    if (sqlQueryNoLog('SELECT DATABASE() AS db')['db'] !== 'workslab'
        || (int) sqlQueryNoLog('SELECT COUNT(*) AS n FROM patient_data')['n'] !== 0
        || (int) sqlQueryNoLog("SELECT mod_active FROM modules WHERE mod_directory='oe-module-workspace-sso'")['mod_active'] !== 1
        || sqlQueryNoLog("SELECT gl_value FROM globals WHERE gl_name='site_addr_oath'")['gl_value'] !== $settings['clinic']) {
        throw new UnexpectedValueException();
    }
    require_once dirname(__DIR__) . '/src/StaffDirectory.php';
    $report = json_encode(['clinic' => $settings['clinic'], 'staff' => StaffDirectory::linked()], JSON_THROW_ON_ERROR);
    ob_end_clean();
    echo $report, "\n";
} catch (Throwable) {
    ob_end_clean();
    fwrite(STDERR, "Staff directory unavailable.\n");
    exit(1);
}
