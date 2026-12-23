// Run the actual bookmark page in fresh headless Chrome tabs. All HTTP responses
// (including the Selkies ping responder) are local fixtures. No clinic required.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const puppeteer = require('puppeteer-core');

const pageSource = fs.readFileSync(path.join(__dirname, '../launcher/launch.html'));
const viewer = (delay, dropAfter) => `<script>
  let pongs = 0;
  onmessage = event => {
    if (event.data.type === 'pagePing' && ++pongs <= ${dropAfter ?? Infinity}) setTimeout(() => parent.postMessage(
      {type:'pagePong', id:event.data.id, rtt_ms:2}, location.origin), ${delay});
  };
</script>`;
const origin = 'http://127.0.0.1:8765';
const authorize = 'https://clinic.example.invalid/oauth2/default/workspace-authorize';
const headers = {'Content-Security-Policy': "default-src 'none'; frame-ancestors 'none'; " +
    "base-uri 'none'; connect-src 'self'; frame-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'"};

async function test(browser, name, options, title, message) {
    const context = await browser.createBrowserContext();
    const page = await context.newPage();
    const entry = options.direct ? '/open' : '/workspace';
    const source = options.credentialing ? pageSource.toString().replace(
        '<html lang="en">', '<html lang="en" data-clinic-access="credentialing">') : pageSource;
    const requests = [], errors = [], statusTimes = [];
    let pending;
    page.on('pageerror', error => errors.push(error.message));
    await page.setViewport({width:options.phone ? 320 : 900, height:650});
    await page.setRequestInterception(true);
    page.on('request', async req => {
        const url = new URL(req.url());
        if ((options.first || options.streamLost) && req.isNavigationRequest() && req.url() === authorize) {
            return req.respond({status:200, contentType:'text/html', body:'Synthetic authorization page'});
        }
        if (url.origin !== origin) return req.abort();
        const route = url.pathname;
        const reply = (status, data) => req.respond({status, contentType:'application/json',
            body:data && JSON.stringify(data)});
        if (req.method() === 'GET') {
            if (route === entry) return req.respond({status:200, contentType:'text/html', headers, body:source});
            if (route === '/') return req.respond({status:200, contentType:'text/html',
                body:options.silent ? 'idle' : viewer(options.slowPong ? 1400 : 0, options.streamLost ? 1 : null)});
            return req.abort();
        }
        requests.push([route, req.headers()['x-dod-session']]);
        switch (route) {
            case '/workspace/wake': return reply(options.busy ? 429 : options.cold ? 202 : 204);
            case '/workspace/ready': return reply(204);
            case '/open/ready':
                if (options.retry && requests.filter(([r]) => r === route).length === 1) return reply(503);
                return req.respond({status:204, headers:{'X-DOD-Signin':'1'}});
            case '/workspace/approved':
                if (options.first || (options.streamLost && statusTimes.length)) return reply(403);
                if (options.unavailable) return reply(503);
                return reply(options.approvals?.shift() || 204);
            case '/workspace/signin':
                if (options.first || options.streamLost) return req.respond({status:200, contentType:'text/plain', body:authorize});
                errors.push('Unexpected sign-in');
                return req.abort();
            case '/workspace/bind': return reply(options.bind || 204);
            case '/open/begin': return reply(200, {session:'local', token:'example',
                remaining:options.seconds || 600, handoff:!options.direct});
            case '/workspace/access':
                if (options.late) {
                    pending = req;
                    return;
                }
                if (options.offline) return req.abort();
                if (options.revokeDuringCall && statusTimes.length) return reply(403);
                return reply(options.access || 204);
            case '/open/status':
                statusTimes.push(Date.now());
                return reply(options.status || 200, {remaining:600, handoff:options.handoff,
                    captureActive:options.capture, lastRelease:options.capture && statusTimes.length >= 2 ? '1' : null});
            case '/open/end': return reply(options.end);
            default: errors.push(route); return req.abort();
        }
    });
    try {
        await page.goto(origin + entry + (options.callback ? '#approved' : ''));
        if (!options.callback) {
            assert.equal(requests.length, 0);
            await page.click('#begin');
        }
        if (options.retry) {
            await page.waitForFunction(() => document.querySelector('#notice').textContent.includes('retrying'));
            assert.equal(await page.$eval('#progress li[aria-current]', el => el.textContent), 'Connect to the desktop');
            assert.equal(await page.$('iframe'), null);
        }
        if (options.busy) {
            await page.waitForSelector('#privacy', {visible:true,timeout:5000});
            assert.equal(await page.$eval('h1', el=>el.textContent),'Workspace is busy');
            assert.equal(await page.$eval('#begin', el=>el.textContent),'Try again');
            assert.equal(await page.$('iframe'), null);
            assert.deepEqual(requests, [['/workspace/wake','']]);
            options.busy = false;
            await page.click('#begin');
            await page.waitForSelector('iframe',{visible:true,timeout:5000});
            assert.equal(requests.filter(([route])=>route==='/workspace/wake').length,2);
            assert.deepEqual(errors,[]);
            console.log('PASS',name);
            return;
        }
        if (options.first || options.unavailable) {
            const expected = ['/workspace/wake','/open/ready','/workspace/approved'];
            if (options.first) {
                await page.waitForFunction(url => location.href === url, {}, authorize);
                expected.push('/workspace/signin');
            } else {
                await page.waitForSelector('#begin:not([disabled])', {visible:true});
                assert.match(await page.$eval('#notice', el => el.textContent), /check your sign-in/);
            }
            assert.deepEqual(requests.map(([route])=>route), expected);
            assert.deepEqual(errors, []);
            console.log('PASS', name);
            return;
        }
        if (options.cold) {
            await page.waitForSelector('#progress li[aria-current]', {visible:true});
            assert.equal(await page.$eval('#progress li[aria-current]', el => el.textContent), 'Start your computer');
            assert.equal(await page.$eval('#begin', el => el.hidden && el.disabled), true);
            assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
            if (options.leave) {
                await page.evaluate(() => window.dispatchEvent(new Event('pagehide')));
                await page.waitForSelector('#begin', {visible:true});
                await new Promise(resolve => setTimeout(resolve, 3200));
                assert.equal(await page.$('iframe'), null);
                assert.deepEqual(requests, [['/workspace/wake','']]);
                assert.deepEqual(errors, []);
                console.log('PASS', name);
                return;
            }
        }
        if (options.approvals) {
            await page.waitForSelector('#privacy', {visible:true});
            assert.equal(page.url(), origin + entry);
            assert.equal(await page.$eval('h1', el => el.textContent), title);
            assert.match(await page.$eval('#notice', el => el.textContent), message);
            assert.equal(await page.$eval('#begin', el => el.textContent), 'Try again');
            assert.equal(await page.$eval('#progress', el => el.hidden), true);
            assert.equal(await page.$('iframe'), null);
            assert.deepEqual(requests.map(([route])=>route), options.cold ?
                ['/workspace/approved','/workspace/wake','/workspace/ready','/open/ready','/workspace/approved'] :
                ['/workspace/approved']);
            assert.deepEqual(errors, []);
            console.log('PASS', name);
            return;
        }
        if (!options.bind) await page.waitForSelector('iframe', {visible:true});
        if (options.credentialing) {
            assert.equal(await page.$eval('#media',button=>button.hidden),true);
            assert.equal(await page.$eval('iframe',frame=>frame.dataset.media),'false');
            assert.match(await page.$eval('iframe',frame=>frame.allow),/camera 'none'; microphone 'none'/);
            assert.equal(await page.$eval('iframe',frame=>frame.title),'Remote Credentialing desktop');
            assert(requests.some(([route])=>route==='/workspace/bind'));
        }
        assert.equal(page.url(), origin + entry);
        if (options.handoff) {
            await page.waitForSelector('#login', {visible:true});
            assert.match(await page.$eval('#login', el => el.textContent), /Opening OpenEMR/);
        }
        if (options.handoff === 'delivered') {
            await page.waitForSelector('#login', {hidden:true});
            const marks = await page.evaluate(() => performance.getEntriesByType('mark').map(m => m.name));
            assert.deepEqual(marks.filter(n => n.startsWith('workspace-')),
                ['workspace-open', 'workspace-vm-ready', 'workspace-launcher-ready',
                    'workspace-bound', 'workspace-grant-observed']);
            assert.equal(requests.some(([r]) => r === '/open/end'), false);
        }
        if (options.late && !pending) await page.waitForRequest(req => req.url().endsWith('/workspace/access'));
        if (options.capture && !options.revokeDuringCall) {
            await page.waitForSelector('iframe[data-media="false"]', {timeout:22000});
            const elapsed = statusTimes[1] - statusTimes[0];
            assert.ok(elapsed >= (options.slowPong ? 3900 : 950) &&
                elapsed < (options.slowPong ? 6200 : 3000), 'capture status interval ' + elapsed);
            await page.waitForResponse(res => res.url().endsWith('/open/status'), {timeout:13000});
            assert.ok(statusTimes[2] - statusTimes[1] >= 3900, 'screen-only status ran early');
            assert.equal(requests.filter(([r]) => r === '/workspace/access').length, 3);
        }
        if (options.end && !options.bind && options.handoff !== 'failed') await page.click('#end');
        await page.waitForSelector('#privacy', {visible:true, timeout:40000});
        if (options.late) {
            const done = page.waitForResponse(res => res.url().endsWith('/workspace/access'));
            await pending.respond({status:403});
            await done;
        }
        await page.waitForNetworkIdle({idleTime:250});
        const ui = await page.evaluate(() => ({
            title:document.querySelector('h1').textContent,
            message:document.querySelector('#notice').textContent,
            stop:!document.querySelector('iframe') && document.querySelector('nav').hidden &&
                document.querySelector('#login').hidden && !document.querySelector('#begin').disabled,
            focus:document.activeElement.tagName,
            fits:document.documentElement.scrollWidth <= innerWidth
        }));
        if (options.retry) {
            assert.equal(requests.filter(([r]) => r === '/workspace/wake').length, 1);
            assert.equal(requests.filter(([r]) => r === '/open/ready').length, 2);
        }
        if (options.seconds) {
            assert.equal(ui.message.includes('fresh private window'), !options.direct);
            assert.equal(await page.$eval('#begin', el => el.textContent),
                options.direct ? 'Open desktop' : 'Try this window again');
        }
        assert.equal(ui.title, title, name);
        assert.match(ui.message, message);
        assert.ok(ui.stop && ui.fits, name);
        assert.equal(ui.focus, 'H1');
        assert.equal(requests.filter(([r]) => r === '/open/begin').length, 1);
        if (options.revokeDuringCall) {
            assert.equal(requests.filter(([r]) => r === '/workspace/access').length, 2);
            assert.equal(statusTimes.length, 1);
        }
        if (options.direct) assert.ok(requests.every(([r]) => r.startsWith('/open/')));
        if (options.access || options.offline || options.late) {
            assert.ok(requests.some(([r]) => r === '/workspace/access'));
            assert.ok(!requests.some(([r]) => r === '/open/status'));
        }
        if (options.end) assert.deepEqual(requests.at(-1), ['/open/end', 'local']);
        if (options.bind || options.handoff === 'failed') {
            assert.equal(requests.filter(([r]) => r === '/open/end').length, 1);
            assert.equal(await page.$eval('#begin', el => el.hidden), false);
            assert.equal(requests.filter(([r]) => r === '/workspace/signin').length, 0);
        }
        if (process.env.LAUNCHER_SCREENSHOTS) {
            await page.screenshot({path:path.join(process.env.LAUNCHER_SCREENSHOTS, name + '.png')});
        }
        if (options.streamLost) {
            // The launcher observed a delivered handoff. A later
            // transport connection alone must never reattach a clinical viewer.
            assert.equal(statusTimes.length, 1);
            assert.equal(await page.$eval('#begin', el => el.textContent), 'Try reconnecting');
            const before = requests.length;
            await page.click('#begin');
            await page.waitForFunction(url => location.href === url, {}, authorize);
            assert.deepEqual(requests.slice(before), [
                ['/workspace/wake', ''], ['/open/ready', ''], ['/workspace/approved', ''], ['/workspace/signin', ''],
            ]);
            assert.equal(requests.filter(([route]) => route === '/workspace/bind').length, 1);
            assert.equal(await page.$('iframe'), null);
        }
        if (options.reopen) {
            await page.click('#begin');
            await page.waitForSelector('iframe', {visible:true});
            assert.deepEqual(requests.filter(([r]) => r === '/open/begin'),
                [['/open/begin', ''], ['/open/begin', '']]);
            assert.equal(await page.$eval('#privacy', el => el.hidden), true);
        }
        assert.deepEqual(errors, []);
        console.log('PASS', name);
    } finally {
        await context.close();
    }
}

