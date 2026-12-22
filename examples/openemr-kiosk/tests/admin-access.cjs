// Exercise the operator controls only in a disposable, two-provider session.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const puppeteer = require('puppeteer-core');

async function run() {
    const action = process.argv[2];
    assert(['suspend', 'stage-removal'].includes(action));
    const url = fs.readFileSync(0, 'utf8').trim();
    const origin = new URL(url).origin;
    assert.equal(new URL(url).hostname, '127.0.0.1');
    const browser = await puppeteer.launch({headless: true, executablePath: process.env.CHROME_BIN});
    try {
        const page = await browser.newPage();
        const errors = [];
        page.on('pageerror', () => errors.push('script'));
        await page.setRequestInterception(true);
        page.on('request', req => {
            if (new URL(req.url()).origin === origin) return req.continue();
            errors.push('external');
            return req.abort();
        });
        const loaded = () => page.waitForSelector('#board:not([hidden])');
        const prepare = async () => {
            await loaded();
            assert.equal(page.url(), origin+'/');
            assert(await page.$eval('#review', n => n.hidden));
            const emails = await page.$$eval('#cards .list strong', nodes => nodes.map(n=>n.textContent));
            assert(emails.length === 2 && emails.every(e => e.endsWith('.invalid')) && emails[0] !== emails[1]);
            const button = '#cards article:first-child button.caution';
            assert.equal(await page.$eval(button,n=>n.textContent),
                action==='suspend' ? 'Review suspension' : 'Review removal');
            await page.click(button);
            await page.waitForSelector('#confirm:not([hidden])');
            assert.equal(await page.$eval('#who',n=>n.textContent), emails[0]);
            if (action==='stage-removal') {
                assert.match(await page.$eval('#impact', n=>n.textContent), /separate clinic migration/);
            }
            assert.equal(await page.$$eval('#targets li',n=>n.length), 1);
            assert(await page.$eval('#apply',n=>n.disabled));
            return emails;
        };
        await page.goto(url);
        const [target, other] = await prepare();
        for (const width of [320,390,768,1024,1440]) {
            await page.setViewport({width, height:850});
            assert(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth));
        }
        await page.type('#match', other);
        assert(await page.$eval('#apply', n=>n.disabled));
        await page.click('#cancel');
        await prepare();
        assert.equal(await page.$eval('#match', n=>n.value), '');
        await page.type('#match', target);
        assert(await page.$eval('#apply', n=>!n.disabled));
        await page.click('#apply');
        const expected = action==='suspend' ? 'Access suspended for 1 desktop.' : 'Removal staged';
        await page.waitForFunction(text=>document.querySelector('#notice').textContent.startsWith(text),
            {timeout:9000},expected);
        assert(await page.$eval('#match', n=>!n.value));
        if (action==='stage-removal') {
            assert.match(await page.$eval('#notice', n=>n.textContent), /primary clinic migration/);
        }
        await page.click('#refresh');
        await loaded();
        assert.deepEqual(await page.$$eval('#cards .pill', nodes=>nodes.map(n=>n.textContent)),
            ['Suspended', 'Assigned']);
        assert.deepEqual(errors, []);
        console.log('PASS Chrome confirmation, cancel, wrong account, refresh and redaction for',action);
    } finally {
        await browser.close();
    }
}
run().catch(error=>{
    console.error('Operator check failed',error.name,error.stack.split('\n').filter(s=>s.includes('admin-access.cjs:')).slice(-1));
    process.exitCode=1;
});
