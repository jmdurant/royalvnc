<?php
declare(strict_types=1);

// Operator CLI. The zfc-module command installs SQL, but does not dispatch
// ModuleManagerListener like the UI does. Only the two lifecycle hooks run here.
use OpenEMR\Modules\ProviderSync as Provider;
use OpenEMR\Core\ModulesClassLoader;
use OpenEMR\Services\Utils\SQLUpgradeService;

$base = getcwd();
if (PHP_SAPI !== 'cli' || $argc !== 2 || getenv('LAB') !== $base
    || !is_file('isolated-lab') || !is_file('openemr/interface/globals.php')
    || ini_get('mysqli.default_socket') !== "$base/mysql.sock"
    || ini_get('pdo_mysql.default_socket') !== "$base/mysql.sock") {
    exit(1);
}
$action = $argv[1];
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
ob_start();
require "$root/interface/globals.php";
$module = "$root/interface/modules/custom_modules/oe-module-provider-sync";
$row = sqlQueryNoLog("SELECT mod_id,sql_run,mod_active FROM modules WHERE mod_directory='oe-module-provider-sync'");
if (sqlQueryNoLog('SELECT DATABASE() AS db')['db'] !== 'workslab'
    || (int) sqlQueryNoLog('SELECT COUNT(*) AS n FROM patient_data')['n'] !== 0
    || (int) $row['sql_run'] !== 1) {
    exit(1);
}
if ($action === 'base') {
    // Some console releases return Success when the custom SQL path was
    // skipped entirely. Run the same OpenEMR SQL installer with an explicit path.
    $service = new SQLUpgradeService();
    $service->setThrowExceptionOnError(true);
    $service->setRenderOutputToScreen(false);
    $service->upgradeFromSqlFile('table.sql', "$module/sql");
} elseif (in_array($action, ['install', 'enable'], true)) {
    require_once "$module/ModuleManagerListener.php";
    (new ModulesClassLoader($root))->registerNamespaceIfNotExists(
        ModuleManagerListener::getModuleNamespace(), "$module/src"
    );
    $listener = ModuleManagerListener::initListenerSelf();
    if ($listener->moduleManagerAction($action, (int) $row['mod_id'], 'Success') !== 'Success') {
        exit(1);
    }
} elseif ($action === 'verify' && (int) $row['mod_active'] === 1) {
    Provider\ProviderLicensesSchema::verify();
    Provider\ProviderProvisioningSchema::verify();
    Provider\ProviderApplicationBindingSchema::verify();
    Provider\ProviderImportEffectSchema::verify();
    Provider\ProviderImportEffectSchema::verifyResolution();
    Provider\ProviderCredentialLogSchema::verify();
    Provider\ProviderVerificationJobSchema::verify();
} else {
    exit(1);
}
ob_end_clean();
echo "PASS provider module $action\n";
