// Run the offline measurement script in fresh Chrome pages with local-only fixtures.
'use strict';
const assert = require('node:assert/strict');
const http = require('node:http');
const {execFileSync} = require('node:child_process');
const puppeteer = require('puppeteer-core');

async function check() {
    const probe = execFileSync('python3', ['-B', '-c', 'from offline_pair import PROBE; print(PROBE)'],
        {cwd: __dirname, encoding: 'utf8'});
    const server = http.createServer((req, res) => {
        res.writeHead(200, {'Content-Type': 'text/html', 'Cache-Control': 'no-store'});
        res.end('<!doctype html><title>Offline probe</title>');
    });
    const browser = await puppeteer.launch({executablePath: process.env.CHROME_BIN, headless: true});
    try {
        await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
        const origin = 'http://127.0.0.1:' + server.address().port;
        for (const scenario of ['storage', 'staff-timeout', 'staff-state', 'renderer', 'clean']) {
            const context = await browser.createBrowserContext();
            const page = await context.newPage();
            await page.goto(origin);
            await page.evaluate(mode => {
                window.fetch = async url => { window.probeResult = url; };
                window.pairStaff = 'private-test-id';
                if (mode === 'storage') localStorage.setItem('dod_pair_probe', 'prior');
                if (mode === 'staff-timeout') window.setTimeout = fn => queueMicrotask(fn);
                if (mode !== 'renderer') {
                    performance.getEntriesByType = () => [{name: location.origin + '/canvaskit.wasm'}];
                }
            }, scenario);
            await page.addScriptTag({content: probe.replace('<script>', '').replace('</script>', '')});
            await page.evaluate(mode => {
                if (mode !== 'staff-timeout') {
                    localStorage.setItem('provider_id', mode === 'staff-state' ? 'different' : window.pairStaff);
                }
                dispatchEvent(new Event('flutter-first-frame'));
            }, scenario);
            await page.waitForFunction(() => Boolean(window.probeResult), {timeout: 5000});
            const report = await page.evaluate(() => window.probeResult);
            if (scenario === 'clean') assert.match(report, /^\/\?pair=clean-\d+-\d+-canvas$/);
            else assert.equal(report, '/?pair=failed-' + scenario);
            await context.close();
        }
        console.log('Five Chrome probe outcomes passed without exporting staff or storage values.');
    } finally {
        await browser.close();
        server.close();
    }
}
check().catch(error => {
    console.error(error.name, error.message);
    process.exitCode = 1;
});
