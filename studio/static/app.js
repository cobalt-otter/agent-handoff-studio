'use strict'
const $ = id => document.getElementById(id)
const textNodes = [...document.querySelectorAll('[data-i]')].map(el => [el, el.textContent])
const pageSize = window.matchMedia('(max-width:640px)').matches ? 12 : 50
let en = false
let token = location.hash === '#main' ? '' : location.hash.slice(1)
if (token) history.replaceState(null, '', location.pathname)
try {
  if (token) sessionStorage.setItem('studio-token', token)
  else token = sessionStorage.getItem('studio-token')
  en = sessionStorage.getItem('studio-language') === 'en'
} catch { /* Storage is optional in private browsing. */ }

let scan, review, packed, result, busy, page = 0
let visibleFiles = []
const selection = new Map()
function t(key) {
  if (Object.hasOwn(labels, key)) return labels[key][Number(en)]
  if (Object.hasOwn(english, key)) return en ? english[key] : textNodes.find(([el]) => el.dataset.i === key)?.[1]
  return key
}
// File names, repository metadata, notes and service messages are always text.
function element(tag, value, style) {
  const el = document.createElement(tag)
  if (value != null) el.textContent = value
  if (style) el.className = style
  return el
}
function code(value) {
  const el = element('code', value)
  el.dir = 'ltr'
  return el
}
function bytes(value) {
  if (value == null) return '—'
  const units = ['B','KiB','MiB','GiB','TiB']
  let i = 0
  while (value >= 1024 && i < units.length - 1) { i++; value /= 1024 }
  return value.toLocaleString(en ? 'en-US' : 'zh-CN', { maximumFractionDigits: 2 }) + ' ' + units[i]
}
function detailList(entries) {
  const list = element('dl')
  for (const [key, value] of entries) {
    const item = element('dd')
    item.append(code(value ?? '—'))
    list.append(element('dt', key), item)
  }
  return list
}
function disclosure(title, child) {
  const el = element('details')
  el.append(element('summary', title), child)
  return el
}
function badge(text, tone = '') { return element('span', text, 'badge ' + tone) }
function announce(message) { $('announce').textContent = message }
function fail(message) {
  const rule = !en && errorHints.find(([pattern]) => pattern.test(message))
  const hint = rule ? rule[1] + '\n' : ''
  $('error').textContent = t('failed') + ' · ' + hint + message
  $('error').hidden = false
  $('error').focus()
}
async function post(action, body) {
  if (!token) throw new Error(t('noToken'))
  let response, data
  try {
    response = await fetch('/api/' + action, {
      method: 'POST', credentials: 'omit', redirect: 'error',
      headers: { 'Content-Type': 'application/json', 'X-Studio-Token': token },
      body: JSON.stringify(body)
    })
    data = await response.json()
  } catch { throw new Error(t('connection')) }
  if (!response.ok || data.error) throw new Error(data.error || t('connection'))
  return data
}
// Serialize requests to keep visible paths in sync with the exact snapshot under review.
async function action(key, task) {
  if (busy) return
  busy = true
  $('error').hidden = true
  $('progress').hidden = false
  $('progress').textContent = t(key)
  const active = document.activeElement
  const controls = [...document.querySelectorAll('input:enabled, button:enabled, select:enabled')]
  controls.forEach(el => { el.disabled = true })
  let focus
  try {
    focus = await task()
  } catch (error) { fail(error.message) }
  finally {
    controls.forEach(el => { el.disabled = false })
    $('progress').hidden = true
    busy = false
    if (scan && !review) updateActions()
    if (focus) $(focus).focus()
    else if ($('error').hidden) active.focus()
  }
}
function tab(receive) {
  $('error').hidden = true
  $('send').hidden = receive
  $('receive').hidden = !receive
  $('sendTab').setAttribute('aria-pressed', String(!receive))
  $('receiveTab').setAttribute('aria-pressed', String(receive))
}
$('sendTab').onclick = () => tab(false)
$('receiveTab').onclick = () => tab(true)

