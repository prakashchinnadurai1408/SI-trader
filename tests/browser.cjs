const {chromium} = require('playwright');
const {spawn} = require('node:child_process');
const {mkdtempSync, rmSync, mkdirSync} = require('node:fs');
const {tmpdir} = require('node:os');
const path = require('node:path');
const assert = require('node:assert/strict');

(async () => {
  const folder = mkdtempSync(path.join(tmpdir(), 'si-browser-'));
  const server = spawn(process.env.PYTHON || 'python', ['-B', '-u', '-m', 'tests.browser_server'], {
    env: {...process.env, SI_TRADER_MODE:'local', SI_TRADER_LLM_HOME:folder, SI_TRADER_RESEARCH_STORE:path.join(folder,'research'), SI_TRADER_STRATEGY_BUNDLE:''}, stdio:['ignore','pipe','pipe']
  });
  let browser; let logs = '';
  server.stderr.on('data', data => { logs += data.toString(); });
  try {
    const urls = await new Promise((resolve, reject) => {
      let out=''; const timer=setTimeout(()=>reject(Error('Server startup timed out: '+logs)),60000);
      server.once('exit', code=>{clearTimeout(timer);reject(Error('Server exited '+code+': '+logs));});
      server.stdout.on('data', data=>{out+=data.toString(); if(out.includes('\n')){clearTimeout(timer);resolve(JSON.parse(out.split('\n')[0]));}});
    });
    browser = await chromium.launch({headless:true, ...(process.env.SI_TEST_BROWSER ? {executablePath:process.env.SI_TEST_BROWSER} : {})});
    const context = await browser.newContext({ignoreHTTPSErrors:true});
    await context.addInitScript(()=>localStorage.setItem('si-trader-strategy-config',JSON.stringify({model:'fixture'})));
    const page = await context.newPage(); const errors=[]; page.on('pageerror', e=>errors.push(e.message));
    page.setDefaultTimeout(15000);
    await page.route('**/api/models', route=>route.fulfill({json:{models:[],profiles:[],providers:[],error:''}}));
    await page.goto(urls.local);
    await page.locator('#email').fill('trader@example.com'); await page.locator('#password').fill('WeeklyDemo123!');
    await page.locator('#signin button').click(); await page.locator('#code').fill('123456'); await page.locator('#mfa button').click();
    await page.getByRole('button',{name:'Open paper dashboard',exact:true}).click();
    await page.getByRole('button',{name:'Monthly',exact:true}).click();
    assert(await page.locator('[name=includeAI]').isEnabled());
    await page.locator('#monthly-start').fill('2099-01');await page.locator('#monthly-end').fill('2099-02');
    let requests=0;page.on('request',r=>{if(r.url().endsWith('/api/monthly-comparison'))requests++;});
    await page.getByRole('button',{name:'Check data readiness',exact:true}).click();
    assert.match(await page.locator('#monthly-date-validation').innerText(),/incomplete/);assert.equal(requests,0);
    await page.locator('#monthly-start').fill('2019-01');await page.locator('#monthly-end').fill('2023-12');
    await page.getByRole('button',{name:'Check data readiness',exact:true}).click();
    await page.getByText('Research bundle needs attention.',{exact:true}).waitFor();
    await page.setViewportSize({width:390,height:844});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=390));
    await page.getByRole('button',{name:'Weekly',exact:true}).click();
    await page.getByRole('button',{name:'Run weekly strategy',exact:true}).click();
    await page.getByRole('alert').filter({hasText:'The AI provider timed out.'}).waitFor();
    assert(await page.getByRole('button',{name:'Run weekly strategy',exact:true}).isEnabled());
    const haltResponse = page.waitForResponse(r=>r.url().endsWith('/api/workspace'));
    await page.getByRole('button',{name:'Kill switch',exact:true}).click();
    assert.equal((await (await haltResponse).json()).ledger.halted,true);
    await page.getByRole('button',{name:'Reset kill switch',exact:true}).click();
    await page.getByText('Paper dashboard controls restored.',{exact:true}).waitFor();
    const weeklyResponse = page.waitForResponse(async r=>r.url().endsWith('/api/research-jobs/status') && (await r.json()).state === 'succeeded');
    await page.getByRole('button',{name:'Run weekly strategy',exact:true}).click();
    const weeklyResult = await weeklyResponse;
    assert.equal(weeklyResult.status(),200);
    assert.equal((await weeklyResult.json()).result.parameterRunReport.total,48);
    await page.getByText('TEST099',{exact:true}).first().waitFor();
    await page.getByRole('button',{name:'Strategy workspace',exact:true}).click();
    await page.getByRole('button',{name:'Load strategy candidates',exact:true}).click();
    await page.locator('#workspace-plan [name=candidate] option').nth(1).waitFor({state:'attached'});
    await page.getByRole('button',{name:'Run Arena review',exact:true}).click();
    await page.getByText('Historical research bundle not configured; no performance or ranking edge has been measured.',{exact:true}).waitFor();
    await page.locator('#workspace-plan [name=candidate]').selectOption({index:1});
    await page.getByRole('button',{name:'Build risk-sized paper plan',exact:true}).click();
    await page.getByRole('button',{name:'Simulate approved paper plan',exact:true}).click();
    await page.getByText('SIMULATED',{exact:true}).waitFor();
    assert(await page.getByRole('button',{name:'Paper plan consumed',exact:true}).isDisabled());
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=390));
    await page.getByRole('button',{name:'Halt paper execution',exact:true}).click();
    await page.getByRole('button',{name:'Resume paper execution',exact:true}).waitFor();
    mkdirSync('test-results',{recursive:true});
    await page.screenshot({path:'test-results/strategy-workspace.png',fullPage:true});
    await page.getByRole('button',{name:'Resume paper execution',exact:true}).click();
    await page.getByRole('button',{name:'Data feeds',exact:true}).click();
    await page.getByRole('button',{name:'Hunt missing evidence',exact:true}).click();
    await page.getByText('3/48 parameters fully covered',{exact:true}).waitFor();
    await page.getByRole('columnheader',{name:'Structured connector',exact:true}).waitFor();
    await page.getByText('All 48 acquisition tasks and blockers',{exact:true}).click();
    await page.getByText('Connector / extraction required',{exact:true}).first().waitFor();
    await page.getByRole('button',{name:'Open Greeks & Monte Carlo',exact:true}).click();
    await page.getByRole('button',{name:'Calculate Greeks & Monte Carlo',exact:true}).click();
    await page.getByText('vegaPerVolPoint',{exact:true}).waitFor();
    assert(await page.locator('audio,video').count() === 0);

    if (!await page.getByRole('button',{name:'Three-agent review',exact:true}).isVisible())
      await page.getByText('Research & execution',{exact:true}).click();
    await page.getByRole('button',{name:'Three-agent review',exact:true}).click();
    await page.locator('#committee-holdings').fill('TEST000');
    await page.getByRole('button',{name:'Run three-agent review',exact:true}).click();
    await page.getByRole('alert').filter({hasText:'Fixture Checker provider timeout.'}).waitFor();
    assert(await page.getByRole('button',{name:'Run three-agent review',exact:true}).isEnabled());
    assert.equal(await page.locator('#committee-evidence-audit').count(),0);
    await page.getByRole('button',{name:'Run three-agent review',exact:true}).click();
    await page.getByText('Three-agent review complete. Evidence references verified.',{exact:true}).waitFor();
    await page.getByText('Evidence used by Maker, Checker and Umpire',{exact:true}).click();
    await page.getByText('Maker · 12 checked evidence references',{exact:true}).waitFor();
    await page.getByText('Checker · 3 checked evidence references',{exact:true}).waitFor();
    await page.getByText('Umpire · 3 checked evidence references',{exact:true}).waitFor();
    await page.getByText('48/48 catalogue parameters checked',{exact:false}).waitFor();
    assert(await page.locator('#committee-evidence-audit').innerText().then(text=>text.includes('legal_cases_directors')));
    await page.screenshot({path:'test-results/committee-evidence.png',fullPage:true});

    await page.unroute('**/api/models');
    await page.getByRole('button',{name:'LLM Configuration',exact:true}).click();
    await page.locator('#llm-model').selectOption('fixture');
    await page.getByRole('button',{name:'Test model',exact:true}).click();
    await page.getByRole('alert').filter({hasText:'Fixture provider timeout.'}).waitFor();
    assert(await page.getByRole('button',{name:'Test model',exact:true}).isEnabled());
    await page.getByRole('button',{name:'Test model',exact:true}).click();
    await page.getByText('Model responded successfully.',{exact:true}).waitFor();
    const savedProfile={id:'a'.repeat(32),provider:'nvidia',label:'Fixture saved',model:'z-ai/glm-5.3-flash',endpoint:'https://integrate.api.nvidia.com/v1',hasKey:true,configurationError:''};
    await page.route('**/api/models',route=>route.fulfill({json:{models:['fixture'],profiles:[savedProfile],providers:[
      {id:'claude',label:'Claude',endpoint:'https://api.anthropic.com/v1'},
      {id:'nvidia',label:'NVIDIA',endpoint:savedProfile.endpoint},
      {id:'openai',label:'OpenAI',endpoint:'https://api.openai.com/v1'},
      {id:'custom',label:'Custom',endpoint:''}
    ],error:''}}));
    await page.getByRole('button',{name:'Refresh connections',exact:true}).click();
    let catalogueRequests=0,saveRequests=0;
    page.on('request',r=>{if(r.url().endsWith('/api/provider-models'))catalogueRequests++;if(r.url().endsWith('/api/llm-save'))saveRequests++;});
    await page.getByRole('button',{name:'Load available models',exact:true}).click();
    await page.locator('#connection-feedback').filter({hasText:'Enter an API key'}).waitFor();
    assert.equal(catalogueRequests,0);
    await page.locator('#provider').selectOption('nvidia');
    await page.locator('#connection-label').fill('New fixture');
    await page.locator('#connection-model').fill(savedProfile.model);
    await page.locator('#api-key').fill('fixture-only-key');
    let releaseCatalogue;
    const cataloguePending=new Promise(resolve=>releaseCatalogue=resolve);
    await page.route('**/api/provider-models',async route=>{await cataloguePending;await route.fulfill({status:503,json:{error:'Fixture catalogue unavailable.'}});});
    const catalogueStarted=page.waitForRequest('**/api/provider-models');
    await page.getByRole('button',{name:'Load available models',exact:true}).click();
    await catalogueStarted;
    assert(await page.locator('#connection-model').isDisabled());
    assert(await page.locator('[data-action=edit-connection]').isDisabled());
    releaseCatalogue();
    await page.locator('#connection-feedback').filter({hasText:'Fixture catalogue unavailable.'}).waitFor();
    assert(await page.locator('#connection-model').isEnabled());
    assert(await page.locator('[data-action=edit-connection]').isEnabled());
    assert.equal(await page.locator('#api-key').inputValue(),'fixture-only-key');
    await page.locator('#connection-model').fill('nvidia');
    await page.getByRole('button',{name:'Save connection',exact:true}).click();
    await page.locator('#connection-feedback').filter({hasText:'exact model ID'}).waitFor();
    assert.equal(saveRequests,0);
    await page.locator('[data-action=edit-connection]').click();
    assert.equal(await page.locator('#api-key').inputValue(),'');
    await page.unroute('**/api/provider-models');
    await page.route('**/api/provider-models',async route=>{
      const payload=route.request().postDataJSON();
      assert.equal(payload.id,savedProfile.id);assert.equal(payload.apiKey,'');
      await route.fulfill({json:{models:[savedProfile.model]}});
    });
    await page.getByRole('button',{name:'Load available models',exact:true}).click();
    await page.locator('#connection-feedback').filter({hasText:'1 provider models loaded'}).waitFor();
    assert.equal(await page.locator('#provider-model-options option').getAttribute('value'),savedProfile.model);
    assert.equal(await page.locator('#api-key').inputValue(),'');
    await page.screenshot({path:'test-results/llm-connections.png',fullPage:true});
    await page.goto(urls.hosted);
    await page.getByText('Hosted workspace · operator sign-in',{exact:true}).waitFor();
    assert(!await page.getByText('Local demo.',{exact:false}).count());
    await page.locator('#email').fill('operator@example.com');await page.locator('#password').fill('WrongPassword123!');await page.locator('#signin button').click();
    await page.getByText('Invalid sign-in details.',{exact:true}).waitFor();
    await page.locator('#password').fill('FixturePassword123!');await page.locator('#signin button').click();
    await page.getByRole('button',{name:'Open paper dashboard',exact:true}).click();
    await page.getByRole('button',{name:'Sign out',exact:true}).click();
    await page.locator('#signin').waitFor();
    assert.deepEqual(errors,[]);
    mkdirSync('test-results',{recursive:true});
    await page.screenshot({path:'test-results/hosted-signin.png',fullPage:true});
    console.log('Browser PASS: sign-in, monthly validation, strategy hub -> Arena -> risk plan -> paper fills -> halt/resume, mobile layout, HTTPS hosted sign-in/error/logout.');
  } finally {
    if(browser) await browser.close();
    server.kill();
    await new Promise(resolve => {if(server.exitCode!==null)resolve();else server.once('exit',resolve);});
    rmSync(folder,{recursive:true,force:true});
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
