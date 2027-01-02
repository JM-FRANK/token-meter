// Read-only browser smoke test. Point at the local dashboard or an offline report.
const {chromium} = require('playwright')
const assert = require('node:assert/strict')
const {pathToFileURL} = require('node:url')
const path = require('node:path')

async function run(locale) {
  const zh = locale === 'zh-CN'
  const browser = await chromium.launch({headless:true})
  try {
    const page = await browser.newPage({viewport:{width:1440,height:1000}, timezoneId:'America/New_York', locale})
    const errors = []
    page.on('pageerror', e => errors.push(e.message))
    const url = process.argv[2] || pathToFileURL(path.join(__dirname,'..','demo.html')).href
    await page.goto(url)
    await page.waitForSelector('#summary', {timeout:5000})
    const palette = () => page.evaluate(() => ({
      scheme:getComputedStyle(document.documentElement).colorScheme,
      background:getComputedStyle(document.body).backgroundColor,
      surface:getComputedStyle(document.querySelector('#chartCard')).backgroundColor,
      dialog:getComputedStyle(document.querySelector('#guide')).backgroundColor,
      grid:getComputedStyle(document.querySelector('#graph path')).stroke,
      bar:getComputedStyle(document.querySelector('#graph rect[fill]')).fill
    }))
    assert.equal(await page.inputValue('#theme'),'system')
    await page.emulateMedia({colorScheme:'dark'})
    await page.waitForSelector('html[data-theme="dark"]')
    const dark = await palette()
    assert.equal(dark.scheme,'dark')
    assert.equal(dark.dialog,dark.surface)
    await page.selectOption('#theme','light')
    const light = await palette()
    assert.equal(light.scheme,'light')
    for(const key of ['background','surface','grid','bar'])assert.notEqual(light[key],dark[key])
    await page.selectOption('#theme','system')
    assert.deepEqual(await palette(),dark)
    await page.emulateMedia({colorScheme:'light'})
    await page.waitForSelector('html[data-theme="light"]')
    assert.deepEqual(await palette(),light)
    await page.selectOption('#theme','dark')
    const read = () => page.evaluate(() => {
      const rows = data.rows.filter(([day,i])=>day.startsWith(month.value) && selected(i))
      const vals = rows.reduce((v, [day,i,...a])=>v.map((n,j)=>n+a[j]),[0,0,0,0])
      const expected = vals.reduce((a,b)=>a+b,0)
      const input = expected-vals[3]
      const hit = input ? (100*vals[1]/input).toFixed(2)+'%' : T('Unknown')
      return {
        expected, hit,
        actual: Number(document.querySelector('#total').textContent.replaceAll(',','')),
        hitShown: document.querySelector('#hit').textContent,
        stamp: document.querySelector('#stamp').textContent,
        models: document.querySelectorAll('#byModel tr').length,
        masked: !Array.from(document.body.innerText.matchAll(/(\S+)@/g)).some(m=>!m[1].includes("••")),
        overflow: document.documentElement.scrollWidth-window.innerWidth,
        warnings: document.querySelector('#warnings').textContent.length,
        columns: [...document.querySelectorAll('#references tr')].every(r=>
          [...r.cells].reduce((n,c)=>n+c.colSpan,0)===7)
      }
    })
    // Long explanations should stay off the main dashboard until requested.
    assert.equal(await page.locator('article p:visible,footer p:visible,#guide:visible').count(),0)
    for(const topic of ['usage','estimate','monthly','price']){
      await page.click('[data-help="'+topic+'"]')
      assert(await page.locator('#guide[open] #'+topic+'[open]').isVisible())
      assert.equal(await page.locator('#guide details[open]').count(),1)
      if(topic==='estimate')await page.keyboard.press('Escape')
      else await page.click('#guide button')
      assert(!await page.locator('#guide').isVisible())
    }
    if(await page.evaluate(()=>data.demo)){
      const grade = page.locator('#references .confidence').first()
      assert.match(await grade.textContent(),zh ? /可信度/ : /confidence/)
      await grade.click()
      const evidence = page.locator('#estimate[open] #evidence')
      assert(await evidence.isVisible())
      assert.match(await evidence.textContent(),zh ? /段样本.*覆盖率.*%.*波动.*%/ : /samples.*% coverage.*% spread/)
      await page.keyboard.press('Escape')
      const checked = page.locator('#references .confidence[data-evidence*="'+(zh?'历史窗口':'prior windows')+'"]').first()
      await checked.click({timeout:3000})
      assert.match(await evidence.textContent(),zh ? /预计上涨.*实际上涨.*偏差.*%/ : /predicted rise.*observed.*% error/)
      await page.keyboard.press('Escape')
      await page.locator('#monthTotals .confidence').first().click()
      assert(await page.locator('#monthly[open]').isVisible())
      await page.keyboard.press('Escape')
      await page.click('#monthRefs>.pair [data-help="estimate"]')
      assert(!await evidence.isVisible())
      await page.keyboard.press('Escape')
    }
    if(await page.locator('#showModels').isVisible()){
      assert.equal((await read()).models,5)
      await page.click('#showModels')
      assert((await read()).models>5)
      await page.click('#showModels')
      assert.equal((await read()).models,5)
    }
    await page.check('#exact')
    const info = await read()
    assert(info.masked && info.columns && !info.overflow && info.models>0)
    assert(info.stamp.includes('UTC') && !info.stamp.includes('NaN'))
    assert.equal(info.actual,info.expected)
    assert.equal(info.hitShown,info.hit)
    if(await page.evaluate(()=>data.demo)){
      const checkDates = async (first,last,bars) => {
        const values=await page.evaluate(([first,last])=>{
          const rows=data.rows.filter(([day])=>day>=first && day<=last)
          const expected=rows.reduce((n,row)=>n+row.slice(2).reduce((a,b)=>a+b,0),0)
          return [expected,document.querySelectorAll('#graph .hit').length,
                  document.querySelector('#calendar').hidden]
        },[first,last])
        assert.deepEqual(values,[(await read()).actual,bars,true])
      }
      for(const [mode,first,last,bars] of [
        ['today','2026-12-24','2026-12-24',1],
        ['yesterday','2026-12-23','2026-12-23',1],
        ['week','2026-12-21','2026-12-24',4],
        ['7','2026-12-18','2026-12-24',7],
        ['30','2026-11-25','2026-12-24',30],
        ['year','2026-01-01','2026-12-24',12],
        ['all','2026-11-27','2026-12-24',28]]){
        await page.selectOption('#range',mode)
        await checkDates(first,last,bars)
      }
      await page.selectOption('#range','custom')
      await page.fill('#fromDay','2026-11-29')
      await page.fill('#toDay','2026-12-02')
      await checkDates('2026-11-29','2026-12-02',4)
      await page.click('#language')
      await checkDates('2026-11-29','2026-12-02',4)
      await page.click('#language')
      await page.fill('#toDay','2026-10-01')
      await checkDates('2026-10-01','2026-10-01',1)
      assert.equal((await read()).actual,0)
      // Typing goes through unfinished dates. Neither field may change until the edit ends.
      const yearField = await page.evaluateHandle(() => {
        const input=document.createElement('input')
        input.type='date';input.value='2020-06-15'
        return document.body.appendChild(input)
      })
      let yearAt=-1
      for(let i=0;i<3&&yearAt<0;i++){
        await yearField.evaluate(input=>{input.blur();input.value='2020-06-15'})
        await yearField.focus()
        for(let n=0;n<i;n++)await page.keyboard.press('ArrowRight')
        await page.keyboard.press('ArrowUp')
        if((await yearField.evaluate(input=>input.value)).startsWith('2021'))yearAt=i
      }
      await yearField.evaluate(input=>input.remove())
      assert(yearAt>=0)
      const typeYear = async (id,year) => {
        await page.evaluate(()=>document.activeElement.blur())
        await page.focus(id)
        for(let n=0;n<yearAt;n++)await page.keyboard.press('ArrowRight')
        await page.keyboard.type(year)
      }
      const dates = () => page.evaluate(()=>[fromDay.value,toDay.value,startDay,endDay])
      await page.fill('#fromDay','2025-12-27')
      await page.fill('#toDay','2026-12-24')
      await typeYear('#fromDay','2026')
      assert.deepEqual(await dates(),['2026-12-27','2026-12-24','2025-12-27','2026-12-24'])
      await page.keyboard.press('Enter')
      assert.deepEqual(await dates(),['2026-12-24','2026-12-24','2026-12-24','2026-12-24'])
      await page.fill('#fromDay','2026-12-01')
      await typeYear('#toDay','2025')
      assert.deepEqual(await dates(),['2026-12-01','2025-12-24','2026-12-01','2026-12-24'])
      await typeYear('#fromDay','2024')
      assert.deepEqual(await dates(),['2024-12-24','2025-12-24','2024-12-24','2025-12-24'])
      await typeYear('#toDay','20')
      await page.evaluate(()=>document.activeElement.blur())
      assert.deepEqual(await dates(),['2024-12-24','2025-12-24','2024-12-24','2025-12-24'])
      await page.selectOption('#range','month')
      assert.equal((await read()).actual,info.actual)
    }
    if (url.startsWith('http:')) assert.equal(info.warnings,0)
    const periods = await page.evaluate(()=>({
      times:[...document.querySelectorAll('#references .range')].map(n=>n.textContent),
      label:document.querySelector('#calendarMonth').textContent,
      month:month.value, columnCount:document.querySelector('#calendar th')?.parentNode.cells.length,
      hasNext:!document.querySelector('#nextPeriod').disabled
    }))
    assert.equal(periods.columnCount,6)
    assert(zh ? /^\d{4} 年 \d{2} 月汇总$/.test(periods.label) : /^[A-Z][a-z]+ \d{4} summary$/.test(periods.label))
    assert(periods.times.every(t=>/^\d{4}-\d{2}-\d{2} \d{2}:\d{2} → (\d{4}-\d{2}-\d{2} )?\d{2}:\d{2}$/.test(t)))
    if(periods.hasNext){
      await page.click('#nextPeriod')
      assert.notEqual(await page.locator('#references .range').first().textContent(),periods.times[0])
      await page.click('#previousPeriod')
    }
    await page.selectOption('#duration','5h')
    const filtered = await page.locator('#references td:nth-child(2)').allTextContents()
    assert(filtered.every(t=>t.includes(zh ? '5 小时' : '5-hour')))
    await page.selectOption('#duration','')
    // Every label exists in both languages, and switching keeps the current view.
    const han = () => page.evaluate(() => {
      const copy = document.querySelector('main').cloneNode(true)
      copy.querySelector('#language').remove()
      return /\p{Script=Han}/u.test(copy.textContent+document.title)
    })
    const lang = () => page.evaluate(() => document.documentElement.lang)
    assert.equal(await lang(), zh ? 'zh-CN' : 'en')
    assert.equal(await han(), zh)
    const before = await read()
    await page.click('#language')
    assert.equal(await lang(), zh ? 'en' : 'zh-CN')
    assert.equal(await han(), !zh)
    assert.equal((await read()).actual, before.actual)
    await page.reload()
    assert.equal(await lang(), zh ? 'en' : 'zh-CN')
    assert.equal(await page.inputValue('#theme'),'dark')
    assert.deepEqual(await palette(),dark)
    await page.click('#language')
    await page.check('#exact')
    assert.deepEqual(await page.evaluate(() => [...untranslated]), [])
    // Only the live page shows this button, but it must fit in both.
    await page.evaluate(() => { document.querySelector('#reload').hidden = false })
    for(const width of [320,390,768]){
      await page.setViewportSize({width,height:800})
      await page.waitForTimeout(100)
      assert.equal((await read()).overflow,0)
      assert(await page.evaluate(()=>Array.from(document.querySelectorAll('.scroll')).every(e=>e.scrollWidth===e.clientWidth)))
      assert((await page.locator('#references tr').count())<=4)
      await page.selectOption('#range','custom')
      assert.equal((await read()).overflow,0)
      await page.selectOption('#range','month')
    }
    await page.setViewportSize({width:1440,height:1000})
    const selection = await page.evaluate(()=>{
      const [day,i] = data.rows.at(-1)
      return [day.slice(0,7),String(i)]
    })
    await page.selectOption('#month',selection[0])
    await page.selectOption('#who',selection[1])
    const current = await read()
    assert.equal(current.actual,current.expected)
    assert.equal(current.hitShown,current.hit)
    await page.selectOption('#model',{index:1})
    assert.equal((await read()).models,1)
    await page.selectOption('#theme','system')
    assert.equal((await read()).models,1)
    assert.equal(await page.inputValue('#who'),selection[1])
    if(url.startsWith('http:')){
      await page.selectOption('#range','all')
      await Promise.all([page.waitForEvent('load'),page.click('#reload')])
      assert.equal(await page.inputValue('#range'),'all')
      assert.equal((await read()).models,1)
    }
    await page.setViewportSize({width:375,height:812})
    await page.waitForTimeout(200)
    assert.equal((await read()).overflow,0)
    assert.deepEqual(errors,[])
    console.log('Dashboard OK ('+locale+'): UTC, masking, token sums, cache rate, filters, responsive layout')
  } finally {
    await browser.close()
  }
}
run('en-US').then(()=>run('zh-CN')).catch(e=>{console.error(e);process.exitCode=1})
