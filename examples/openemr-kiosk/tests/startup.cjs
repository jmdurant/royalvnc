// Time fresh Chrome profiles against the login-only fixture from build-lab-web.
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const { once } = require('node:events');
const puppeteer = require('puppeteer-core');

function fixture(folder) {
    const root = fs.realpathSync(folder);
    const config = JSON.parse(fs.readFileSync(path.join(root, 'assets/assets/config.json')));
    if (config.ORG_NAME !== 'DesktopOnDemand lab' || config.OAUTH_CLIENT_ID ||
        !fs.existsSync(path.join(root, 'media-check.html')) ||
        config.OPENEMR_URL !== 'https://clinic.invalid' || config.IS_PATIENT_APP !== false ||
        config.ENABLE_FIREBASE !== false || config.ALLOW_URL_MODIFICATION !== false) {
        throw Error('Use only the provider login fixture produced by build-lab-web');
    }
    const types = {
        html: 'text/html', js: 'text/javascript', mjs: 'text/javascript', wasm: 'application/wasm',
        png: 'image/png', json: 'application/json', css: 'text/css', svg: 'image/svg+xml',
    };
    return http.createServer((req, res) => {
        try {
            const url = new URL(req.url, 'http://127.0.0.1');
            const file = fs.realpathSync(path.join(root, decodeURIComponent(url.pathname === '/' ? '/index.html' : url.pathname)));
            if (!file.startsWith(root + path.sep) || !fs.statSync(file).isFile()) throw Error();
            res.setHeader('Content-Type', types[path.extname(file).slice(1)] || 'application/octet-stream');
            fs.createReadStream(file).on('error', () => res.destroy()).pipe(res);
        } catch {
            res.writeHead(404).end();
        }
    });
}

async function measure(url) {
    const start = performance.now();
    const browser = await puppeteer.launch({
        executablePath: process.env.CHROME_BIN,
        headless: !process.env.DISPLAY,
        defaultViewport: null,
        args: ['--window-size=1280,720', '--disable-background-networking', '--disable-sync'],
        timeout: 75000,
    });
    try {
        const [page] = await browser.pages();
        let firebase = 0, google = 0;
        page.on('request', request => {
            const url = new URL(request.url());
            if (url.pathname.includes('/firebasejs/')) firebase++;
            if (url.hostname === 'accounts.google.com' && url.pathname === '/gsi/client') google++;
        });
        await page.evaluateOnNewDocument(() => {
            addEventListener('flutter-first-frame', () => { window.frameMs = performance.now(); }, { once: true });
        });
        const launch = Math.round(performance.now() - start);
        await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 140000 });
        await page.waitForFunction(() => window.frameMs && performance.getEntriesByType('resource')
            .some(r => r.name.endsWith('/logo.png') && r.responseEnd > 0), { timeout: 140000 });
        // Allow late SDK requests without changing the recorded event times.
        await new Promise(resolve => setTimeout(resolve, 500));
        const metrics = await page.evaluate(() => {
            const entries = performance.getEntriesByType('resource');
            const loaded = suffix => entries.some(r => r.name.endsWith(suffix));
            const wasm = loaded('/main.dart.wasm') && loaded('/skwasm.wasm');
            const js = loaded('/main.dart.js') && loaded('/canvaskit.wasm');
            if (wasm === js) throw Error('Ambiguous Flutter renderer');
            return [
                wasm ? 'skwasm' : 'CanvasKit', Math.round(window.frameMs),
                Math.round(entries.find(r => r.name.endsWith('/logo.png')).responseEnd),
                window.crossOriginIsolated,
            ];
        });
        const [renderer, frame, logo, isolated] = metrics;
        return [renderer, launch, frame, logo, firebase, google, isolated];
    } finally {
        await browser.close();
    }
}

async function main() {
    const [count, ...folders] = process.argv.slice(2);
    if (!process.env.CHROME_BIN || !/^[1-9][0-9]*$/.test(count) || ![1, 2].includes(folders.length)) {
        throw Error('Set CHROME_BIN and run node tests/startup.cjs COUNT DUAL_DIR [JS_DIR]');
    }
    const servers = folders.map(fixture);
    try {
        for (const server of servers) {
            server.listen(0, '127.0.0.1');
            await once(server, 'listening');
        }
        console.log('trial,run,renderer,launch_to_navigation_ms,navigation_to_first_frame_ms,navigation_to_logo_response_ms,firebase_sdk_requests,google_signin_requests,cross_origin_isolated');
        for (let run = 0; run < Number(count); ++run) {
            const order = Array.from(servers.keys());
            if (run % 2) order.reverse();
            for (const i of order) {
                const trial = i ? 'js' : 'both';
                try {
                    const values = await measure('http://127.0.0.1:' + servers[i].address().port + '/');
                    console.log([trial, run, ...values].join(','));
                } catch (error) {
                    console.error(trial, run, error.name, error.message);
                    process.exitCode = 1;
                }
            }
        }
    } finally {
        servers.forEach(server => server.close());
    }
}

main().catch(error => { console.error(error.message); process.exitCode = 1; });
