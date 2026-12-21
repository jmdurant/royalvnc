<?php

declare(strict_types=1);

namespace OpenEMR\Modules\WorkspaceSso;

use Symfony\Component\HttpFoundation\Session\SessionBagInterface;
use Symfony\Component\HttpFoundation\Session\SessionInterface;
use Symfony\Component\HttpFoundation\Session\Storage\MetadataBag;

/**
 * Request-local view for the two native consent calls. Core reads the same
 * verified UUID on both requests, but a PHP shutdown can never save that UUID
 * as a browser login. all() must include it for core's authorization-code cache.
 */
final class ConsentSession implements SessionInterface
{
    private array $local;

    public function __construct(private readonly SessionInterface $native, string $uuid, array $claims)
    {
        $this->local = ['user_id' => $uuid, 'claims' => $claims, 'persist_login' => 0];
    }

    public function get(string $name, mixed $default = null): mixed
    {
        return $this->local[$name] ?? $this->native->get($name, $default);
    }

    public function all(): array
    {
        return $this->local + $this->native->all();
    }

    public function has(string $name): bool
    {
        return isset($this->local[$name]) || $this->native->has($name);
    }

    public function remove(string $name): mixed
    {
        if (!isset($this->local[$name])) {
            return $this->native->remove($name);
        }
        $value = $this->local[$name];
        unset($this->local[$name]);
        return $value;
    }

    public function invalidate(?int $lifetime = null): bool
    {
        $this->local = [];
        return $this->native->invalidate($lifetime);
    }

    public function clear(): void
    {
        $this->local = [];
        $this->native->clear();
    }

    public function set(string $name, mixed $value): void
    {
        if (in_array($name, ['user_id', 'claims', 'persist_login'], true)) {
            throw new \LogicException('Unexpected consent identity change');
        }
        $this->native->set($name, $value);
    }

    public function replace(array $attributes): void
    {
        throw new \LogicException('Unexpected consent session replacement');
    }

    public function start(): bool { return $this->native->start(); }
    public function isStarted(): bool { return $this->native->isStarted(); }
    public function getId(): string { return $this->native->getId(); }
    public function setId(string $id): void { $this->native->setId($id); }
    public function getName(): string { return $this->native->getName(); }
    public function setName(string $name): void { $this->native->setName($name); }
    public function save(): void { $this->native->save(); }
    public function migrate(bool $destroy = false, ?int $lifetime = null): bool
    {
        return $this->native->migrate($destroy, $lifetime);
    }
    public function registerBag(SessionBagInterface $bag): void { $this->native->registerBag($bag); }
    public function getBag(string $name): SessionBagInterface { return $this->native->getBag($name); }
    public function getMetadataBag(): MetadataBag { return $this->native->getMetadataBag(); }
}