function repoInfo(id, repo) {
  const node = $(id)
  node.replaceChildren()
  if (!repo) return
  const info = element('div', null, 'row repo')
  const leaf = repo.root.split('/').slice(-2).join('/')
  const short = code('…/' + leaf)
  short.classList.add('folderTail')
  short.title = repo.root
  info.append(short, code(repo.branch || t('detached')), badge(repo.head?.slice(0, 12) || '—'))
  node.append(info, disclosure(t('details'), detailList([
    [t('root'), repo.root], ['HEAD', repo.head], ['Tree', repo.tree],
    ['.worktreeinclude', t(repo.include ? 'present' : 'absent')]
  ])))
}
function showTrees() {
  $('trees').replaceChildren()
  const trees = scan?.source.worktrees
  if (!trees?.length) return
  const list = element('ul')
  for (const tree of trees) {
    const item = element('li', null, 'row spread')
    const text = element('div')
    text.append(code(tree.path), element('div', [tree.branch || t('detached'), tree.head?.slice(0, 12)].join(' · '), 'muted'))
    item.append(text)
    if (tree.path !== scan.source.root && tree.path !== scan.receiver?.root) {
      const button = element('button', t('use'), 'secondary')
      button.type = 'button'
      button.onclick = () => {
        $('receiver').value = tree.path
        clearScan()
        $('scanForm').requestSubmit()
      }
      item.append(button)
    }
    list.append(item)
  }
  const treesInfo = disclosure(t('worktrees') + ' (' + trees.length + ')', list)
  treesInfo.append(element('p', t('copyRules')))
  $('trees').append(treesInfo)
}
function baseline(value) { return badge(t(value), value === 'different' ? 'warn' : value === 'same' ? 'good' : '') }
function showScan() {
  repoInfo('sourceInfo', scan?.source)
  repoInfo('receiverInfo', scan?.receiver)
  showTrees()
  $('baseline').replaceChildren()
  if (scan) {
    const state = !scan.receiver ? 'unchecked' : scan.source.head === scan.receiver.head ? 'same' : 'different'
    $('baseline').append(baseline(state), ' ', t('refresh'))
  } else $('baseline').textContent = t('roots')
  $('scanButton').textContent = t(scan ? 'scanAgain' : 'scan')
  $('intro').hidden = !!scan
  showStage()
}
function clearScan() {
  scan = review = packed = null
  selection.clear()
  visibleFiles = []
  $('demoHelp').hidden = true
  $('pickTitle').removeAttribute('aria-describedby')
  $('fileRows').replaceChildren()
  $('previewInfo').replaceChildren()
  $('packedInfo').replaceChildren()
  showScan()
}
async function runScan(example = false) {
  clearScan()
  scan = await post('scan', {source: $('source').value, receiver: $('receiver').value})
  if (example) {
    $('demoHelp').hidden = false
    $('pickTitle').setAttribute('aria-describedby', 'demoHelp')
  }
  $('search').value = ''
  $('kind').value = 'all'
  $('scope').value = 'any'
  page = 0
  showScan()
  announce($('fileCount').textContent)
  return 'pickTitle'
}
$('source').oninput = $('receiver').oninput = () => {
  if (scan) {
    clearScan()
    $('out').value = ''
  }
  $('error').hidden = true
}
$('scanForm').onsubmit = event => { event.preventDefault(); action('scanning', runScan) }
$('demo').onclick = () => action('demoBusy', async () => {
  const demo = await post('demo', {})
  for (const id of ['source','receiver','out']) $(id).value = demo[id]
  $('progress').textContent = t('scanning')
  return runScan(true)
})

