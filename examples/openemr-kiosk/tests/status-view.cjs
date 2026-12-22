// Read the current supervisor snapshot in an isolated Chrome profile. No sign-in.
'use strict';
const assert = require('node:assert/strict');
const {pathToFileURL} = require('node:url');
const puppeteer = require('puppeteer-core');

async function check() {
    assert(process.argv[2], 'Pass the private OpenEMR Status.html snapshot');
    const browser = await puppeteer.launch({executablePath: process.env.CHROME_BIN, headless: true});
    try {
        const page = await browser.newPage();
        const errors = [];
        page.on('pageerror', error => errors.push(error.name));
        await page.setRequestInterception(true);
        const url = pathToFileURL(process.argv[2]).href;
        page.on('request', request => {
            if (request.url() === url) return request.continue();
            errors.push('External request');
            return request.abort();
        });
        await page.goto(url);
        const text = selector => page.$eval(selector, el => el.textContent);
        // The supervisor publishes health first and adds the background
        // checks on a later cycle. Require all four after the first write.
        const deadline = Date.now() + 60000;
        while (await page.evaluate(() => !data.certificates || !data.advisories || !data.storage || !data.employees)) {
            assert(Date.now() < deadline, 'Background reports still unavailable');
            await new Promise(resolve => setTimeout(resolve, 2000));
            await page.reload();
        }
        assert.match(await text('#title'), /^Desktop (running|asleep)$/);
        assert.equal(await text('#state'), '19 of 19 checks passed');
        await page.evaluate(() => { data.employees.roster_pending = true; render(); });
        assert.equal(await text('#title'), 'Sign-ins paused');
        assert.equal(await text('#state'), 'Roster review');
        assert.match(await text('#detail'), /assignments and routes/);
        await page.evaluate(() => { delete data.employees.roster_pending; render(); });
        await page.evaluate(() => {
            data.employees.maintenance = data.employees.assigned;
            render();
        });
        assert.equal(await text('#title'), 'Sign-ins paused');
        assert.equal(await text('#state'), 'Maintenance');
        assert.match(await text('#detail'), /All assigned desktops/);
        await page.evaluate(() => { data.employees.maintenance = 0; render(); });
        assert.match(await text('#cert'), /Controller/);
        if (await page.evaluate(() => data.local_controller)) {
            assert.match(await text('#startup'), /ControllerOn this Mac/);
            assert.match(await text('#cert'), /Browser · earliest expiry/);
            assert.match(await text('#cert'), /Renew them manually/);
            await page.evaluate(() => {
                const saved = {...data.certificates};
                Object.assign(data.certificates, {controller:now()+60*86400,proxy:now()+70*86400,browser:now()+4*86400});
                render();
                const warning = document.getElementById('cert').textContent.includes('Plan renewal');
                data.certificates = saved;
                render();
                if (!warning) throw new Error('Missing browser renewal warning');
            });
        }
        assert.match(await text('#audit'), /Upstream notices/);
        assert.match(await text('#audit'), /Desktops checked[1-8]/);
        await page.evaluate(() => {
            Object.assign(data.advisories, {desktops:2,live_inventories:2,live:true,kernels_tracked:2,
                scheduled:true,overdue:false,inventory_overdue:false,release_labelled:true,
                packages_checked:now(),upstream_checked:now(),inventory_collected:now(),
                kev_matches:0,fixable_matches:0,running_kernel_fixable:0,running_kernel_kev:0,
                review:false,kernel_selections_matched:2,arm64_desktops:1,efi_grub_matched:1});
            render();
        });
        assert.match(await text('#audit'), /Booted expected kernel2 of 2/);
        assert.match(await text('#audit'), /Checks current/);
        assert.match(await text('#audit'), /Arm64 boot files match packages1 of 1/);
        await page.evaluate(() => { data.advisories.efi_grub_matched = 0; render(); });
        assert.match(await text('#audit'), /verify both EFI boot paths/);
        assert.match(await text('#audit'), /Review required/);
        await page.evaluate(() => { delete data.advisories.efi_grub_matched; delete data.advisories.arm64_desktops; render(); });
        assert.match(await text('#audit'), /Arm64 boot files match packagesCheck unavailable/);
        assert.match(await text('#audit'), /Review required/);
        await page.evaluate(() => {
            Object.assign(data.advisories, {arm64_desktops:0,efi_grub_matched:0});
            delete data.advisories.kernel_selections_matched; render();
        });
        assert.doesNotMatch(await text('#audit'), /Arm64 boot files/);
        assert.match(await text('#audit'), /Booted expected kernelCheck unavailable/);
        assert.match(await text('#audit'), /Review required/);
        await page.evaluate(() => { data.advisories.kernel_selections_matched = 1; render(); });
        assert.match(await text('#audit'), /Booted expected kernel1 of 2/);
        assert.match(await text('#audit'), /Check the booted version/);
        assert.match(await text('#audit'), /Review required/);
        await page.evaluate(() => {
            Object.assign(data.advisories, {desktops:2,live_inventories:1,live:false,kernels_tracked:1});
            render();
        });
        assert.match(await text('#audit'), /1 live · 1 cached/);
        assert.match(await text('#audit'), /Oldest inventory/);
        assert.match(await text('#audit'), /Booted kernels identified1 of 2/);
        assert.doesNotMatch(await text('#audit'), /Of those, on booted kernels/);
        await page.evaluate(() => {
            Object.assign(data.advisories, {kernels_tracked:2,running_kernel_fixable:2,running_kernel_kev:1});
            render();
        });
        assert.match(await text('#audit'), /Of those, on booted kernels2/);
        assert.match(await text('#audit'), /Booted kernel catalog matches1/);
        assert.doesNotMatch(await text('#audit'), /Checks current/);
        assert.match(await text('#storage'), /Mac volume hosting the VM/);
        assert.match(await text('#storage'), /Proxmox image storage/);
        assert.match(await text('#storage'), /GiB/);
        assert.match(await text('#employees'), /Desktop assignments\d+/);
        assert.match(await text('#warm'), /Tunnel connected\d+/);
        assert.match(await text('#warm'), /Can start now\d+/);
        assert.match(await text('#warm'), /Manager RAM available\d+ MiB/);
        assert.match(await text('#history'), /of \d+ samples/);
        assert.match(await text('#startup'), /Initial baseline|Restart observed/);
        for (const width of [1280, 900, 768, 390, 320]) {
            await page.setViewport({width, height: 700});
            assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
        }
        await page.evaluate(() => {
            data.employees = {checked:now(), assigned:3,approved:1,suspended:1,unavailable:1,
                running:2,selected:2,eligible:1,warm:1,maintenance:1};
            render();
        });
        assert.match(await text('#employees'), /Locally suspended1/);
        assert.match(await text('#employees'), /Under maintenance1/);
        assert.match(await text('#detail'), /Some desktops/);
        assert.match(await text('#employees .bad'), /^1$/);
        assert.match(await text('#warm .warn'), /^1$/);
        assert.match(await text('#warm'), /capacity unavailable/);
        await page.evaluate(() => {
            data.employees.running = 0;
            data.employees.warm = 0;
            data.employees.capacity = {startable:0, deferred:1, max_running:2,
                available_mib:2120, reserve_mib:1024};
            render();
        });
        assert.match(await text('#warm'), /Can start now0Deferred for capacity1/);
        assert.match(await text('#warm'), /2120 MiB/);
        assert.match(await text('#warm'), /1024 MiB/);
        await page.evaluate(() => {
            data.employees.checked = now()-180;
            render();
        });
        assert.match(await text('#employees'), /Awaiting/);
        assert.doesNotMatch(await text('#employees'), /Under maintenance/);
        assert.doesNotMatch(await text('#detail'), /Some desktops|can start on demand/);
        assert.doesNotMatch(await text('#warm'), /Eligible now/);
        assert.doesNotMatch(await text('#warm'), /Can start now|2120/);
        // Modify only this in-memory page to check fallback displays.
        await page.evaluate(() => {
            data.storage = {checked:now(),mac_mib:512,manager_mib:16384,reserve_mib:8192,low:true};
            render();
        });
        assert.match(await text('#storage'), /Low space/);
        assert.match(await text('#storage'), /0\.5 GiB/);
        assert.equal(await text('#state'), '19 of 19 checks passed');
        await page.evaluate(() => { data.storage.checked = now()-181; render(); });
        assert.match(await text('#storage'), /Awaiting/);
        assert.doesNotMatch(await text('#storage'), /GiB/);
        await page.evaluate(() => { data.vm = 'stopped'; render(); });
        assert.equal(await text('#title'), 'Desktop asleep');
        await page.evaluate(() => {
            data.proxy = {since:now()-100, samples:4, unknown:1, missing:1, last_missing:now()-50};
            data.startup = {started:now()-100, new_boot:true, attempts:2, seconds:39};
            render();
        });
        assert.match(await text('#history'), /2 of 4 samples/);
        assert.match(await text('#startup'), /Restart observed/);
        assert.match(await text('#startup'), /39 s after start/);
        assert.match(await text('#history'), /Last failed identity check/);
        assert.match(await text('#history'), /Manager checks unavailable/);
        assert.equal(await text('#state'), '19 of 19 checks passed');
        await page.evaluate(() => {
            data.groups['Desktop services']['Desktop broker'] = false;
            data.advisories.scheduled = false;
            data.certificates.controller = now()-10;
            render();
        });
        assert.equal(await text('#state'), '18 of 19 checks passed');
        assert.match(await text('#title'), /Check the workspace/);
        assert.match(await text('#cert'), /Certificate expired/);
        assert.match(await text('#audit'), /Check schedule/);
        await page.evaluate(() => {
            data.checked = now()-120;
            data.advisories.checked = now()-600;
            data.certificates = null;
            render();
        });
        assert.equal(await text('#title'), 'Status out of date');
        assert.doesNotMatch(await text('#checks'), /Passed/);
        assert.doesNotMatch(await text('#history'), /samples/);
        assert.doesNotMatch(await text('#startup'), /Restart observed/);
        assert.match(await text('#cert'), /Awaiting/);
        assert.match(await text('#audit'), /Awaiting/);
        await Promise.all([page.waitForNavigation(), page.click('#reload')]);
        assert.equal(await text('#state'), '19 of 19 checks passed');
        assert.deepEqual(errors, []);
        console.log('Operator page passed. Five widths, sleep, failure, expiry, stale data, refresh and local requests only.');
    } finally {
        await browser.close();
    }
}

check().catch(error => {
    console.error(error.name, error.message);
    process.exitCode = 1;
});
