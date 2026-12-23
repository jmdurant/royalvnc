// Exercise the guest's page on loopback without opening an employee session.
'use strict';
const assert = require('node:assert/strict');
const {execFileSync} = require('node:child_process');
const http = require('node:http');
const puppeteer = require('puppeteer-core');

async function run() {
    const body = execFileSync('python3', ['-B', '-c', [
        'from pilot.application_bundle import render',
        'from pathlib import Path',
        'import sys',
        'sys.stdout.buffer.write(render(Path("pilot/application_status.html").read_bytes(), "Workspace & status"))'
    ].join('\n')]);
    let available = true;
    const calls = [];
    const server = http.createServer((req, res) => {
        calls.push([req.method, req.url, req.headers.cookie]);
        res.writeHead(available ? 200 : 503, {'Content-type': 'text/html'});
        res.end(body);
    });
    await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
    let browser;
    try {
        browser = await puppeteer.launch({executablePath: process.env.CHROME_BIN, headless: true});
        const page = await browser.newPage();
        const errors = [];
        page.on('pageerror', err => errors.push(err.name));
        const origin = 'http://127.0.0.1:' + server.address().port;
        await page.setRequestInterception(true);
        page.on('request', req => {
            if (req.url() === origin + '/favicon.ico') return req.abort();
            if ([origin + '/', origin + '/index.html'].includes(req.url())) return req.continue();
            errors.push('Unapproved request');
            return req.abort();
        });
        const wait = text => page.waitForFunction(t => document.querySelector('#result').textContent === t &&
            !document.querySelector('#refresh').disabled, {timeout: 6000}, text);
        await page.setViewport({width: 1280, height: 720});
        await page.goto(origin);
        await wait('Responding');
        assert.equal(await page.title(), 'Workspace & status');
        const help = await page.$eval('main > small', el => el.innerText);
        assert.match(help, /Switch tabs.*My applications/);
        assert.doesNotMatch(help, /end this session and reopen/i);
        assert.equal(await page.$eval('#size', el => el.textContent), '1280 × 720');
        await page.setCookie({name:'test', value:'demo',url:origin});
        available = false;
        await page.click('#refresh');
        await wait('Unavailable');
        available = true;
        await page.focus('#refresh');
        assert(await page.$eval('#refresh', button => document.activeElement === button));
        await page.keyboard.press('Enter');
        await wait('Responding');
        await page.setViewport({width: 390, height: 844});
        await page.waitForFunction(() => document.querySelector('#size').textContent === '390 × 844');
        assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
        assert.deepEqual(calls, [['GET','/',undefined], ...Array(3).fill(['HEAD','/index.html',undefined])]);
        assert.deepEqual(errors, []);
        console.log('PASS Chrome status page, keyboard retry, unavailable and recovery, resize, local requests without cookies');
    } finally {
        if (browser) await browser.close();
        server.close();
    }
}
run().catch(error => {console.error(error.message);process.exitCode=1;});