function showStage() {
  $('selection').hidden = !scan || !!review
  $('review').hidden = !review || !!packed
  $('packed').hidden = !packed
  if (packed) showPackage()
  else if (review) showReview()
  else if (scan) {
    const count = scan.files.reduce((sum, file) => sum + Number(!file.blocked), 0)
    $('fileCount').textContent = [t('count'), scan.files.length, t('files'), '·', count, t('available')].join(' ')
    const oversize = scan.files.filter(file => file.blocked === 'oversize')
    if (oversize.length) {
      const total = oversize.reduce((sum, file) => sum + file.size, 0)
      $('fileCount').append(' · ', badge([oversize.length, t('large'), bytes(total)].join(' '), 'warn'))
    }
    filterFiles(false)
  }
}
function filterFiles(reset = true) {
  if (!scan) return
  const query = $('search').value.toLowerCase()
  const kind = $('kind').value
  const scope = $('scope').value
  visibleFiles = scan.files.filter(file => {
    if (kind !== 'all' && kind !== file.kind) return false
    if (scope === 'selectable' && file.blocked) return false
    if (scope === 'excluded' && !file.blocked) return false
    if (scope === 'selected' && !selection.has(file.path)) return false
    return !query || file.path.toLowerCase().includes(query)
  })
  if (reset) page = 0
  page = Math.min(page, Math.max(0, Math.ceil(visibleFiles.length / pageSize) - 1))
  showPage()
}
function updateActions() {
  const total = [...selection.values()].reduce((sum, file) => sum + file.size, 0)
  $('total').textContent = [t('selected'), selection.size, t('files'), '·', bytes(total)].join(' ')
  const over = selection.size > 256 || total > 1024 ** 3
  $('total').classList.toggle('caution', over)
  if (over) $('total').append(' · ', t('tooMuch'), ' ', t('limits'))
  $('clear').disabled = !selection.size
  $('preview').disabled = !selection.size || over
  $('previous').disabled = page === 0
  $('next').disabled = (page + 1) * pageSize >= visibleFiles.length
}
function cell(row, key, content) {
  const td = element('td')
  td.dataset.label = t(key)
  td.append(content)
  row.append(td)
  return td
}
function fileRow(file, index) {
  const row = element('tr')
  const label = element('label', null, 'path')
  const checkbox = element('input')
  checkbox.type = 'checkbox'
  checkbox.disabled = !!file.blocked
  checkbox.checked = selection.has(file.path)
  checkbox.setAttribute('aria-describedby', 'reason' + index)
  label.append(checkbox, code(file.path))
  cell(row, 'path', label)
  cell(row, 'kind', badge(t(file.kind), file.kind))
  const size = cell(row, 'size', bytes(file.size))
  if (file.size != null) size.title = file.size + ' B'
  const reason = cell(row, 'reason', '')
  reason.id = 'reason' + index
  function update() {
    row.classList.toggle('chosen', checkbox.checked)
    reason.textContent = file.blocked ? t('why_' + file.blocked) : t(checkbox.checked ? 'included' : 'unselected')
    if (file.blocked && file.blocked !== 'tracked') reason.className = 'caution'
  }
  checkbox.onchange = () => {
    if (checkbox.checked) selection.set(file.path, file)
    else selection.delete(file.path)
    if ($('scope').value === 'selected') {
      filterFiles(false)
      const inputs = $('fileRows').querySelectorAll('input')
      const next = inputs[index] || inputs[inputs.length - 1] || $('scope')
      next.focus()
    } else { update(); updateActions() }
    announce($('total').textContent)
  }
  update()
  return row
}
function showPage() {
  const start = page * pageSize
  const slice = visibleFiles.slice(start, start + pageSize)
  $('fileRows').replaceChildren(...slice.map(fileRow))
  $('empty').hidden = !!slice.length
  $('range').textContent = slice.length ? (start + 1) + '–' + (start + slice.length) + ' / ' + visibleFiles.length : '0'
  updateActions()
}
for (const id of ['search','kind','scope']) $(id).oninput = () => { filterFiles(); announce($('range').textContent) }
function turnPage(by) {
  page += by
  showPage()
  const input = $('fileRows').querySelector('input:enabled')
  if (input) input.focus()
  else $('pickTitle').focus()
  announce($('range').textContent)
}
$('previous').onclick = () => turnPage(-1)
$('next').onclick = () => turnPage(1)
$('clear').onclick = () => { selection.clear(); filterFiles(false); announce($('total').textContent); $('scope').focus() }
$('preview').onclick = () => action('previewing', async () => {
  review = await post('preview', {scan_id: scan.scan_id, paths: [...selection.keys()]})
  showStage()
  return 'reviewTitle'
})
$('edit').onclick = $('back').onclick = () => {
  packed = review = null
  $('error').hidden = true
  showStage()
  $('pickTitle').focus()
}

