/* Optional keyboard replay. Use the same installed Playwright and Chromium as ui-smoke.cjs.
   Point STUDIO_ROOT at a source checkout or STUDIO_PYZ at a portable program. */
const {spawn} = require('node:child_process')
const {createInterface} = require('node:readline')
const {readFileSync} = require('node:fs')
const path = require('node:path')
const assert = require('node:assert/strict')
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const root = path.resolve(process.env.STUDIO_ROOT || path.join(__dirname, '..'))
const runner = process.env.STUDIO_PYZ ? ['-I', path.resolve(process.env.STUDIO_PYZ)] : ['-B', '-m', 'studio']
const host = spawn(process.env.PYTHON || 'python3', [...runner, 'serve'], {
  cwd: root, stdio: ['ignore', 'pipe', 'inherit']
})
const lines = createInterface({input: host.stdout})
async function start() {
  for await (const line of lines) if (line.startsWith('http://127.0.0.1:')) return line
  throw Error('Local service did not start')
}

let browser
async function replay() {
  const url = await start()
  const origin = new URL(url).origin
  browser = await chromium.launch({channel:'chromium', headless:true,
    executablePath:process.env.STUDIO_CHROMIUM_PATH || undefined,
    args:['--disable-background-networking','--use-mock-keychain','--disable-sync']})
  const width = 320
  const page = await browser.newPage({viewport:{width, height:720}})
  await page.route('**/*', route => new URL(route.request().url()).origin === origin
    ? route.continue() : route.abort())
  page.setDefaultTimeout(10000)
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  const find = selector => page.locator(selector)
  const enter = selector => find(selector).press('Enter')
  async function submit(selector, focus) {
    await enter(selector)
    await find(focus + ':focus, #error:focus').waitFor()
    assert.equal(await find('#error').isHidden(), true, await find('#error').textContent())
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), focus)
  }
  const findings = []
  const expect = (ok, issue) => { if (!ok) findings.push(issue) }
  const started = performance.now()
  await page.goto(url)
  await submit('#demo', '#pickTitle')
  const demo = find('#demoHelp')
  expect(await demo.isVisible() && /3/.test(await demo.textContent()), 'No three-file example guidance in Chinese')
  await enter('#language')
  expect(await demo.isVisible() && /3/.test(await demo.textContent()), 'No three-file example guidance in English')
  assert.equal(await find('#fileRows :checked').count(), 0)
  const choices = find('#fileRows input:enabled')
  assert.equal(await choices.count(), 3)
  await find('#scope').focus()
  for (const box of await choices.all()) {
    await page.keyboard.press('Tab')
    assert.ok(await box.evaluate(el => {
      const rect = el.getBoundingClientRect()
      return el === document.activeElement && document.elementFromPoint(rect.x+8, rect.y+8) === el
    }), 'An eligible checkbox was skipped or obscured')
    await page.keyboard.press('Space')
    assert.ok(await box.isChecked())
  }
  await submit('#preview', '#reviewTitle')
  for (const state of ['match', 'different', 'missing']) {
    assert.equal(await find('#previewInfo td .' + state).count(), 1)
  }
  const first = await find('#out').inputValue()
  await submit('#packForm button', '#packedTitle')
  await enter('#check')
  const zip = await find('#package').inputValue()
  const proof = first + '-proof'
  await find('#verifyOut').fill(proof)
  await submit('#verifyForm button', '#verdict')
  assert.match(await find('#verdict').textContent(), /Drift/)
  const firstMs = Math.round(performance.now() - started)
  const report = path.join(proof, 'report.json')
  assert.ok((await find('#verifyInfo').textContent()).includes(report))
  const saved = [zip, report].map(file => readFileSync(file))
  const repeated = page.waitForResponse(response => response.url() === origin + '/api/verify')
  await enter('#verifyForm button')
  const repeatStatus = (await repeated).status()
  await find('#verdict:focus, #error:focus').waitFor()
  expect(repeatStatus === 200 && await find('#verifyOut').inputValue() === '',
    'Repeating verification reuses the saved report folder')
  await enter('#sendTab')
  await enter('#back')
  assert.equal(await find('#fileRows :checked').count(), 3)
  for (const box of (await choices.all()).slice(1)) await box.press('Space')
  await submit('#preview', '#reviewTitle')
  assert.equal(await find('#previewInfo td .match').count(), 1)
  expect(await find('#out').inputValue() === '', 'Revised export proposes a used folder')
  await find('#out').fill(first + '-revision')
  await enter('#edit')
  await submit('#preview', '#reviewTitle')
  assert.equal(await find('#out').inputValue(), first + '-revision', 'Lost an unsubmitted destination')
  await submit('#packForm button', '#packedTitle')
  await enter('#check')
  await submit('#verifyForm button', '#verdict')
  assert.equal(await find('#verdict').textContent(), 'Match')
  assert.deepEqual([zip, report].map(file => readFileSync(file)), saved)
  await enter('#sendTab')
  await find('#receiver').fill('')
  await submit('#scanButton', '#pickTitle')
  assert.ok(await demo.isHidden(), 'Example guidance leaked into a manual source-only scan')
  assert.equal(await find('#fileRows :checked').count(), 0)
  assert.equal(await find('#out').inputValue(), '')

  await enter('#language')
  async function checkHint(field, form, message) {
    await find(field).fill(first + '-missing' + (field === '#package' ? '.zip' : ''))
    await enter(form)
    await find('#error:focus').waitFor()
    expect((await find('#error').textContent()).includes(message), 'Missing Chinese hint for ' + field)
  }
  await checkHint('#receiver', '#scanButton', '接收工作区')
  await find('#receiver').fill('')
  await checkHint('#source', '#scanButton', '源工作区')
  await enter('#receiveTab')
  await checkHint('#package', '#verifyForm button', '交接包 ZIP')
  console.log(JSON.stringify({browser:browser.version(), width, firstMs,
    totalMs:Math.round(performance.now()-started), repeatStatus, findings, errors}))
  assert.deepEqual([...findings, ...errors], [])
}
replay().catch(error => { console.error(error); process.exitCode = 1 }).finally(async () => {
  if (browser) await browser.close()
  host.kill('SIGINT')
})
