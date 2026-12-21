<?php

declare(strict_types=1);

namespace OpenEMR\Modules\WorkspaceSso;

// A CLI observation loads only the claims evaluator. It cannot grant a login.
$mode = getenv('OPENEMR_WORKSPACE_SSO');
if ($mode === 'pilot' || ($mode === 'observe' && PHP_SAPI === 'cli')) {
    $classLoader->registerNamespaceIfNotExists(__NAMESPACE__ . '\\', __DIR__ . '/src');
    if ($mode === 'pilot') {
        (new Bootstrap())->subscribeToEvents($eventDispatcher);
    }
}
