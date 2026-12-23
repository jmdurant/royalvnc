// Render the real broker pages with a synthetic account. Never contact a live host.
const assert = require('node:assert/strict');
const http = require('node:http');
const path = require('node:path');
const {execFileSync} = require('node:child_process');
const puppeteer = require('puppeteer-core');

const data = JSON.parse(execFileSync(process.env.PYTHON_BIN || 'python3',
    ['-B', '-c', `
import json, sys
sys.path.insert(0, "tests")
from test_catalog import CatalogTests, ENTRY, LOCAL, PROXY, request
fixture = CatalogTests()
try:
    fixture.setUp()
    documents = {}
    def add(url, result):
        status, headers, body = result
        assert status == 200
        documents[url] = dict(status=status, headers=headers, body=body.decode())
    add("https://"+ENTRY+"/", fixture.entry())
    for desk in (LOCAL,fixture.office):
        add("https://"+desk.host+"/workspace",
            request(fixture.app,desk,"/",REMOTE_ADDR=PROXY,REQUEST_METHOD="GET"))
    fixture.provider.ready.assert_not_called()
    print(json.dumps(documents))
finally:
    fixture.doCleanups()
`], {cwd:path.join(__dirname, '..'),encoding:'utf8'}));

// Navigation to a new tab starts before page-level request interception.
// Serve each rendered document on its own ephemeral loopback origin.
async function check(browser, width) {
    const context = await browser.createBrowserContext();
    const servers = [], errors = [], calls = [];
    try {
        const documents = Object.entries(data);
        const destinations = [];
        for (const [original, doc] of documents) {
            const server = http.createServer((req, res) => {
                const route = req.url;
                const reply = (code, body = '', headers = {}) => {
                    res.writeHead(code, headers);
                    res.end(body);
                };
                if (req.method === 'GET') {
                    if (route === new URL(original).pathname) {
                        let body = doc.body;
                        if (original === documents[0][0]) {
                            documents.forEach(([url], i) => { body = body.replaceAll(url, destinations[i]); });
                        }
                        const headers = {...doc.headers, 'Content-Length': Buffer.byteLength(body)};
                        return reply(200, body, headers);
                    }
                    if (route === '/favicon.ico') return reply(204);
                    if (route === '/' && original === documents[2][0])
                        return reply(200, '<main>Viewer fixture</main>', {'Content-Type':'text/html'});
                } else if (req.method === 'POST' && original === documents[2][0]) {
                    calls.push(route);
                    if (['/workspace/wake','/open/ready','/open/end'].includes(route)) return reply(204);
                    if (route === '/open/begin') return reply(200, JSON.stringify({
                        handoff:false,remaining:600,resumed:false,session:'fixture',token:'fixture'
                    }), {'Content-Type':'application/json'});
                }
                errors.push(route);
                reply(404);
            });
            servers.push(server);
            await new Promise((resolve,reject) => server.once('error',reject).listen(0,'127.0.0.1',resolve));
            destinations.push('http://127.0.0.1:' + server.address().port + new URL(original).pathname);
        }
        const [home, clinical, application] = destinations;
        const page = await context.newPage();
        await page.setViewport({width, height:740});
        const monitor = tab => tab.on('pageerror', err => errors.push(err.message));
        monitor(page);
        async function openTab(expected, click) {
            const [target] = await Promise.all([
                context.waitForTarget(t => t.type() === 'page' && t.url() === expected, {timeout:5000}),
                click(),
            ]);
            const tab = await target.page();
            monitor(tab);
            await tab.setViewport({width, height:740});
            await tab.waitForSelector('#begin',{visible:true,timeout:5000});
            assert.equal(await tab.evaluate(() => window.opener === null && document.referrer === ''), true);
            assert.equal(page.url(),home);
            return tab;
        }
        await page.goto(home);
        assert.deepEqual(await page.$$eval('a', links => links.map(l => [l.textContent.trim(),l.href])),
            [['OpenEMR', clinical], ['Billing & Reports', application]]);
        assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
        assert(await page.$$eval('nav a', links => links.every(l => l.getBoundingClientRect().height >= 44)));
        if (process.env.LAUNCHER_SCREENSHOTS) await page.screenshot({
            path:path.join(process.env.LAUNCHER_SCREENSHOTS,'applications-'+width+'.png')});
        await page.keyboard.press('Tab');
        assert.equal(await page.evaluate(() => document.activeElement.href),clinical);
        const clinic = await openTab(clinical, () => page.keyboard.press('Enter'));
        assert.equal(await clinic.title(),'OpenEMR workspace');
        await page.bringToFront();
        const app = await openTab(application, () => page.click('nav a:nth-child(2)'));
        assert.equal(await app.title(),'Billing & Reports');
        assert.equal(await app.$eval('h1', el => el.textContent),'Billing & Reports');
        const steps = tab => tab.$$eval('#progress li', items => items.filter(
            el => getComputedStyle(el).display !== 'none').map(el => el.innerText));
        assert.deepEqual(await steps(app), ['Start your computer','Connect to the desktop','Open your workspace']);
        assert((await steps(clinic)).includes('Check OpenEMR sign-in'));
        assert.equal((await context.pages()).length,3);
        assert.equal(clinic.url(),clinical);
        assert.deepEqual(calls,[]);
        await app.click('#begin');
        await app.waitForSelector('iframe',{visible:true,timeout:5000});
        assert.deepEqual(calls,['/workspace/wake','/open/ready','/open/begin']);
        assert(await app.$eval('#media',element=>element.hidden));
        assert.match(await app.$eval('iframe',el=>el.allow),/camera 'none'; microphone 'none'/);
        await app.click('#end');
        await app.waitForFunction(() => document.querySelector('h1').textContent==='Your desktop is closed',
            {timeout:5000});
        assert.match(await app.$eval('#notice',el=>el.textContent), /Billing & Reports/);
        assert.equal(await app.$eval('#begin',el=>el.textContent),'Open Billing & Reports');
        assert.equal(calls.at(-1),'/open/end');
        assert.equal(clinic.url(),clinical);
        assert.equal(page.url(),home);
        assert.equal(await page.$$eval('nav a',links=>links.length),2);
        assert.deepEqual(errors,[]);
        console.log('PASS',width,'px chooser, keyboard, two independent app tabs, screen-only application launch and logout');
    } finally {
        await context.close();
        for (const server of servers) server.close();
    }
}

(async()=>{
    const browser=await puppeteer.launch({executablePath:process.env.CHROME_BIN,headless:true});
    try {
        for (const width of [320,390,1024]) await check(browser,width);
    } finally {await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});
