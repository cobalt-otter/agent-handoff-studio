/* Optional acceptance with an installed Playwright and Chromium. No downloads. */
const {spawn} = require('node:child_process')
const {createInterface} = require('node:readline')
const path = require('node:path')
const fs = require('node:fs')
const assert = require('node:assert/strict')
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const root = path.resolve(__dirname, '..')
const output = process.argv[2]
const runner = process.env.STUDIO_PYZ ? ['-I', process.env.STUDIO_PYZ] : ['-B', '-m', 'studio']
const host = spawn(process.env.PYTHON || 'python3', [...runner, 'serve'], {cwd: root, stdio:['ignore','pipe','inherit']})
const lines = createInterface({input:host.stdout})
const start = async () => {
  for await (const line of lines) if (line.startsWith('http://127.0.0.1:')) return line
  throw Error('Local service did not start')
}
let browser
async function check() {
  const url = await start()
  const origin = new URL(url).origin
  browser = await chromium.launch({channel:'chromium', headless:true,
    executablePath:process.env.STUDIO_CHROMIUM_PATH || undefined,
    args:['--disable-background-networking','--use-mock-keychain','--disable-sync']})
  const context = await browser.newContext({viewport:{width:1340,height:940}})
  await context.route('**/*', route => new URL(route.request().url()).origin === origin
    ? route.continue() : route.abort())
  const errors = []
  const page = await context.newPage()
  page.setDefaultTimeout(8000)
  page.on('pageerror', error => errors.push(error.message))
  page.on('console', msg => { if (msg.text().includes('Content Security Policy')) errors.push(msg.text()) })
  const find = sel => page.locator(sel)
  const capture = async name => {
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true, name)
    if (output) await page.screenshot({path:path.resolve(output, name + '.png'),fullPage:true})
  }
  await page.goto(url)
  await capture('start')
  await page.keyboard.press('Tab')
  assert.equal(await page.evaluate(() => document.activeElement.className), 'skip')
  await find('#demo').focus()
  await page.keyboard.press('Enter')
  await find('#pickTitle').waitFor()
  assert.equal(await find('input[type=checkbox]:enabled').count(), 3)
  assert.equal(await find('input[type=checkbox]:disabled').count(), 4)
  await find('#scope').selectOption('selectable')
  assert.equal(await find('#fileRows tr').count(),3)
  for (const box of await find('#fileRows input').all()) {
    await box.focus()
    await page.keyboard.press('Space')
    assert.equal(await box.isChecked(), true)
  }
  assert.match(await find('#sourceInfo .folderTail').textContent(), /\/source$/)
  assert.match(await find('#receiverInfo .folderTail').textContent(), /\/receiver$/)
  await capture('selection')
  await find('#preview').click()
  await find('#reviewTitle').waitFor()
  assert.equal(await page.evaluate(() => document.activeElement.id), 'reviewTitle')
  assert.equal(await find('#previewInfo .comparisons tbody tr').count(),3)
  for (const state of ['match','missing','different']) assert.equal(await find('#previewInfo td .'+state).count(),1)
  await capture('review')
  await find('#packForm button').click()
  await find('#packedTitle').waitFor()
  await find('#check').click()
  const zip = await find('#package').inputValue()
  const digest = await find('#digest').inputValue()
  assert.match(digest,/^[a-f0-9]{64}$/)
  assert.ok(fs.existsSync(zip))
  await find('#language').click()
  assert.equal(await page.locator('html').getAttribute('lang'),'en')
  await find('#verifyForm button').click()
  await find('#verdict').waitFor()
  assert.match(await find('#verdict').textContent(),/Drift/i)
  const note = await find('#receiveNote').inputValue()
  assert.ok(note.includes(digest) && !note.includes('model.txt'))
  await capture('receiver')
  await find('#verifyInfo details').first().locator('summary').click()
  for (const width of [768,390,320]) {
    await page.setViewportSize({width,height:850})
    await capture('receiver-' + width)
    const row = find('#verifyInfo .comparisons tbody tr').first()
    if (width === 390 && output) await row.screenshot({path:path.resolve(output,'mobile-row.png')})
    assert.equal(await page.locator('input:visible,select:visible,textarea:visible').evaluateAll(
      nodes => nodes.every(node => node.labels?.length > 0 || !!node.getAttribute('aria-label'))),true)
    assert.equal(await find('#verifyInfo .comparisons').getByRole('row').count(),4)
  }
  await find('#digest').fill('1'.repeat(64))
  assert.equal(await find('#result').isHidden(),true)
  await find('#verifyForm button').click()
  await find('#error').waitFor()
  assert.match(await find('#error').textContent(), /SHA-256/)
  await find('#sendTab').click()
  await find('#back').click()
  await capture('mobile-files')
  await find('#fileRows input').first().focus()
  assert.equal(await find('#fileRows input').first().evaluate(el => {
    const rect = el.getBoundingClientRect()
    return document.elementFromPoint(rect.x + 6, rect.y + 6) === el
  }),true)
  if (output) await page.screenshot({path:path.resolve(output,'keyboard-focus.png')})
  await page.reload()
  await find('#demo').click()
  await find('#pickTitle').waitFor()
  await page.goto(origin + '/guide.html')
  assert.equal(await find('article').count(),2)
  await capture('guide')
  assert.deepEqual(errors,[])
  console.log(JSON.stringify({browser:browser.version(), widths:[1340,768,390,320], selection:3, excluded:4,
    states:['match','missing','different'], drift:true, hashMismatchRejected:true, keyboard:true,
    noHorizontalOverflow:true, languageSwitch:true, refresh:true, offlineGuide:true, errors:errors.length}))
}
check().catch(error => { console.error(error); process.exitCode=1 }).finally(async () => {
  if (browser) await browser.close()
  host.kill('SIGINT')
})
