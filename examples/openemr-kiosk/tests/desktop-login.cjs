// Run the staged synthetic release in fresh Chrome profiles. Never call a real API.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const { once } = require('node:events');
const puppeteer = require('puppeteer-core');

const root = fs.realpathSync(process.argv[2]);
const config = JSON.parse(fs.readFileSync(path.join(root, 'assets/assets/config.json')));
const scopes = JSON.parse(fs.readFileSync(process.argv[3])).provider.scopes.filter(s => s !== 'offline_access');
const origin = 'http://127.0.0.1:8765';
const uuid = 'cfa4905d-2b71-4143-b8a7-35eda27e30ce';
assert.equal(config.OPENEMR_URL, 'https://clinic.invalid/openemr');
assert.equal(config.OAUTH_CLIENT_ID, 'demo-provider');
assert.equal(config.OAUTH_CLIENT_SECRET, '');
assert.equal(config.WEB_BASE_PATH, '/staff/');
assert.equal(config.IS_PATIENT_APP, false);
assert.equal(config.ENABLE_FIREBASE, false);
assert.ok(fs.existsSync(path.join(root, '.dod-handoff')));
const types = {html:'text/html', js:'text/javascript', mjs:'text/javascript', wasm:'application/wasm',
    json:'application/json', png:'image/png', svg:'image/svg+xml', css:'text/css'};

const web = http.createServer((req, res) => {
    try {
        const pathname = new URL(req.url, origin).pathname;
        if (!pathname.startsWith('/staff/')) throw Error();
        const file = fs.realpathSync(path.join(root, decodeURIComponent(pathname.slice(7) || 'index.html')));
        if (!file.startsWith(root + path.sep) || !fs.statSync(file).isFile()) throw Error();
        res.setHeader('Content-Type', types[path.extname(file).slice(1)] || 'application/octet-stream');
        fs.createReadStream(file).on('error', () => res.destroy()).pipe(res);
    } catch {
        res.writeHead(404).end();
    }
});

let approve = false, attempts = 0;
const claims = http.createServer(async (req, res) => {
    const headers = {'Access-Control-Allow-Origin':origin, 'Access-Control-Allow-Methods':'POST',
        'Access-Control-Allow-Headers':'X-DOD-Request, Content-Type', 'Content-Type':'application/json'};
    if (req.method === 'OPTIONS') return res.writeHead(204, headers).end();
    let body = '';
    for await (const chunk of req) body += chunk;
    assert.equal(req.url, '/staff/session');
    assert.equal(req.method, 'POST');
    assert.equal(req.headers.origin, origin);
    assert.equal(req.headers['x-dod-request'], '1');
    assert.equal(req.headers['content-type'], 'application/json');
    assert.deepEqual(JSON.parse(body), {client_id:config.OAUTH_CLIENT_ID, server:config.OPENEMR_URL});
    attempts++;
    if (!approve) return res.writeHead(403, headers).end();
    const payload = Buffer.from(JSON.stringify({sub:uuid, aud:config.OAUTH_CLIENT_ID,
        exp:Math.floor(Date.now()/1000)+3599, scopes})).toString('base64url');
    res.writeHead(200, headers).end(JSON.stringify({
        token_type:'Bearer', access_token:'fixture.'+payload+'.fixture', scope:scopes.join(' '),
        expires_in:3599, client_id:config.OAUTH_CLIENT_ID, server:config.OPENEMR_URL,
    }));
});

async function exercise(allow, fallback = false) {
    attempts = 0;
    approve = allow;
    const browser = await puppeteer.launch({executablePath:process.env.CHROME_BIN, headless:true,
        args:['--disable-background-networking','--disable-sync','--no-first-run',
            '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1']});
    try {
        const page = await browser.newPage();
        const blocked = new Set();
        await page.setRequestInterception(true);
        page.on('request', req => {
            const url = new URL(req.url());
            if ([origin, 'http://127.0.0.1:8766'].includes(url.origin) ||
                ['blob:', 'data:'].includes(url.protocol)) return req.continue();
            blocked.add(url.hostname);
            return req.abort();
        });
        // Simulate an engine without WasmGC while keeping CanvasKit available.
        if (fallback) await page.evaluateOnNewDocument(() => {
            const validate = WebAssembly.validate.bind(WebAssembly);
            WebAssembly.validate = (bytes,...args) => bytes.byteLength >= 180 && validate(bytes,...args);
        });
        const claim = page.waitForResponse(r => r.url().endsWith('/staff/session') &&
            r.request().method() === 'POST', {timeout:30000});
        await page.goto(origin+'/staff/?workspace=1', {waitUntil:'domcontentloaded'});
        assert.equal((await claim).status(), allow ? 200 : 403);
        const hasStaff = id => Object.keys(localStorage).some(k =>
            k.includes('provider_id') && localStorage.getItem(k).includes(id));
        if (allow) await page.waitForFunction(hasStaff, {timeout:10000}, uuid);
        await new Promise(resolve => setTimeout(resolve, 1200));
        assert.equal(await page.evaluate(hasStaff, uuid), allow);
        const renderer = fallback ? '/canvaskit.wasm' : '/skwasm.wasm';
        assert.ok(await page.evaluate(name => performance.getEntriesByType('resource')
            .some(e => e.name.endsWith(name)), renderer));
        assert.equal(attempts, 1);
        assert.deepEqual([...blocked].filter(host => !allow || host !== 'clinic.invalid'), []);
        console.log(renderer, allow ? 'synthetic identity saved' : 'denied without fallback');
    } finally {
        await browser.close();
    }
}

(async () => {
    try {
        for (const [server, port] of [[web,8765], [claims,8766]]) {
            server.listen(port, '127.0.0.1');
            await once(server, 'listening');
        }
        await exercise(false);
        await exercise(true);
        await exercise(true, true);
    } finally {
        web.close();
        claims.close();
    }
})().catch(error => { console.error(error.message); process.exitCode = 1; });