function itemDetails(item) {
  const fields = []
  function addSide(side, hash, mode, size, kind) {
    if (hash) fields.push([side + ' SHA-256', hash])
    if (typeof mode === 'boolean') fields.push([side + ' ' + t('mode'), t(mode ? 'on' : 'off')])
    if (size != null) fields.push([side + ' ' + t('size'), bytes(size)])
    if (kind) fields.push([side + ' ' + t('kind'), t(kind)])
  }
  addSide(t('source'), item.sha256, item.executable)
  addSide(t('receiver'), item.receiver_sha256, item.receiver_executable, item.receiver_size, item.receiver_kind)
  return disclosure(t('inspect'), detailList(fields))
}
function comparisons(data) {
  const block = element('div')
  const summary = element('div', null, 'row counts')
  summary.append(baseline(data.baseline))
  if (data.bytes != null) summary.append(element('strong', bytes(data.bytes)))
  const counts = new Map()
  for (const item of data.items) counts.set(item.status, (counts.get(item.status) || 0) + 1)
  for (const [status, count] of counts) summary.append(badge(t('status_' + status) + ' ' + count, status))
  const table = element('table', null, 'comparisons')
  const head = table.createTHead().insertRow()
  for (const key of ['path','kind','size','status']) {
    const heading = element('th', t(key))
    heading.scope = 'col'
    head.append(heading)
  }
  const body = table.createTBody()
  for (const item of data.items) {
    const row = body.insertRow()
    const path = cell(row, 'path', code(item.path))
    if (item.sha256 || item.receiver_sha256) path.append(itemDetails(item))
    if (item.evidence) path.append(element('div', t('evidence') + ' · ' + item.evidence, 'muted'))
    cell(row, 'kind', badge(t(item.kind), item.kind))
    cell(row, 'size', bytes(item.size))
    const status = element('div')
    status.append(badge(t('status_' + item.status), item.status))
    if (item.reason) status.append(element('div', t('why_' + item.reason)))
    const next = item.reason === 'mode' ? 'mode' : item.status
    status.append(element('div', t('follow_' + next), 'muted'))
    cell(row, 'status', status)
  }
  block.append(summary, table)
  return block
}
function showReview() {
  const summary = [t('included'), review.items.length, t('files'), '·', t('excluded'), scan.files.length - selection.size, t('files')].join(' ')
  const info = $('previewInfo')
  info.replaceChildren(element('p', summary), comparisons(review))
  const excluded = new Map()
  for (const file of scan.files) {
    if (selection.has(file.path)) continue
    const reason = file.blocked ? t('why_' + file.blocked) : t('notChosen')
    excluded.set(reason, (excluded.get(reason) || 0) + 1)
  }
  if (excluded.size) info.append(disclosure(t('exclusions'), detailList(excluded)))
}
$('packForm').onsubmit = event => {
  event.preventDefault()
  action('packing', async () => {
    packed = await post('pack', {preview_id: review.preview_id, out: $('out').value})
    // A published destination can never be reused. Keep drafts until publication.
    $('out').value = ''
    showStage()
    return 'packedTitle'
  })
}
function noteBox(note, id) {
  const box = element('div', null, 'note')
  const label = element('label', t('note'))
  label.htmlFor = id
  const area = element('textarea')
  area.readOnly = true
  area.id = id
  area.value = note
  area.rows = 7
  const copy = element('button', t('copy'), 'secondary')
  copy.type = 'button'
  const status = element('span', '', 'muted')
  status.setAttribute('role','status')
  copy.onclick = async () => {
    try {
      await navigator.clipboard.writeText(note)
      status.textContent = t('copied')
    } catch {
      area.focus()
      area.select()
      status.textContent = t('copyFail')
    }
  }
  const bar = element('div', null, 'row')
  bar.append(copy, status)
  box.append(label, element('p', t('noRun')), area, bar)
  return box
}
function showPackage() {
  $('packedInfo').replaceChildren(element('p', t('transfer')), detailList([
    [t('package'), packed.package], ['SHA-256', packed.digest], [t('report'), packed.report], [t('folder'), packed.folder]
  ]), noteBox(packed.note, 'sendNote'))
}
function clearResult() {
  result = null
  $('result').hidden = true
  $('verifyInfo').replaceChildren()
  $('error').hidden = true
}
$('check').onclick = () => {
  clearResult()
  $('package').value = packed.package
  $('target').value = scan.receiver?.root || ''
  $('digest').value = packed.digest
  $('verifyOut').value = ''
  tab(true)
  $(scan.receiver ? 'package' : 'target').focus()
}
$('verifyForm').oninput = clearResult
$('verifyForm').onsubmit = event => {
  event.preventDefault()
  clearResult()
  const digest = $('digest').value.trim()
  if (digest && !/^[0-9a-f]{64}$/i.test(digest)) return fail(t('digestInvalid'))
  action('verifying', async () => {
    result = await post('verify', {
      package: $('package').value, receiver: $('target').value, digest, out: $('verifyOut').value
    })
    if (result.report) $('verifyOut').value = ''
    showResult()
    return 'verdict'
  })
}
function showResult() {
  $('result').hidden = false
  $('verdict').textContent = t(result.verdict)
  $('verdict').className = result.verdict === 'MATCH' ? 'success' : 'caution'
  const fields = [[t('package'), $('package').value], [t('receiver'), $('target').value],
                  [t('sourceHead'), result.source_head], [t('targetHead'), result.receiver_head], ['SHA-256', result.digest]]
  if (result.report) fields.push([t('report'), result.report])
  $('verifyInfo').replaceChildren(
    element('p', t(result.verdict === 'MATCH' ? 'matchHelp' : 'compareHelp')),
    badge(t(result.pinned ? 'pinned' : 'unpinned'), result.pinned ? 'good' : 'warn'),
    detailList(fields), comparisons(result), noteBox(result.note, 'receiveNote')
  )
}
function options(id, keys) {
  const value = $(id).value
  $(id).replaceChildren(...keys.map(key => new Option(t(key), key)))
  if (value) $(id).value = value
}
function translate() {
  document.documentElement.lang = en ? 'en' : 'zh-Hans'
  $('language').textContent = en ? '中文' : 'English'
  $('language').lang = en ? 'zh-Hans' : 'en'
  document.querySelector('nav').setAttribute('aria-label',t('workflow'))
  for (const [el, zh] of textNodes) el.textContent = en ? english[el.dataset.i] : zh
  for (const el of document.querySelectorAll('[data-ph]')) el.placeholder = t(el.dataset.ph)
  for (const el of document.querySelectorAll('[data-aria]')) el.setAttribute('aria-label', t(el.dataset.aria))
  $('limits').textContent = t('limits')
  options('kind', ['all','ignored','untracked','tracked','submodule'])
  options('scope', ['any','selectable','selected','excluded'])
  showScan()
  if (result) showResult()
  if (!token) fail(t('noToken'))
}
$('language').onclick = () => {
  en = !en
  try { sessionStorage.setItem('studio-language', en ? 'en' : 'zh') } catch { /* optional */ }
  translate()
}
translate()
