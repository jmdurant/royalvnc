// Render the real broker pages with a synthetic account. Never contact a live host.
const assert = require('node:assert/strict');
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

const [home, clinical, application] = Object.keys(data);
async function check(browser, width) {
    const context = await browser.createBrowserContext();
    try {
        const page = await context.newPage();
        const errors = [], calls = [];
        await page.setViewport({width, height:740});
        page.on('pageerror', err => errors.push(err.message));
        await page.setRequestInterception(true);
        page.on('request', req => {
            const url = new URL(req.url());
            if (req.method() === 'GET') {
                if (data[req.url()]) return req.respond(data[req.url()]);
                if (url.pathname === '/favicon.ico') return req.abort();
                if (url.origin === new URL(application).origin && url.pathname === '/')
                    return req.respond({status:200,contentType:'text/html',body:'<main>Viewer fixture</main>'});
            } else if (req.method() === 'POST' && url.origin === new URL(application).origin) {
                calls.push(url.pathname);
                if (['/workspace/wake','/open/ready','/open/end'].includes(url.pathname))
                    return req.respond({status:204});
                if (url.pathname === '/open/begin') return req.respond({status:200,contentType:'application/json',
                    body:JSON.stringify({handoff:false,remaining:600,resumed:false,session:'fixture',token:'fixture'})});
            }
            errors.push(url.pathname);
            return req.abort();
        });
        await page.goto(home);
        assert.deepEqual(await page.$$eval('a', links => links.map(l => [l.textContent.trim(),l.href])),
            [['OpenEMR', clinical], ['Billing & Reports', application]]);
        assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
        assert(await page.$$eval('nav a', links => links.every(l => l.getBoundingClientRect().height >= 44)));
        if (process.env.LAUNCHER_SCREENSHOTS) await page.screenshot({
            path:path.join(process.env.LAUNCHER_SCREENSHOTS,'applications-'+width+'.png')});
        await page.keyboard.press('Tab');
        assert.equal(await page.evaluate(() => document.activeElement.href),clinical);
        await Promise.all([page.waitForNavigation(), page.keyboard.press('Enter')]);
        assert.equal(page.url(),clinical);
        assert.equal(await page.title(),'OpenEMR workspace');
        await page.goto(home);
        await Promise.all([page.waitForNavigation(),page.click('nav a:nth-child(2)')]);
        assert.equal(page.url(),application);
        assert.equal(await page.title(),'Billing & Reports workspace');
        assert.deepEqual(calls,[]);
        await page.click('#begin');
        await page.waitForSelector('iframe',{visible:true,timeout:5000});
        assert.deepEqual(calls,['/workspace/wake','/open/ready','/open/begin']);
        assert(await page.$eval('#media',element=>element.hidden));
        assert.match(await page.$eval('iframe',el=>el.allow),/camera 'none'; microphone 'none'/);
        await page.click('#end');
        await page.waitForFunction(() => document.querySelector('h1').textContent==='Your desktop is closed',
            {timeout:5000});
        assert.match(await page.$eval('#notice',el=>el.textContent), /Billing & Reports/);
        assert.equal(calls.at(-1),'/open/end');
        assert.deepEqual(errors,[]);
        console.log('PASS',width,'px chooser, keyboard, clinical page, screen-only application launch and logout');
    } finally { await context.close(); }
}

(async()=>{
    const browser=await puppeteer.launch({executablePath:process.env.CHROME_BIN,headless:true});
    try {
        for (const width of [320,390,1024]) await check(browser,width);
    } finally {await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});
