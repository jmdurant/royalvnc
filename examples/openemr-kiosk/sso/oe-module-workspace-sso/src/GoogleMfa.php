<?php

declare(strict_types=1);

namespace OpenEMR\Modules\WorkspaceSso;

use UnexpectedValueException;

final readonly class GoogleMfa
{
    public string $mode;
    private int $maxAge;

    public function __construct(array $binding)
    {
        $mode = array_key_exists('google_mfa', $binding) ? $binding['google_mfa'] : 'off';
        if (!in_array($mode, ['off', 'observe', 'accept_recent', 'google_only'], true)) {
            throw new UnexpectedValueException();
        }
        $this->mode = $mode;
        $age = 300;
        if (array_key_exists('google_mfa_max_age_seconds', $binding)) {
            $age = $binding['google_mfa_max_age_seconds'];
            if (!$this->googleOnly() || !is_int($age) || $age < 1 || $age > 3600) {
                throw new UnexpectedValueException();
            }
        }
        $this->maxAge = $age;
    }

    public function googleOnly(): bool
    {
        return $this->mode === 'google_only';
    }

    public static function request(): string
    {
        return json_encode(['id_token' => [
            'amr' => ['essential' => true],
            'auth_time' => ['essential' => true],
        ]], JSON_THROW_ON_ERROR);
    }

    /** Evaluate only after the Google signature and assigned identity have been verified. */
    public function decide(#[\SensitiveParameter] array $claims, int $now): array
    {
        if ($this->mode === 'off') {
            return [null, null];
        }
        $methods = $claims['amr'] ?? null;
        $authenticated = $claims['auth_time'] ?? null;
        $issued = $claims['iat'] ?? null;
        if (!is_array($methods) || !array_is_list($methods) || !$methods
            || !is_int($authenticated) || !is_int($issued)
            || $authenticated <= 0 || $authenticated > $issued || $issued > $now) {
            return [null, 'missing or invalid evidence'];
        }
        foreach ($methods as $method) {
            if (!is_string($method) || trim($method) === '') {
                return [null, 'invalid method list'];
            }
        }
        if (!in_array('mfa', $methods, true)) {
            return [null, 'no MFA confirmation'];
        }
        // A newly issued ID token can describe an old Google browser sign-in.
        $until = min($authenticated + $this->maxAge, $claims['exp']);
        if ($until <= $now) {
            return [null, 'stale evidence'];
        }
        return $this->mode === 'accept_recent' || $this->googleOnly()
            ? [$until, 'accepted'] : [null, 'observed recent MFA'];
    }
}