(async () => {
    const browser = await puppeteer.launch({executablePath:process.env.CHROME_BIN, headless:true});
    try {
        const ended = 'Your session has ended', lost = 'Connection interrupted';
        const cases = [
            ['capacity-retry', {busy:true, phone:true}],
            ['first-signin', {first:true}],
            ['approval-unavailable', {unavailable:true}],
            ['expired-before-wake', {callback:true, approvals:[403]}, 'Sign-in needs another try', /assigned Google/],
            ['expired-during-wake', {callback:true, cold:true, approvals:[204,403]}, 'Sign-in needs another try', /assigned Google/],
            ['left-during-wake', {cold:true, leave:true, phone:true}],
            ['cold-start', {cold:true, callback:true, phone:true, end:204}, 'Your desktop is closed', /Thanks/],
            ['bind-refused', {bind:403, end:204}, 'OpenEMR sign-in didn’t finish', /desktop is closed/],
            ['handoff-failed', {handoff:'failed', end:204, phone:true, reopen:true}, 'OpenEMR sign-in didn’t finish', /desktop is closed/],
            ['handoff-unconfirmed', {handoff:'failed', end:503}, 'Desktop disconnected', /couldn’t confirm/],
            ['credentialing', {credentialing:true, handoff:'delivered', end:204}, 'Your desktop is closed', /Thanks/],
            ['delivered', {handoff:'delivered', end:204}, 'Your desktop is closed', /Thanks/],
            ['goodbye', {end:204, reopen:true}, 'Your desktop is closed', /Thanks/],
            ['unconfirmed', {end:503}, 'Desktop disconnected', /couldn’t confirm/],
            ['timeout', {seconds:2, phone:true}, 'Your session timed out', /time limit/],
            ['direct-timeout', {seconds:2, direct:true}, 'Your session timed out', /time limit/],
            ['launcher-retry', {retry:true, end:204}, 'Your desktop is closed', /Thanks/],
            ['approval-expired', {callback:true, access:403, phone:true}, ended, /verify your access/],
            ['access-expired', {status:403, direct:true}, ended, /verify your access/],
            ['guest-ended', {status:410}, ended, /no longer active/],
            ['already-ended', {end:410}, ended, /no longer active/],
            ['service-down', {access:503}, lost, /network and VPN/],
            ['offline', {offline:true}, lost, /network and VPN/],
            ['late-denial', {end:204, late:true}, 'Your desktop is closed', /Thanks/],
            ['no-stream', {silent:true}, lost, /network and VPN/],
            ['stream-lost-after-grant', {streamLost:true, handoff:'delivered'}, lost, /network and VPN/],
            ['call-release', {capture:true, end:204}, 'Your desktop is closed', /Thanks/],
            ['call-slow-response', {capture:true, slowPong:true, end:204}, 'Your desktop is closed', /Thanks/],
            ['call-revoked', {capture:true, revokeDuringCall:true}, ended, /verify your access/],
        ];
        const results = await Promise.allSettled(cases.map(args => test(browser, ...args)));
        for (const [i, result] of results.entries()) {
            if (result.status === 'rejected') {
                console.error(cases[i][0], result.reason);
                process.exitCode = 1;
            }
        }
    } finally {
        await browser.close();
    }
})().catch(error => { console.error(error); process.exitCode = 1; });
