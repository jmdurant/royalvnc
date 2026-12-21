<?php
use Firebase\JWT\JWT;
use GuzzleHttp\Client;
use GuzzleHttp\Promise\Create;
use GuzzleHttp\Psr7\Response;
use OpenEMR\BC\ServiceContainer;
use Psr\Clock\ClockInterface;

// Only the CGI harness copies this fake HTTP client into its private lab.
if (!in_array(PHP_SAPI, ['cgi-fcgi', 'cli'], true) || !is_file(__DIR__ . '/isolated-lab')) {
    exit(1);
}

// Advance the isolated CGI request through a deadline without sleeping in tests.
if (getenv('LAB_NOW')) {
    ServiceContainer::override(ClockInterface::class, new class implements ClockInterface {
        public function now(): DateTimeImmutable
        {
            return (new DateTimeImmutable())->setTimestamp((int) getenv('LAB_NOW'));
        }
    });
}

return new Client(['handler' => static function ($request, $options) {
    $input = json_decode(getenv('LAB_OIDC') ?: '{}', true);
    $key = openssl_pkey_get_private(file_get_contents(__DIR__ . '/issuer.pem'));
    $rsa = openssl_pkey_get_details($key)['rsa'];
    if ($request->getMethod()==='GET' && (string)$request->getUri()==='https://www.googleapis.com/oauth2/v3/certs') {
        $body = ['keys'=>[['kid'=>'lab','kty'=>'RSA','alg'=>'RS256','n'=>JWT::urlsafeB64Encode($rsa['n']),'e'=>JWT::urlsafeB64Encode($rsa['e'])]]];
    } elseif ($request->getMethod()==='POST' && (string)$request->getUri()==='https://oauth2.googleapis.com/token') {
        parse_str((string)$request->getBody(), $form);
        $prefix = is_file(__DIR__ . '/mounted') ? '/openemr' : '';
        $origin = is_file(__DIR__ . '/flutter-guest') ? 'https://localhost:18449' : "https://clinic.invalid$prefix";
        if ($form['code'] !== 'fixture-code'
            || JWT::urlsafeB64Encode(hash('sha256', $form['code_verifier'], true)) !== $input['challenge']
            || $form['client_id'] !== '123456789-desktop.apps.googleusercontent.com'
            || $form['client_secret'] !== 'demo-secret'
            || $form['redirect_uri'] !== "$origin/oauth2/default/workspace-return") {
            throw new RuntimeException('unexpected exchange');
        }
        if ($input['wrong_key']) {
            $key = openssl_pkey_new(['private_key_bits' => 2048]);
        }
        $id = JWT::encode($input['claims'], $key, 'RS256', 'lab');
        $body = ['access_token'=>'fixture-access','token_type'=>'Bearer','expires_in'=>300,'id_token'=>$id];
    } else {
        throw new RuntimeException('unexpected request');
    }
    return Create::promiseFor(new Response(200, ['Content-Type'=>'application/json'],json_encode($body)));
}]);
