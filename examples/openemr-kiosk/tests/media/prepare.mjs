/** Export the pinned Jitsi media fixture to a fresh, disposable web root. */
import {execFileSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import {copyFileSync, mkdirSync, readFileSync, writeFileSync} from 'node:fs';
import {stripTypeScriptTypes} from 'node:module';
import {join} from 'node:path';

const [app, source, dest] = process.argv.slice(2);
if (!dest) throw Error('Expected OpenEMR checkout, lib-jitsi-meet checkout and new output path');
const revision = '9419dc17a6bf6fdd2b0db397e1fd1740773731e8';
const assets = new Map();
function verify(text, expected) {
    if (createHash('sha256').update(text).digest('hex') !== expected) {
        throw Error('Fixture version mismatch. Check browser-native/run.mjs and the source pins.');
    }
}
for (const [name, hash] of [
    ['Context', '3907079a821a127e6a42eadb65ba28e5e0d98a8634c0dba11ada39496a56bfff'],
    ['crypto-utils', 'a094f9ddb66f1b31ef6d3d59105a92af708214fef59f26eed49bb68405c01fc7'],
]) {
    const code = execFileSync('git', ['-C', source, 'show',
        revision + ':modules/e2ee/' + name + '.ts'], {encoding:'utf8'});
    verify(code, hash);
    assets.set(name + '.js', stripTypeScriptTypes(code).replace(
        "from './crypto-utils'", "from '/crypto-utils.js'"));
}
const browser = readFileSync(join(app, 'tvos-companion-rn/e2ee-harness/browser-native/browser.js'));
verify(browser, 'da7aca51600c6710647ca52f1cf67527b940b14966977f9c77f272c5354e17f1');
assets.set('browser.js', browser);
mkdirSync(dest);
for (const [name, code] of assets) writeFileSync(join(dest, name), code);
copyFileSync(new URL('./index.html', import.meta.url), join(dest, 'index.html'));
