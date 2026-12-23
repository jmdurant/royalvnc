// Drive the local operator UI. Standard input is private. Print counts only.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const puppeteer = require('puppeteer-core');

async function check() {
    const credentialing=process.argv[2]==='credentialing';
    const preparing=credentialing || process.argv[2]==='register';
    const onboarding=preparing || process.argv[2]==='onboard';
    const timeout=onboarding?10000:70000;
    const url = fs.readFileSync(0, 'utf8').trim();
    const origin = new URL(url).origin;
    const browser = await puppeteer.launch({headless:true, executablePath:process.env.CHROME_BIN});
    try {
        const page = await browser.newPage();
        const errors = [];
        page.on('pageerror', () => errors.push('script'));
        const responses=[];
        if(preparing)page.on('response',r=>{
            if(r.request().method()==='POST')responses.push(r.text());
        });
        await page.setRequestInterception(true);
        page.on('request', req => {
            if (new URL(req.url()).origin === origin) return req.continue();
            errors.push('external');
            return req.abort();
        });
        await page.goto(url);
        await page.waitForSelector('#board:not([hidden])', {timeout});
        assert.equal(page.url(),origin+'/');
        assert(await page.$eval('#save', b=>b.disabled));
        assert(await page.$$eval('#staff .person', nodes=>nodes.length>0));
        assert(await page.$$eval('#cards article', nodes=>nodes.length>=2));
        assert(await page.$eval('#cards article', n=>!n.querySelector('select')));
        if (onboarding) {
            assert(await page.$$eval('#staff strong', nodes=>nodes.every(n=>n.textContent.endsWith('.invalid'))));
            assert.equal(await page.$eval('#mode', n=>n.textContent),'Onboarding');
        }
        const role='select[id^="group-"]', user='select[id^="user-"]';
        const choose=async selector=>{
            const value=await page.$eval(selector,s=>s.options[1].value);
            await page.select(selector,value);
        };
        if(credentialing) {
            assert.deepEqual(await page.$eval(role,n=>Array.from(n.options).slice(1).map(o=>o.value)),['Administrators']);
            assert.match(await page.$eval('#cards',n=>n.textContent),/Credentialing/);
            await choose(role);
            assert.deepEqual(await page.$eval(user,n=>Array.from(n.options).slice(1).map(o=>o.textContent)),['two@example.invalid']);
            await page.select(role,'');
            console.log('PASS Chrome offers Credentialing only to the non-provider administrator');
        }
        if(onboarding) {
            for(const hint of ['turn on Google two-step','administrator to enforce two-step']){
                await choose(role);
                await choose(user);
                const employee=await page.$eval(user,n=>n.selectedOptions[0].textContent);
                await page.click('#save');
                await page.waitForFunction(()=>!document.querySelector('#refresh').disabled,{timeout});
                const message=await page.$eval('#notice',n=>n.textContent);
                assert(message.startsWith('Plan not saved.') && message.includes(hint) && message.includes(employee));
                assert(await page.$eval('#onboard',n=>n.hidden));
                await page.click('#refresh');
                await page.waitForSelector('#board:not([hidden])',{timeout});
            }
            console.log('PASS Chrome missing Google enrollment and enforcement both refused before staging');
        }
        assert(await page.$eval(user,n=>n.disabled));
        await choose(role);
        assert(await page.$eval('#save',b=>b.disabled));
        await choose(user);
        await page.click('input[type=checkbox]');
        assert.match(await page.$eval('#changes',n=>n.textContent),/Warm start/);
        await page.select(role,'');
        assert(await page.$eval('#save',b=>b.disabled));
        assert(await page.$eval(user,n=>n.disabled && !n.value));
        await choose(role);
        await choose(user);
        if(onboarding)await page.click('input[type=checkbox]');
        for(const width of [320,390,768,1024,1440]) {
            await page.setViewport({width,height:930});
            assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
            assert(await page.$eval('#changes',n=>n.children.length===1));
        }
        if(process.env.DOD_FIXTURE_SCREENSHOT) {
            // Only a synthetic fixture may be captured.
            assert(await page.$$eval('#staff strong, #cards .list strong, #changes p',
                nodes=>nodes.every(n=>n.textContent.endsWith('@example.invalid'))));
            await page.screenshot({path:process.env.DOD_FIXTURE_SCREENSHOT,fullPage:true});
        }
        await page.click('#save');
        await page.waitForFunction(()=>!document.querySelector('#refresh').disabled,{timeout});
        assert(await page.$eval('#notice',n=>n.textContent.startsWith('Plan saved')));
        assert(await page.$eval('#board',n=>n.hidden && !n.querySelector('#staff strong')));
        if(onboarding) {
            const staged = await page.$eval('#notice',n=>n.textContent.match(/[a-f0-9]{24}/)[0]);
            assert(await page.$eval('#onboard',n=>!n.hidden));
            assert.equal(await page.$$eval('#additions li',nodes=>nodes.length),1);
            assert.match(await page.$eval('#additions',n=>n.textContent),/Warm start/);
            assert.equal(await page.$eval('#new-clients',n=>!n.hidden),preparing);
            if(preparing)assert.match(await page.$eval('#new-clients',n=>n.textContent),/disabled client.*VM [0-9]+/);
            for(const width of [320,390,768,1024,1440]) {
                await page.setViewport({width,height:930});
                assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
            }
            await page.click('#stage');
            await page.waitForFunction(()=>!document.querySelector('#refresh').disabled,{timeout:15000});
            assert(await page.$eval('#notice',(n,id)=>n.textContent.includes('Roster staged · roster-'+id),staged));
            assert(await page.$eval('#onboard',n=>n.hidden && !n.querySelector('li')));
            if(preparing){
                const replies=await Promise.all(responses);
                assert(replies.length>=7 && replies.every(r=>!/"(secret|client|uuid|callback|staffEmail)"\s*:|[A-Za-z0-9_-]{86}/.test(r)));
                console.log("PASS Chrome confirmed disabled client with credential-free responses");
            }
            console.log("PASS Chrome staged private roster after confirmation, five widths");
        } else assert(await page.$eval('#onboard',n=>n.hidden));
        await page.click('#refresh');
        await page.waitForSelector('#board:not([hidden])',{timeout});
        assert(await page.$eval('#save',b=>b.disabled));
        await page.reload();
        assert(await page.$eval('#board',n=>n.hidden && !n.querySelector('#staff strong')));
        assert.equal(errors.length,0);
        console.log("PASS private review, five widths, selection reset, save, fresh inventory, reload privacy");
    } finally {
        await browser.close();
    }
}
check().catch(error=>{console.error('Review failed',error.name,error.stack.split('\n').filter(s=>s.includes('admin-view.cjs:')).slice(-1)); process.exitCode=1;});
