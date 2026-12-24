const { spawn } = require('child_process');
const path = require('path');
const fs = require('fs');
const http = require('http');

const appDir = path.resolve(__dirname, '..');
const outDir = process.env.TDXVIEW_E2E_OUT
  ? path.resolve(process.env.TDXVIEW_E2E_OUT)
  : path.join(appDir, '.tmp');
fs.mkdirSync(outDir, { recursive: true });
const exe = path.join(appDir, 'node_modules', 'electron', 'dist', 'electron.exe');
const port = 9334;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const env = { ...process.env };
  delete env.ELECTRON_RUN_AS_NODE;
  const profile = path.join(outDir, 'e2e-profile');
  fs.rmSync(profile, { recursive: true, force: true });
  // Test-only OpenAI-compatible mock: proves the opt-in LLM transport and
  // renderer-side tool loop without sending any prompt to an external provider.
  const mockState = { requests: 0, modelDiscoveries: 0, toolCalls: 0, final: false, baseUrl: '', answers: [] };
  const mockServer = http.createServer((req, res) => {
    if (req.method === 'GET') {
      mockState.requests += 1;
      if (String(req.url || '').split('?')[0].endsWith('/models')) {
        mockState.modelDiscoveries += 1;
        res.writeHead(200, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({
          object: 'list',
          data: [{ id: 'mock-alpha', object: 'model' }, { id: 'mock-beta', object: 'model' }],
        }));
        return;
      }
      res.writeHead(404, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ error: { message: 'mock route not found' } }));
      return;
    }
    let body = '';
    req.on('data', (chunk) => { body += chunk; });
    req.on('end', () => {
      mockState.requests += 1;
      const sendJson = (status, obj) => {
        res.writeHead(status, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify(obj));
      };
      try {
        const payload = JSON.parse(body || '{}');
        const messages = Array.isArray(payload.messages) ? payload.messages : [];
        const completion = (message, finishReason = 'stop') => sendJson(200, {
          id: `mock-${mockState.requests}`,
          object: 'chat.completion',
          created: Math.floor(Date.now() / 1000),
          model: payload.model || 'mock-model',
          choices: [{ index: 0, message, finish_reason: finishReason }],
          usage: { prompt_tokens: 10, completion_tokens: 10, total_tokens: 20 },
        });
        const systemText = messages
          .filter((message) => message.role === 'system')
          .map((message) => String(message.content || ''))
          .join('\n');
        const noTools = !Array.isArray(payload.tools) || payload.tools.length === 0;
        const toolMessages = messages.filter((message) => message.role === 'tool');
        // Multi-agent team protocol: lead (plan) → scout → validator → red team → lead synthesis.
        if (systemText.includes('只输出一个 JSON 对象')) {
          completion({
            role: 'assistant',
            content: JSON.stringify({
              route: 'team',
              objective: '搜索 ROC 相关因子并给出下一步验证',
              summary: '负责人分派：侦探找候选，验证工程师用台账取证，红队审查。',
              assignments: [
                { role: 'scout', task: '搜索 ROC 相关因子，给出候选。' },
                { role: 'validator', task: '读取研究台账并给出验证边界。' },
                { role: 'redteam', task: '检查结论是否超出证据。' },
              ],
            }),
          });
          return;
        }
        if (systemText.includes('现在负责把团队取证结果综合')) {
          const final = '## 结论\n模拟 LLM Agent 团队已完成演示：候选来自工具，当前只是流程验证，不是因子有效性结论。\n## 团队依据\n因子侦探搜到 ROC 候选；验证工程师读取台账；红队认为证据不足。\n## 风险与限制\n历史统计不代表未来；退市/停牌/涨跌停仍未建模。\n## 你现在应该做什么\n下一步用 get_factor_detail 或 run_factor_rotation 做独立验证。';
          mockState.final = true;
          mockState.answers.push(final);
          completion({ role: 'assistant', content: final });
          return;
        }
        if (noTools) {
          completion({ role: 'assistant', content: 'OK' });
          return;
        }
        if (systemText.includes('「因子侦探」')) {
          if (toolMessages.length === 0) {
            mockState.toolCalls += 1;
            completion({
              role: 'assistant',
              content: '',
              tool_calls: [{
                id: 'call_mock_scout_search',
                type: 'function',
                function: { name: 'search_factors', arguments: JSON.stringify({ query: 'ROC', limit: 3 }) },
              }],
            }, 'tool_calls');
            return;
          }
          let found = [];
          try {
            const parsed = JSON.parse(toolMessages[toolMessages.length - 1].content);
            found = (parsed.factors || []).map((factor) => factor.id);
          } catch (_) {}
          const text = `模拟 LLM · 因子侦探报告：候选 ${found.join('、') || '（空）'}；它们来自 search_factors，仅为机制候选，待验证。`;
          mockState.answers.push(text);
          completion({ role: 'assistant', content: text });
          return;
        }
        if (systemText.includes('「验证工程师」')) {
          if (toolMessages.length === 0) {
            mockState.toolCalls += 1;
            completion({
              role: 'assistant',
              content: '',
              tool_calls: [{
                id: 'call_mock_validator_state',
                type: 'function',
                function: { name: 'get_research_state', arguments: JSON.stringify({ limit: 3 }) },
              }],
            }, 'tool_calls');
            return;
          }
          const text = '模拟 LLM · 验证工程师报告：已读取自动研究台账；现有自动研究是 legacy auto，已经看过留出，不能当严格 G4。需要独立窗口验证。';
          mockState.answers.push(text);
          completion({ role: 'assistant', content: text });
          return;
        }
        if (systemText.includes('独立「反方审稿人」')) {
          const text = '模拟 LLM · 红队判决：downgrade。只有目录搜索和台账摘要，缺少独立因子详情与轮动证据；当前不能声称已验证。';
          mockState.answers.push(text);
          completion({ role: 'assistant', content: text });
          return;
        }
        if (toolMessages.length === 0) {
          mockState.toolCalls += 1;
          completion({
            role: 'assistant',
            content: '',
            tool_calls: [{
              id: 'call_mock_search_1',
              type: 'function',
              function: { name: 'search_factors', arguments: JSON.stringify({ query: 'ROC', limit: 3 }) },
            }],
          }, 'tool_calls');
          return;
        }
        let found = [];
        try {
          const parsed = JSON.parse(toolMessages[toolMessages.length - 1].content);
          found = (parsed.factors || []).map((factor) => factor.id);
        } catch (_) {
          found = [];
        }
        const answer = `结论：本轮模拟 LLM 已通过本地工具检索到候选因子 ${found.join('、') || '（空）'}。\n关键证据：这些 ID 来自 search_factors 的本地工具返回；这只是 LLM 连接与工具调用验证，不是投资结论。\n风险与局限：历史 PIT 成交额样本池 + 后复权；退市/停牌/涨跌停仍未完整建模；模型输出需要人工核验。\n下一步验证：用 get_factor_detail 或 run_factor_rotation 对候选做滚动 IC/ICIR 检验。`;
        mockState.final = true;
        mockState.answers.push(answer);
        completion({ role: 'assistant', content: answer });
      } catch (err) {
        sendJson(500, { error: { message: `mock LLM error: ${err.message}` } });
      }
    });
  });
  await new Promise((resolve) => mockServer.listen(0, '127.0.0.1', resolve));
  mockServer.unref();
  const mockBaseUrl = `http://127.0.0.1:${mockServer.address().port}/v1`;
  mockState.baseUrl = mockBaseUrl;
  const child = spawn(exe, ['.', `--remote-debugging-port=${port}`, `--user-data-dir=${profile}`], {
    cwd: appDir,
    env,
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  let electronLog = '';
  child.stderr.on('data', (d) => {
    electronLog += d.toString();
  });
  const errors = [];
  const actionLog = [];
  let target = null;
  for (let i = 0; i < 80; i++) {
    try {
      const list = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
      target = list.find((t) => t.type === 'page');
      if (target) break;
    } catch (_) {}
    await sleep(250);
  }
  if (!target) throw new Error('CDP target did not appear');

  const ws = new WebSocket(target.webSocketDebuggerUrl);
  let seq = 0;
  const pending = new Map();
  const send = (method, params = {}) =>
    new Promise((resolve, reject) => {
      const id = ++seq;
      pending.set(id, { resolve, reject });
      ws.send(JSON.stringify({ id, method, params }));
    });
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.id && pending.has(msg.id)) {
      const p = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) p.reject(new Error(JSON.stringify(msg.error)));
      else p.resolve(msg.result);
      return;
    }
    if (msg.method === 'Runtime.exceptionThrown') {
      const d = msg.params.exceptionDetails;
      const desc = d.exception && d.exception.description ? d.exception.description : d.text;
      errors.push(desc);
      console.log('EXCEPTION', String(desc).slice(0, 3000));
    }
  };
  await new Promise((resolve, reject) => {
    ws.onopen = resolve;
    ws.onerror = reject;
  });
  await send('Runtime.enable');
  await send('Page.enable');

  async function evalJs(expression, awaitPromise = true) {
    const r = await send('Runtime.evaluate', {
      expression,
      returnByValue: true,
      awaitPromise,
      userGesture: true,
    });
    if (r.exceptionDetails) {
      const desc = r.exceptionDetails.exception?.description || r.exceptionDetails.text;
      throw new Error('EVAL FAILED: ' + desc);
    }
    return r.result.value;
  }
  async function waitFor(expression, timeout = 15000, label = expression) {
    const start = Date.now();
    while (Date.now() - start < timeout) {
      try {
        if (await evalJs(`Boolean(${expression})`, false)) return true;
      } catch (_) {}
      await sleep(220);
    }
    throw new Error('WAIT FAILED: ' + label);
  }
  async function shot(name) {
    const png = await send('Page.captureScreenshot', { format: 'png' });
    const file = path.join(outDir, name);
    fs.writeFileSync(file, Buffer.from(png.data, 'base64'));
    return file;
  }
  async function clickJs(expression) {
    const ok = await evalJs(`(() => { const el = ${expression}; if (!el) return false; el.click(); return true; })()`, false);
    if (!ok) throw new Error('CLICK FAILED: ' + expression);
  }
  async function clickText(selector, text) {
    await clickJs(`Array.from(document.querySelectorAll(${JSON.stringify(selector)})).find(el => el.textContent.includes(${JSON.stringify(text)}))`);
  }
  async function setInput(selector, value) {
    await evalJs(`(() => { const el = document.querySelector(${JSON.stringify(selector)}); if (!el) return false; const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype; const setter = Object.getOwnPropertyDescriptor(proto, 'value').set; setter.call(el, ${JSON.stringify(value)}); el.dispatchEvent(new Event('input', {bubbles: true})); return true; })()`, false);
  }
  async function setSelect(selector, value) {
    await evalJs(`(() => { const el = document.querySelector(${JSON.stringify(selector)}); if (!el) return false; const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set; setter.call(el, ${JSON.stringify(value)}); el.dispatchEvent(new Event('change', {bubbles: true})); return true; })()`, false);
  }
  async function mouseClick(x, y) {
    await send('Input.dispatchMouseEvent', { type: 'mouseMoved', x, y });
    await send('Input.dispatchMouseEvent', { type: 'mousePressed', x, y, button: 'left', clickCount: 1 });
    await send('Input.dispatchMouseEvent', { type: 'mouseReleased', x, y, button: 'left', clickCount: 1 });
  }
  async function parkMouse() {
    // Keep the crosshair off the plot so legend values are the deterministic
    // "latest bar" values before we assert on them.
    await send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: 4, y: 4 });
    await sleep(180);
  }

  try {
    actionLog.push('boot');
    await waitFor(`document.querySelectorAll('.wl-row').length >= 10 && document.querySelectorAll('.factor-mini-card:not(.skeleton)').length >= 8 && document.querySelectorAll('.tv-chart-mount canvas').length > 0`, 25000, 'initial shell loaded');
    await parkMouse();
    const initial = await evalJs(`({title:document.title, rows:document.querySelectorAll('.wl-row').length, factorCards:document.querySelectorAll('.factor-mini-card:not(.skeleton)').length, chartCanvases:document.querySelectorAll('.tv-chart-mount canvas').length, source:document.querySelector('.chart-source-tag')?.textContent, legend:document.querySelector('.chart-legend')?.innerText.slice(0,300), protocol:location.protocol})`, false);
    console.log('INITIAL', JSON.stringify(initial));
    await shot('e2e-01-main.png');

    // ---- navigation audit ---------------------------------------------------
    // The navigation contract: one global TopBar nav with one entry per
    // workspace, one left-panel switcher (8 tabs), one bottom-dock switcher
    // (3 tabs).  No second generic shortcut to the same destination.
    actionLog.push('navigation audit');
    const navAudit = await evalJs(`(() => {
      const txt = (el) => (el?.textContent || '').replace(/\\s+/g, ' ').trim();
      const topItems = Array.from(document.querySelectorAll('.topnav .topnav-item'));
      const leftTabs = Array.from(document.querySelectorAll('.wl-mini-tab'));
      const dockTabs = Array.from(document.querySelectorAll('.dock-tab'));
      return {
        primaryGroups: document.querySelectorAll('nav.topnav[aria-label="主导航"]').length,
        primaryKeys: topItems.map(el => el.dataset.navKey),
        primaryLabels: topItems.map(txt),
        primaryCurrent: topItems.filter(el => el.getAttribute('aria-current') === 'page').map(txt),
        railCount: document.querySelectorAll('.rail, .rail-btn').length,
        leftSwitcherGroups: document.querySelectorAll('.wl-mini-tabs').length,
        leftSwitcherKeys: leftTabs.map(el => el.dataset.panel),
        dockSwitcherGroups: document.querySelectorAll('.dock-tabs').length,
        dockSwitcherKeys: dockTabs.map(el => el.dataset.dockTab),
        toolbarFactorShortcuts: document.querySelectorAll('.tb-factor-shortcut').length,
        genericFactorLinks: document.querySelectorAll('.overview-open-btn, .rs-link').length,
        settingsTriggers: document.querySelectorAll('.topbar-icon[aria-label="设置"]').length,
        helperSettingsEntry: document.querySelectorAll('[aria-label="关于与帮助"]').length,
        contextualFactorDoors: {
          overviewGroups: document.querySelectorAll('.overview-group').length,
          sidebarCards: document.querySelectorAll('.factor-mini-card').length,
        },
      };
    })()`, false);
    console.log('NAV_AUDIT', JSON.stringify(navAudit));
    const expectNav = (condition, message) => { if (!condition) throw new Error('NAV_AUDIT_FAILED: ' + message); };
    expectNav(navAudit.primaryGroups === 1, 'exactly one primary nav');
    expectNav(JSON.stringify(navAudit.primaryKeys) === JSON.stringify(['chart', 'factor', 'rotation', 'research', 'agent']), 'primary nav keys/order');
    expectNav(new Set(navAudit.primaryLabels).size === navAudit.primaryLabels.length, 'primary nav labels are unique');
    expectNav(navAudit.primaryCurrent.length === 1 && navAudit.primaryCurrent[0] === '图表', 'exactly one current primary nav');
    expectNav(navAudit.railCount === 0, 'legacy icon rail removed');
    expectNav(navAudit.leftSwitcherGroups === 1 && navAudit.leftSwitcherKeys.length === 8, 'one left-panel switcher with 8 tabs');
    expectNav(navAudit.dockSwitcherGroups === 1 && JSON.stringify(navAudit.dockSwitcherKeys) === JSON.stringify(['overview', 'strategy', 'data']), 'one dock switcher with 3 tabs');
    expectNav(navAudit.toolbarFactorShortcuts === 0, 'toolbar factor duplicate removed');
    expectNav(navAudit.genericFactorLinks === 0, 'generic factor-lab duplicates removed');
    expectNav(navAudit.settingsTriggers === 1 && navAudit.helperSettingsEntry === 0, 'single settings entry');
    expectNav(navAudit.contextualFactorDoors.overviewGroups === 6 && navAudit.contextualFactorDoors.sidebarCards === 8, 'contextual factor deep links kept');

    // Modal workspaces are mutually exclusive: Ctrl+K must replace the
    // visible modal instead of opening a search box behind it.
    actionLog.push('navigation modal state');
    await clickText('.topnav-item', '因子库');
    await waitFor(`document.querySelector('.factor-modal') && document.querySelector('.topnav-item[aria-current="page"]')?.textContent.trim() === '因子库'`, 8000, 'factor modal from primary nav');
    await evalJs(`window.dispatchEvent(new KeyboardEvent('keydown', { key: 'k', ctrlKey: true, bubbles: true, cancelable: true }))`, false);
    await waitFor(`document.querySelector('.search-modal') && !document.querySelector('.factor-modal')`, 5000, 'Ctrl+K replaces the active modal');
    const navModalSwap = await evalJs(`({ search: Boolean(document.querySelector('.search-modal')), factor: Boolean(document.querySelector('.factor-modal')), current: document.querySelector('.topnav-item[aria-current="page"]')?.textContent.trim() || null })`, false);
    console.log('NAV_MODAL_SWAP', JSON.stringify(navModalSwap));
    expectNav(navModalSwap.search && !navModalSwap.factor, 'only the search modal is open');
    await evalJs(`window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }))`, false);
    await waitFor(`!document.querySelector('.search-modal')`, 3000, 'search modal closed by Escape');

    // A contextual deep link (right-sidebar factor card) still opens the lab
    // at that exact factor instead of the generic "last viewed" entry.
    const deepLinkId = await evalJs(`document.querySelector('.factor-mini-card .factor-mini-id')?.textContent.trim() || null`, false);
    await clickJs(`document.querySelector('.factor-mini-card')`);
    await waitFor(`document.querySelector('.factor-modal') && document.querySelector('.factor-id-big')?.textContent.trim() === ${JSON.stringify(deepLinkId)}`, 10000, 'sidebar factor card deep-link');
    const navDeepLink = await evalJs(`({ cardId: ${JSON.stringify(deepLinkId)}, openedId: document.querySelector('.factor-id-big')?.textContent.trim() || null })`, false);
    console.log('NAV_DEEP_LINK', JSON.stringify(navDeepLink));
    expectNav(Boolean(deepLinkId) && navDeepLink.openedId === deepLinkId, 'sidebar factor card opens its own factor id');
    await clickJs(`document.querySelector('.factor-close')`);
    await waitFor(`!document.querySelector('.factor-modal')`, 3000, 'factor lab closed after deep-link');

    // Search flow
    actionLog.push('search');
    await clickJs(`document.querySelector('.topbar-search')`);
    await waitFor(`document.querySelector('.search-input-wrap input')`, 5000, 'search modal');
    await setInput('.search-input-wrap input', '宁德时代');
    await waitFor(`Array.from(document.querySelectorAll('.search-row .search-name')).some(el => el.textContent.includes('宁德时代'))`, 10000, 'search results');
    const found = await evalJs(`Array.from(document.querySelectorAll('.search-row')).slice(0,4).map(el => el.innerText.replace(/\\n/g,' | '))`, false);
    console.log('SEARCH', JSON.stringify(found));
    await shot('e2e-02-search.png');
    await clickJs(`document.querySelector('.search-row')`);
    await waitFor(`document.title.includes('宁德时代') && document.querySelector('.chart-legend')?.innerText.includes('宁德时代')`, 15000, 'symbol switched');
    await waitFor(`document.querySelectorAll('.factor-mini-card:not(.skeleton)').length >= 8 && !document.querySelector('.chart-loading')`, 15000, 'symbol data refreshed');
    await parkMouse();
    console.log('SELECTED', await evalJs(`document.title`, false));

    // 5-minute timeframe
    actionLog.push('timeframe 5m');
    await clickText('.tf-btn', '5分');
    await waitFor(`document.querySelector('.chart-source-tag')?.textContent.includes('md.intraday_minute')`, 15000, 'intraday data loaded');
    await waitFor(`!document.querySelector('.chart-loading') && document.querySelector('.chart-legend')?.innerText.includes('5分')`, 15000, 'intraday chart rendered');
    await parkMouse();
    console.log('INTRADAY', await evalJs(`({source:document.querySelector('.chart-source-tag')?.textContent, legend:document.querySelector('.chart-legend')?.innerText.slice(0,180)})`, false));
    await shot('e2e-03-intraday.png');

    // Indicator menu + RSI pane
    actionLog.push('indicator menu');
    await clickJs(`Array.from(document.querySelectorAll('.tb-button')).find(el => el.textContent.includes('指标'))`);
    await waitFor(`document.querySelectorAll('.indicator-item').length === 12`, 5000, 'indicator menu open');
    console.log('INDICATORS', await evalJs(`Array.from(document.querySelectorAll('.indicator-name')).map(e=>e.textContent)`, false));
    await clickJs(`Array.from(document.querySelectorAll('.indicator-item')).find(el => el.textContent.includes('RSI (14)'))`);
    await waitFor(`Array.from(document.querySelectorAll('.legend-indicator')).some(el => el.textContent.includes('RSI14'))`, 8000, 'RSI legend appears');
    await sleep(500);
    await shot('e2e-04-rsi.png');
    await evalJs(`document.body.click()`, false);
    await sleep(200);

    // ---- chart display settings: log/percent scale, adjusted data --------
    actionLog.push('chart display controls');
    await setSelect('.tb-scale-select', 'log');
    await waitFor(`document.querySelector('.trading-chart')?.dataset.scaleMode === 'log'`, 3000, 'log scale selected');
    await setSelect('.tb-scale-select', 'percent');
    await waitFor(`document.querySelector('.trading-chart')?.dataset.scaleMode === 'percent'`, 3000, 'percent scale selected');
    await setSelect('.tb-scale-select', 'linear');
    await waitFor(`document.querySelector('.trading-chart')?.dataset.scaleMode === 'linear'`, 3000, 'linear scale restored');

    await setSelect('.tb-adjust-select', 'qfq');
    await waitFor(
      `document.querySelector('.chart-legend .legend-tag')?.textContent.trim() === '前复权' && !document.querySelector('.chart-loading') && document.querySelector('.chart-source-tag')?.textContent.includes('md.intraday_minute')`,
      15000,
      'qfq data loaded',
    );
    const qfqInfo = await evalJs(`({ tag: document.querySelector('.chart-legend .legend-tag')?.textContent.trim(), adjustAttr: document.querySelector('.trading-chart')?.dataset.adjustLabel, source: document.querySelector('.chart-source-tag')?.innerText.replace(/\\n/g,' ') })`, false);
    console.log('QFQ', JSON.stringify(qfqInfo));
    await shot('e2e-23-qfq.png');
    await setSelect('.tb-adjust-select', 'none');
    await waitFor(
      `document.querySelector('.chart-legend .legend-tag')?.textContent.trim() === '未复权' && !document.querySelector('.chart-loading') && document.querySelector('.chart-source-tag')?.textContent.includes('md.intraday_minute')`,
      15000,
      'unadjusted data restored',
    );

    // Indicator parameter editing + templates.
    await clickJs(`Array.from(document.querySelectorAll('.tb-button')).find(el => el.textContent.includes('指标'))`);
    await waitFor(`document.querySelector('.indicator-params input[data-indicator="rsi"][data-param="period"]')`, 5000, 'indicator param input visible');
    await setInput('.indicator-params input[data-indicator="rsi"][data-param="period"]', '6');
    await waitFor(`Array.from(document.querySelectorAll('.legend-indicator')).some(el => el.textContent.includes('RSI6'))`, 8000, 'RSI period 6 applied');
    await waitFor(`JSON.parse(localStorage.getItem('tdxview.indicators.v1')||'{}').rsi?.params?.period === 6`, 3000, 'RSI period 6 persisted');
    const indicatorParamInfo = await evalJs(`({ label: document.querySelector('.indicator-name')?.textContent, params: JSON.parse(localStorage.getItem('tdxview.indicators.v1')||'{}').rsi })`, false);
    console.log('INDICATOR_PARAMS', JSON.stringify(indicatorParamInfo));
    await setSelect('.indicator-template-select', 'trend');
    await waitFor(
      `Array.from(document.querySelectorAll('.legend-indicator')).some(el => el.textContent.includes('EMA20')) && Array.from(document.querySelectorAll('.legend-indicator')).some(el => el.textContent.includes('DIF')) && !Array.from(document.querySelectorAll('.legend-indicator')).some(el => el.textContent.includes('RSI6'))`,
      8000,
      'trend template applied',
    );
    await setSelect('.indicator-template-select', 'default');
    await waitFor(`!document.querySelector('.indicator-params input[data-indicator="rsi"]') && Array.from(document.querySelectorAll('.legend-indicator')).some(el => el.textContent.includes('MA5'))`, 5000, 'default template applied');
    await clickJs(`document.querySelector('.indicator-template-save')`);
    await waitFor(`JSON.parse(localStorage.getItem('tdxview.indicatorTemplates.v1')||'[]').length === 1`, 3000, 'custom indicator template saved');
    const templateInfo = await evalJs(`({ options: document.querySelectorAll('.indicator-template-select option').length, saved: JSON.parse(localStorage.getItem('tdxview.indicatorTemplates.v1')||'[]').map(t => t.name), active: JSON.parse(localStorage.getItem('tdxview.indicators.v1')||'{}').rsi?.enabled })`, false);
    console.log('INDICATOR_TEMPLATES', JSON.stringify(templateInfo));
    await evalJs(`document.body.click()`, false);
    await sleep(200);

    // Compare overlay: search a second symbol, plot its percent change, clear it.
    actionLog.push('compare overlay');
    await clickJs(`document.querySelector('.tb-compare-btn')`);
    await waitFor(`document.querySelector('.search-modal-compare') && document.querySelector('.search-input-wrap input')`, 5000, 'compare search modal');
    await setInput('.search-input-wrap input', '贵州茅台');
    await waitFor(`Array.from(document.querySelectorAll('.search-row .search-name')).some(el => el.textContent.includes('贵州茅台'))`, 10000, 'compare search results');
    await clickJs(`Array.from(document.querySelectorAll('.search-row')).find(el => el.textContent.includes('贵州茅台'))`);
    await waitFor(`Array.from(document.querySelectorAll('.legend-indicator')).some(el => el.textContent.includes('对比 贵州茅台'))`, 15000, 'compare overlay series');
    const compareInfo = await evalJs(`({ legend: Array.from(document.querySelectorAll('.legend-indicator')).filter(el => el.textContent.includes('对比')).map(el => el.innerText.replace(/\\n/g,' ')), compare: document.querySelector('.trading-chart')?.dataset.compare, title: document.title })`, false);
    console.log('COMPARE', JSON.stringify(compareInfo));
    await shot('e2e-24-compare.png');
    await clickJs(`document.querySelector('.tb-compare-clear')`);
    await waitFor(`document.querySelector('.trading-chart')?.dataset.compare === '' && !Array.from(document.querySelectorAll('.legend-indicator')).some(el => el.textContent.includes('对比'))`, 5000, 'compare overlay cleared');

    // Draw a trendline with real CDP mouse input.
    actionLog.push('draw trendline');
    await clickJs(`document.querySelector('.draw-tool-btn[aria-label="趋势线"]')`);
    await waitFor(`document.querySelector('.draw-layer.active')`, 3000, 'drawing layer active');
    const box = await evalJs(`(() => { const r = document.querySelector('.draw-layer').getBoundingClientRect(); return {left:r.left, top:r.top, width:r.width, height:r.height}; })()`, false);
    await mouseClick(box.left + box.width * 0.42, box.top + box.height * 0.3);
    await sleep(180);
    await mouseClick(box.left + box.width * 0.68, box.top + box.height * 0.48);
    await waitFor(`(() => { try { const d=JSON.parse(localStorage.getItem('tdxview.drawings.v1')||'{}'); return Object.values(d).some(v => Array.isArray(v) && v.length > 0); } catch(e) { return false; } })()`, 5000, 'trendline saved');
    console.log('DRAWING', await evalJs(`({lines:document.querySelectorAll('.draw-layer line').length, strokes:document.querySelectorAll('.draw-layer > g').length, tool:document.querySelector('.draw-layer').className})`, false));
    await shot('e2e-05-drawing.png');

    // Extended drawing tools: text, Fibonacci retracement, measure, and
    // cursor-based object editing (select / recolor / delete / text edit).
    actionLog.push('text drawing');
    await clickJs(`document.querySelector('.draw-tool-btn[aria-label="文本"]')`);
    await waitFor(`document.querySelector('.draw-layer.active')`, 3000, 'text tool active');
    await mouseClick(box.left + box.width * 0.55, box.top + box.height * 0.22);
    await waitFor(`document.querySelector('.drawing-text-input')`, 5000, 'text input opened');
    await setInput('.drawing-text-input', '关键支撑');
    await evalJs(`document.querySelector('.drawing-text-input').dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }))`, false);
    await waitFor(`!document.querySelector('.drawing-text-input') && Array.from(document.querySelectorAll('.drawing-text text')).some(el => el.textContent.includes('关键支撑'))`, 5000, 'text drawing saved');
    const textDrawingInfo = await evalJs(`({ texts: Array.from(document.querySelectorAll('.drawing-text text')).map(el => el.textContent), stored: Object.values(JSON.parse(localStorage.getItem('tdxview.drawings.v1')||'{}')).flat().filter(d => d.type === 'text').map(d => d.text) })`, false);
    console.log('TEXT_DRAWING', JSON.stringify(textDrawingInfo));

    actionLog.push('fib drawing');
    await clickJs(`document.querySelector('.draw-tool-btn[aria-label="斐波那契"]')`);
    await waitFor(`document.querySelector('.draw-layer.active')`, 3000, 'fib tool active');
    await mouseClick(box.left + box.width * 0.30, box.top + box.height * 0.52);
    await sleep(120);
    await mouseClick(box.left + box.width * 0.62, box.top + box.height * 0.70);
    await waitFor(`document.querySelectorAll('.fib-line').length === 7 && Array.from(document.querySelectorAll('.fib-label')).some(el => el.textContent.includes('61.8%'))`, 5000, 'fibonacci levels drawn');
    const fibInfo = await evalJs(`({ lines: document.querySelectorAll('.fib-line').length, labels: Array.from(document.querySelectorAll('.fib-label')).map(el => el.textContent), stored: Object.values(JSON.parse(localStorage.getItem('tdxview.drawings.v1')||'{}')).flat().filter(d => d.type === 'fib').length })`, false);
    console.log('FIB', JSON.stringify(fibInfo));
    await shot('e2e-27-text-fib.png');

    actionLog.push('measure drawing');
    await clickJs(`document.querySelector('.draw-tool-btn[aria-label="测量"]')`);
    await waitFor(`document.querySelector('.draw-layer.active')`, 3000, 'measure tool active');
    await mouseClick(box.left + box.width * 0.35, box.top + box.height * 0.62);
    await sleep(120);
    await mouseClick(box.left + box.width * 0.60, box.top + box.height * 0.48);
    await waitFor(`document.querySelector('.measure-label')?.textContent.includes('%') && document.querySelector('.measure-label')?.textContent.includes('根')`, 5000, 'measure label drawn');
    const measureInfo = await evalJs(`({ label: document.querySelector('.measure-label')?.textContent, stored: Object.values(JSON.parse(localStorage.getItem('tdxview.drawings.v1')||'{}')).flat().filter(d => d.type === 'measure').length })`, false);
    console.log('MEASURE', JSON.stringify(measureInfo));
    await shot('e2e-28-measure.png');

    actionLog.push('object editing');
    await mouseClick(box.left + box.width * 0.475, box.top + box.height * 0.55);
    await waitFor(`document.querySelector('.drawing-editor')`, 5000, 'measure object selected');
    await waitFor(`document.querySelector('.drawing-editor-label')?.textContent.includes('测量')`, 3000, 'selected object label');
    await clickJs(`document.querySelector('.drawing-editor .drawing-color-btn[aria-label="画线颜色 #ef5350"]')`);
    await waitFor(`Object.values(JSON.parse(localStorage.getItem('tdxview.drawings.v1')||'{}')).flat().some(d => d.type === 'measure' && d.color === '#ef5350')`, 3000, 'selected object recolored');
    await shot('e2e-29-object-editor.png');
    await clickJs(`document.querySelector('.drawing-editor-delete')`);
    await waitFor(`!document.querySelector('.drawing-editor') && !document.querySelector('.measure-label')`, 3000, 'selected measure deleted');
    const editAfterDelete = await evalJs(`({ measures: Object.values(JSON.parse(localStorage.getItem('tdxview.drawings.v1')||'{}')).flat().filter(d => d.type === 'measure').length, textStill: Array.from(document.querySelectorAll('.drawing-text text')).some(el => el.textContent.includes('关键支撑')) })`, false);
    console.log('OBJECT_EDIT', JSON.stringify(editAfterDelete));
    // Select the text object via its hit box and edit its content.
    await mouseClick(box.left + box.width * 0.55, box.top + box.height * 0.22);
    await waitFor(`document.querySelector('.drawing-editor-label')?.textContent.includes('文本')`, 5000, 'text object selected');
    await clickJs(`Array.from(document.querySelectorAll('.drawing-editor-btn')).find(el => el.textContent.includes('编辑文字'))`);
    await waitFor(`document.querySelector('.drawing-text-input')`, 3000, 'text editor reopened');
    await setInput('.drawing-text-input', '关键压力');
    await evalJs(`document.querySelector('.drawing-text-input').dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }))`, false);
    await waitFor(`!document.querySelector('.drawing-text-input') && Array.from(document.querySelectorAll('.drawing-text text')).some(el => el.textContent.includes('关键压力'))`, 5000, 'text object edited');
    const textEditInfo = await evalJs(`({ texts: Array.from(document.querySelectorAll('.drawing-text text')).map(el => el.textContent), stored: Object.values(JSON.parse(localStorage.getItem('tdxview.drawings.v1')||'{}')).flat().filter(d => d.type === 'text').map(d => d.text), total: Object.values(JSON.parse(localStorage.getItem('tdxview.drawings.v1')||'{}')).flat().length })`, false);
    console.log('TEXT_EDIT', JSON.stringify(textEditInfo));

    // ---- bar replay ---------------------------------------------------------
    actionLog.push('bar replay');
    await parkMouse();
    const beforeReplay = await evalJs(`({ date: document.querySelector('.legend-date')?.textContent || '', timeframe: document.querySelector('.legend-timeframe')?.textContent.trim() })`, false);
    await clickJs(`document.querySelector('.replay-launch')`);
    await waitFor(`document.querySelector('.replay-bar') && document.querySelector('.chart-panel')?.dataset.replay === 'on'`, 5000, 'replay mode entered');
    const replayStart = await evalJs(`({ label: document.querySelector('.replay-label')?.innerText.replace(/\\n/g,' '), index: Number(document.querySelector('.replay-label b')?.textContent), legendDate: document.querySelector('.legend-date')?.textContent || '', hasLaunch: Boolean(document.querySelector('.replay-launch')) })`, false);
    console.log('REPLAY_START', JSON.stringify(replayStart));
    if (!(replayStart.index > 0) || replayStart.legendDate === beforeReplay.date || replayStart.hasLaunch) throw new Error('replay did not truncate future bars');
    const replayTotal = await evalJs(`Number(document.querySelector('.replay-label')?.textContent.split('/')[1])`, false);
    await shot('e2e-30-replay.png');
    await clickJs(`document.querySelector('.replay-step-btn')`);
    await waitFor(`Number(document.querySelector('.replay-label b')?.textContent) === ${replayStart.index + 1}`, 3000, 'replay step advances one bar');
    await setSelect('.replay-speed-select', '200');
    await clickJs(`document.querySelector('.replay-play-btn')`);
    await waitFor(`Number(document.querySelector('.replay-label b')?.textContent) > ${replayStart.index + 1}`, 5000, 'replay playback advances');
    await sleep(500);
    await clickJs(`document.querySelector('.replay-play-btn')`);
    await sleep(200);
    const replayPausedAt = await evalJs(`Number(document.querySelector('.replay-label b')?.textContent)`, false);
    await sleep(500);
    const replayStillAt = await evalJs(`Number(document.querySelector('.replay-label b')?.textContent)`, false);
    if (replayStillAt !== replayPausedAt) throw new Error('replay pause did not stop advancing');
    await evalJs(`(() => { const el=document.querySelector('.replay-slider'); const setter=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set; setter.call(el, el.max); el.dispatchEvent(new Event('input',{bubbles:true})); el.dispatchEvent(new Event('change',{bubbles:true})); return true; })()`, false);
    await waitFor(`Number(document.querySelector('.replay-label b')?.textContent) === ${replayTotal}`, 5000, 'replay slider reaches last bar');
    await waitFor(`document.querySelector('.replay-step-btn')?.disabled && document.querySelector('.replay-play-btn')?.disabled`, 3000, 'replay end controls disabled');
    await clickJs(`document.querySelector('.replay-exit-btn')`);
    await waitFor(`!document.querySelector('.replay-bar') && document.querySelector('.chart-panel')?.dataset.replay === 'off'`, 5000, 'replay exited');
    await parkMouse();
    await waitFor(`document.querySelector('.legend-date')?.textContent === ${JSON.stringify(beforeReplay.date)}`, 5000, 'legend date restored after replay');
    const replayInfo = await evalJs(`({ stepFrom: ${replayStart.index}, pausedAt: ${replayPausedAt}, total: ${replayTotal}, restoredDate: document.querySelector('.legend-date')?.textContent, replay: document.querySelector('.chart-panel')?.dataset.replay })`, false);
    console.log('REPLAY', JSON.stringify(replayInfo));

    // Factor lab
    actionLog.push('factor lab');
    await clickText('.topnav-item', '因子库');
    await waitFor(`document.querySelector('.factor-modal') && document.querySelector('.factor-id-big')`, 8000, 'factor modal open');
    await waitFor(`!document.querySelector('.factor-detail-skeleton') && document.querySelectorAll('.factor-metric-card').length === 5 && document.querySelectorAll('.factor-table tbody tr').length >= 10`, 30000, 'factor detail loaded');
    const factorInfo = await evalJs(`({id:document.querySelector('.factor-id-big')?.textContent, metrics:Array.from(document.querySelectorAll('.factor-metric-card')).map(x=>x.innerText.replace(/\\n/g,' ')), rows:document.querySelectorAll('.factor-table tbody tr').length, listCount:document.querySelectorAll('.factor-list-item').length, search:!!document.querySelector('.factor-header-search input')})`, false);
    console.log('FACTOR', JSON.stringify(factorInfo));
    await shot('e2e-06-factorlab.png');

    await clickText('.factor-cat-tab', '趋势与回归');
    await waitFor(`Array.from(document.querySelectorAll('.factor-list-item')).some(el => el.textContent.includes('RSQR20'))`, 5000, 'trend category');
    await clickJs(`Array.from(document.querySelectorAll('.factor-list-item')).find(el => el.textContent.includes('RSQR20'))`);
    // PIT/HFQ factor detail recomputes on demand and may take longer than the old fixed-pool path.
    await waitFor(`document.querySelector('.factor-id-big')?.textContent.trim() === 'RSQR20'`, 90000, 'RSQR20 selected');
    await waitFor(`document.querySelectorAll('.factor-metric-card').length === 5 && document.querySelectorAll('.factor-table tbody tr').length >= 10`, 30000, 'RSQR20 detail loaded');
    const rsqr = await evalJs(`({id:document.querySelector('.factor-id-big')?.textContent, expr:document.querySelector('.factor-expression-row code')?.textContent, metrics:Array.from(document.querySelectorAll('.factor-metric-card strong')).map(x=>x.textContent)})`, false);
    console.log('RSQR20', JSON.stringify(rsqr));
    await shot('e2e-07-factor-rsqr.png');

    // Pick first ranked symbol from the factor table (returns to chart).
    const pickedName = await evalJs(`document.querySelector('.factor-rank-name')?.textContent`, false);
    await clickJs(`document.querySelector('.factor-rank-row')`);
    await waitFor(`!document.querySelector('.factor-modal') && document.title.includes(${JSON.stringify(pickedName)})`, 10000, 'pick symbol from ranking');
    console.log('PICKED', pickedName, '->', await evalJs(`document.title`, false));
    await sleep(600);

    // Qlib expression layers: range, curve and trigger points on the chart.
    actionLog.push('expression layers');
    await clickJs(`document.querySelector('.tb-expr-button')`);
    await waitFor(`document.querySelector('.expression-menu')`, 5000, 'expression menu open');
    let expressionError = '';
    const addExpressionLayer = async (name, expression, mode) => {
      await clickJs(`document.querySelector('.expr-add-btn')`);
      await waitFor(`document.querySelector('.expr-input')`, 3000, 'expression editor open');
      await setInput('.expr-name', name);
      await setInput('.expr-input', expression);
      await clickJs(`document.querySelector('.expr-mode-btn[data-mode="${mode}"]')`);
      if (name === '均线上方区间') {
        await setInput('.expr-input', 'Mean($close, 5) +');
        await clickJs(`document.querySelector('.expr-save')`);
        await waitFor(`document.querySelector('.expr-form-error')`, 5000, 'invalid expression rejected');
        expressionError = await evalJs(`document.querySelector('.expr-form-error')?.innerText`, false);
        console.log('EXPRESSION_ERROR', expressionError);
        await setInput('.expr-input', expression);
      }
      if (name === '均线上方区间') await shot('e2e-12-expression-editor.png');
      await clickJs(`document.querySelector('.expr-save')`);
      await waitFor(`!document.querySelector('.expr-editor')`, 15000, 'expression saved: ' + name);
    };
    await addExpressionLayer('均线上方区间', '$close > Mean($close, 20)', 'range');
    await addExpressionLayer('5周期均价偏离', 'Mean($close, 5) / $close', 'curve');
    await addExpressionLayer('均线上方触发点', '$close > Mean($close, 20)', 'points');
    await waitFor(`document.querySelectorAll('.expr-layer-row').length === 3`, 5000, 'three expression layers listed');
    await waitFor(`Array.from(document.querySelectorAll('.expr-row-status')).filter(el => el.innerText.includes('段区间') || el.innerText.includes('最新') || el.innerText.includes('个触发点')).length === 3`, 30000, 'all expression layers evaluated');
    const expressionPanel = await evalJs(`Array.from(document.querySelectorAll('.expr-layer-row')).map(el => ({name: el.querySelector('.expr-row-title strong')?.textContent, code: el.querySelector('.expr-row-code')?.textContent, mode: el.querySelector('.expr-mode-pill')?.textContent, status: el.querySelector('.expr-row-status')?.innerText.replace(/\\n/g,' ')}))`, false);
    console.log('EXPRESSION_PANEL', JSON.stringify(expressionPanel));
    await shot('e2e-13-expression-manager.png');
    await clickJs(`document.querySelector('.tb-expr-button')`);
    await waitFor(`!document.querySelector('.expression-menu')`, 3000, 'expression menu closed');
    await waitFor(`document.querySelectorAll('.legend-expr').length === 3 && document.querySelectorAll('.expr-range-band').length > 0 && Array.from(document.querySelectorAll('.legend-indicator')).some(el => el.textContent.includes('fx '))`, 12000, 'expression overlays drawn');
    await parkMouse();
    const expressionInfo = await evalJs(`({legend:Array.from(document.querySelectorAll('.legend-expr')).map(el=>el.innerText.replace(/\\n/g,' ')), rangeBands:document.querySelectorAll('.expr-range-band').length, curveLegend:Array.from(document.querySelectorAll('.legend-indicator')).filter(el=>el.textContent.includes('fx ')).map(el=>el.textContent), paneCanvases:document.querySelectorAll('.tv-chart-mount canvas').length})`, false);
    console.log('EXPRESSIONS', JSON.stringify(expressionInfo));
    await shot('e2e-11-expression-layers.png');

    // Strategy tester
    actionLog.push('strategy tester');
    await clickText('.dock-tab', '策略测试');
    await waitFor(`document.querySelector('.strategy-body')`, 5000, 'strategy tab');
    await waitFor(`document.querySelector('.topnav-item[aria-current="page"]')?.textContent.trim() === '图表'`, 3000, 'dock panel keeps chart as the primary nav');
    await waitFor(`document.querySelectorAll('.strategy-metric strong').length === 6 && document.querySelectorAll('.strategy-chart-wrap svg path').length > 1`, 30000, 'backtest completed');
    const strategyInfo = await evalJs(`({metrics:Array.from(document.querySelectorAll('.strategy-metric')).map(x=>x.innerText.replace(/\\n/g,' ')), holding:Array.from(document.querySelectorAll('.strategy-holding-name')).map(x=>x.textContent), footnote:document.querySelector('.strategy-footnote')?.innerText.slice(0,120), paths:document.querySelectorAll('.strategy-chart-wrap svg path').length})`, false);
    console.log('STRATEGY', JSON.stringify(strategyInfo));
    await shot('e2e-08-strategy.png');

    // Data tab
    actionLog.push('data tab');
    await clickText('.dock-tab', '数据仓库');
    await waitFor(`document.querySelector('.data-body .pipeline-row')`, 5000, 'data tab');
    const dataInfo = await evalJs(`({pipeline:document.querySelector('.data-body .pipeline-row')?.innerText, cards:Array.from(document.querySelectorAll('.data-stat-card')).map(x=>x.innerText.replace(/\\n/g,' | ')), path:document.querySelector('.data-path-row code')?.textContent})`, false);
    console.log('DATA', JSON.stringify(dataInfo));
    await shot('e2e-09-data.png');

    // Settings modal
    actionLog.push('settings');
    await clickJs(`document.querySelector('.topbar-icon[aria-label="设置"]')`);
    await waitFor(`document.querySelector('.settings-modal')`, 5000, 'settings modal');
    const settingsInfo = await evalJs(`({sections:Array.from(document.querySelectorAll('.settings-section h3')).map(x=>x.innerText), text:document.querySelector('.settings-modal')?.innerText.includes('stdio JSONL')})`, false);
    console.log('SETTINGS', JSON.stringify(settingsInfo));
    await waitFor(`document.querySelector('[data-snapshot-watch-toggle]')?.checked === true`, 5000, 'snapshot watcher toggle starts enabled');
    await clickJs(`document.querySelector('[data-snapshot-watch-toggle]')`);
    await waitFor(`document.querySelector('[data-snapshot-watch-toggle]')?.checked === false`, 3000, 'snapshot watcher toggle disabled');
    const watchOff = await evalJs(`window.tdxview.snapshotWatch.get()`, true);
    await clickJs(`document.querySelector('[data-snapshot-watch-toggle]')`);
    await waitFor(`document.querySelector('[data-snapshot-watch-toggle]')?.checked === true`, 3000, 'snapshot watcher toggle re-enabled');
    const watchOn = await evalJs(`window.tdxview.snapshotWatch.get()`, true);
    console.log('SNAPSHOT_WATCH_TOGGLE', JSON.stringify({ off: watchOff, on: watchOn }));
    if (watchOff.enabled !== false || watchOn.enabled !== true) throw new Error('snapshot watcher toggle IPC did not change enabled state');
    await waitFor(`document.querySelector('[data-snapshot-due-toggle]')?.checked === true`, 3000, 'due alert toggle starts enabled');
    await clickJs(`document.querySelector('[data-snapshot-due-toggle]')`);
    await waitFor(`document.querySelector('[data-snapshot-due-toggle]')?.checked === false`, 3000, 'due alert disabled');
    const dueOff = await evalJs(`window.tdxview.snapshotWatch.get()`, true);
    await clickJs(`document.querySelector('[data-snapshot-due-toggle]')`);
    await waitFor(`document.querySelector('[data-snapshot-due-toggle]')?.checked === true`, 3000, 'due alert re-enabled');
    const dueOn = await evalJs(`window.tdxview.snapshotWatch.get()`, true);
    console.log('SNAPSHOT_DUE_TOGGLE', JSON.stringify({ off: dueOff, on: dueOn }));
    if (dueOff.dueEnabled !== false || dueOn.dueEnabled !== true) throw new Error('due alert toggle IPC did not change dueEnabled state');
    await shot('e2e-10-settings.png');
    await clickJs(`document.querySelector('.settings-modal .iconbtn')`);
    await waitFor(`!document.querySelector('.settings-modal')`, 3000, 'settings closed');

    // Price alert: add a threshold that is already true -> the edge-trigger
    // evaluator should fire once, persist the rule and notify in-app.
    actionLog.push('price alert');
    await clickJs(`document.querySelector('.alert-bell-btn')`);
    await waitFor(`document.querySelector('.alert-modal') && document.querySelector('.alert-threshold-input')`, 5000, 'alert modal open');
    await setInput('.alert-threshold-input', '1');
    await clickJs(`document.querySelector('.alert-add-btn')`);
    await waitFor(`document.querySelectorAll('.alert-row').length === 1`, 5000, 'alert rule added');
    await waitFor(`document.querySelector('.alert-row')?.dataset.alertState === 'met'`, 20000, 'alert condition evaluated and triggered');
    await waitFor(`Array.from(document.querySelectorAll('.toast')).some(el => el.textContent.includes('预警'))`, 5000, 'alert toast shown');
    const alertInfo = await evalJs(`({ rows: document.querySelectorAll('.alert-row').length, state: document.querySelector('.alert-row')?.dataset.alertState, kind: document.querySelector('.alert-row')?.dataset.alertKind, rowText: document.querySelector('.alert-row')?.innerText.replace(/\\n/g,' ').slice(0,180), stored: JSON.parse(localStorage.getItem('tdxview.alerts.v1')||'[]').map(a => ({ kind: a.kind, enabled: a.enabled, lastState: a.lastState, triggerCount: a.triggerCount })), badge: document.querySelector('.alert-bell-badge')?.textContent })`, false);
    console.log('ALERTS', JSON.stringify(alertInfo));
    await shot('e2e-25-alerts.png');
    await clickJs(`document.querySelector('.alert-test-btn')`);
    await waitFor(`Array.from(document.querySelectorAll('.toast')).some(el => el.textContent.includes('通知'))`, 5000, 'test notification feedback');
    const notificationInfo = await evalJs(`(async () => { const r = await window.tdxview.notify.show({ title: 'TDXView E2E test', body: 'offline notification channel' }); return r; })()`, true);
    console.log('NOTIFY_CHANNEL', JSON.stringify(notificationInfo));
    await clickJs(`document.querySelector('.alert-close')`);
    await waitFor(`!document.querySelector('.alert-modal')`, 3000, 'alert modal closed');

    // Return to a full-height chart workspace before the time-share checks.
    await clickText('.topnav-item', '图表');
    await waitFor(`document.querySelector('.bottom-dock') && !document.querySelector('.bottom-dock.open')`, 3000, 'chart workspace restored');

    // ---- four-chart (quad) layout ----------------------------------------
    actionLog.push('quad chart layout');
    await setSelect('.tb-layout-select', 'quad');
    await waitFor(`document.querySelectorAll('.chart-grid-cell').length === 4 && document.querySelectorAll('.chart-grid-cell .tv-chart-mount canvas').length > 0`, 15000, 'quad layout rendered');
    await waitFor(`Array.from(document.querySelectorAll('.chart-grid-cell')).every(c => c.querySelector('.chart-legend') && !c.querySelector('.chart-loading'))`, 45000, 'all four panes loaded');
    await waitFor(`document.querySelectorAll('.chart-grid-cell .chart-legend').length === 4`, 30000, 'four chart legends ready');
    const quadInfo = await evalJs(`({ cells: document.querySelectorAll('.chart-grid-cell').length, intervals: Array.from(document.querySelectorAll('.chart-grid-cell .pane-interval-select')).map(el => el.value), legends: Array.from(document.querySelectorAll('.chart-grid-cell .chart-legend')).map(el => el.innerText.replace(/\\n/g,' ').slice(0,110)), exprLegends: Array.from(document.querySelectorAll('.chart-grid-cell')).map(c => c.querySelectorAll('.legend-expr').length), canvases: document.querySelectorAll('.chart-grid-cell .tv-chart-mount canvas').length })`, false);
    console.log('QUAD', JSON.stringify(quadInfo));
    if (quadInfo.cells !== 4 || quadInfo.exprLegends.slice(1).some((n) => n > 0)) throw new Error('quad layout structure/expression binding wrong');
    await shot('e2e-26-quad-layout.png');
    await evalJs(`(() => { const el = document.querySelector('.pane-interval-select[data-pane="1"]'); const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set; setter.call(el, '1W'); el.dispatchEvent(new Event('change', {bubbles: true})); return true; })()`, false);
    await waitFor(`document.querySelector('.chart-grid-cell[data-pane="1"]')?.dataset.interval === '1W' && document.querySelector('.chart-grid-cell[data-pane="1"] .legend-timeframe')?.textContent.trim() === '周线'`, 20000, 'pane 1 interval changed to weekly');
    const quadAfter = await evalJs(`({ intervals: Array.from(document.querySelectorAll('.chart-grid-cell .pane-interval-select')).map(el => el.value), mainTimeframe: document.querySelector('.chart-grid-cell[data-pane="0"] .legend-timeframe')?.textContent.trim(), persisted: JSON.parse(localStorage.getItem('tdxview.gridIntervals.v1') || '[]') })`, false);
    console.log('QUAD_AFTER_INTERVAL', JSON.stringify(quadAfter));
    await setSelect('.tb-layout-select', 'single');
    await waitFor(`document.querySelectorAll('.chart-grid-cell').length === 0 && document.querySelector('.chart-panel .chart-legend') && !document.querySelector('.chart-loading')`, 20000, 'quad layout switched back to single');

    // Latest-day time-share chart: price line + cumulative average + prev close.
    actionLog.push('time-share chart');
    await clickText('.tf-btn', '分时');
    await waitFor(`document.querySelector('.chart-source-tag')?.textContent.includes('md.intraday_minute') && document.querySelector('.chart-source-tag')?.textContent.includes('240 根')`, 15000, 'time-share data loaded');
    await waitFor(`!document.querySelector('.chart-loading') && document.querySelector('.legend-timeframe')?.textContent.trim() === '分时' && Array.from(document.querySelectorAll('.legend-indicator')).some(el => el.textContent.includes('分时均价'))`, 15000, 'time-share chart rendered');
    await waitFor(`document.querySelectorAll('.legend-expr.kind-ready').length === 3`, 20000, 'expressions recalculated on time-share');
    await parkMouse();
    const intradayInfo = await evalJs(`({timeframe:document.querySelector('.legend-timeframe')?.textContent.trim(), source:document.querySelector('.chart-source-tag')?.textContent.trim(), indicators:Array.from(document.querySelectorAll('.legend-indicator')).map(el=>el.textContent.trim()), styleValue:document.querySelector('.tb-select-wrap select')?.value, styleLabel:document.querySelector('.tb-select-wrap select')?.selectedOptions[0]?.textContent.trim(), styleDisabled:document.querySelector('.tb-select-wrap select')?.disabled, indicatorDisabled:Array.from(document.querySelectorAll('.tb-button')).find(el=>el.textContent.includes('指标'))?.disabled})`, false);
    console.log('TIME_SHARE', JSON.stringify(intradayInfo));
    await shot('e2e-14-intraday.png');

    actionLog.push('ranking tabs');
    const rankingSpecs = [
      { panel: 'speed', title: '涨速榜', metric: '涨速' },
      { panel: 'gain5m', title: '5分钟涨幅榜', metric: '5分涨幅' },
      { panel: 'hot', title: '成交额榜', metric: '成交额' },
      { panel: 'turnover', title: '换手率榜', metric: '换手率' },
      { panel: 'amplitude', title: '振幅榜', metric: '振幅' },
      { panel: 'gainers', title: '涨幅榜', metric: '涨跌幅' },
      { panel: 'losers', title: '跌幅榜', metric: '涨跌幅' },
    ];
    const rankingInfo = {};
    for (const spec of rankingSpecs) {
      await clickJs(`document.querySelector('.wl-mini-tab[data-panel="${spec.panel}"]')`);
      await waitFor(`document.querySelector('.wl-title-row h2')?.textContent.trim() === ${JSON.stringify(spec.title)} && document.querySelectorAll('.wl-row').length >= 20 && Array.from(document.querySelectorAll('.wl-columns .num')).some(el => el.textContent.trim() === ${JSON.stringify(spec.metric)})`, 20000, 'ranking loaded: ' + spec.panel);
      const info = await evalJs(`(() => { const rows = Array.from(document.querySelectorAll('.wl-row')).slice(0, 40); const values = rows.map(el => { const raw = el.querySelector('.wl-change')?.dataset.metricValue; return raw === '' || raw == null ? null : Number(raw); }).filter(v => v != null && Number.isFinite(v)); return { title: document.querySelector('.wl-title-row h2')?.textContent.trim(), subtitle: document.querySelector('.wl-subtitle')?.textContent.trim(), metric: Array.from(document.querySelectorAll('.wl-columns .num')).map(e=>e.textContent.trim()).pop(), count: document.querySelectorAll('.wl-row').length, sample: rows.slice(0,3).map(el=>el.innerText.replace(/\\n/g,' | ')), values, sorted: values.every((v,i) => i===0 || v <= values[i-1]) }; })()`, false);
      rankingInfo[spec.panel] = info;
      console.log('RANKING', spec.panel, JSON.stringify(info));
      const ordered = spec.panel === 'losers'
        ? info.values.every((v, i) => i === 0 || v >= info.values[i - 1])
        : info.sorted;
      if (!ordered || info.values.length < 10) throw new Error('ranking not sorted: ' + spec.panel);
      if (spec.panel === 'gain5m') await shot('e2e-15-ranking-gain5m.png');
    }
    const rankingTabs = await evalJs(`Array.from(document.querySelectorAll('.wl-mini-tab')).map(el => el.textContent.trim())`, false);
    console.log('RANKING_TABS', JSON.stringify(rankingTabs));

    // Return to the 5-minute chart before the persistence reload.
    await clickText('.tf-btn', '5分');
    await waitFor(`!document.querySelector('.chart-loading') && document.querySelector('.legend-timeframe')?.textContent.trim() === '5分' && document.querySelector('.chart-source-tag')?.textContent.includes('md.intraday_minute')`, 15000, 'back to 5m chart');
    await waitFor(`document.querySelectorAll('.legend-expr.kind-ready').length === 3 && document.querySelectorAll('.expr-range-band').length > 0`, 20000, 'expressions recalculated on 5m');

    // Walk-forward factor rotation: rolling IC/ICIR + lagged selection backtest.
    actionLog.push('factor rotation');
    await clickText('.topnav-item', '因子轮动');
    await waitFor(`document.querySelector('.rotation-modal') && document.querySelector('.rotation-run')`, 5000, 'factor rotation modal open');
    await waitFor(`document.querySelector('.rotation-metrics') && document.querySelectorAll('.rotation-table tbody tr').length > 5 && !document.querySelector('.rotation-loading')`, 90000, 'factor rotation result loaded');
    const rotationInfo = await evalJs(`({ metrics:Array.from(document.querySelectorAll('.rotation-metric')).map(el=>el.innerText.replace(/\\n/g,' ')), rows:document.querySelectorAll('.rotation-table tbody tr').length, legend:Array.from(document.querySelectorAll('.rotation-legend-item')).map(el=>el.dataset.factor), activeLegend:document.querySelectorAll('.rotation-legend-item.active').length, chartPaths:document.querySelectorAll('.rotation-charts .mini-chart svg path').length, summary:document.querySelector('.rotation-summary-line')?.innerText.replace(/\\n/g,' '), firstCutoff:document.querySelector('.rotation-table tbody tr td:nth-child(2)')?.textContent, selectedChipCount:document.querySelectorAll('.rotation-factor-chip').length })`, false);
    console.log('ROTATION', JSON.stringify(rotationInfo));
    await shot('e2e-16-factor-rotation.png');
    await clickJs(`document.querySelector('.rotation-close')`);
    await waitFor(`!document.querySelector('.rotation-modal')`, 3000, 'rotation modal closed');

    // LLM agent: edit the seeded DeepSeek provider so it points at the local
    // OpenAI-compatible mock, save/test it, then send one prompt that triggers
    // a real search_factors tool call and a final answer.
    actionLog.push('llm factor agent');
    await clickText('.topnav-item', 'AI 研究');
    await waitFor(`document.querySelector('.agent-modal') && document.querySelector('.llm-open-settings')`, 5000, 'agent modal open with provider summary');
    await waitFor(`document.querySelector('.agent-llm-pill')?.textContent.includes('LLM 尚未配置')`, 5000, 'initial LLM unconfigured');
    await clickJs(`document.querySelector('.llm-open-settings')`);
    await waitFor(`document.querySelector('dialog.llm-settings-modal[open]') && document.querySelector('.llm-provider-card[data-provider="deepseek"]') && document.querySelector('.llm-base-url')`, 5000, 'llm provider settings open');
    await setInput('.llm-base-url', mockBaseUrl);
    await setInput('.llm-api-key', 'test-key-not-real');
    await clickJs(`document.querySelector('.llm-provider-save')`);
    await waitFor(`document.querySelector('.llm-settings-status.ok')?.textContent.includes('已保存') && document.querySelector('.llm-key-masked')`, 5000, 'deepseek provider saved');
    await clickJs(`document.querySelector('.llm-provider-test')`);
    await waitFor(`document.querySelector('.llm-settings-status.ok')?.textContent.includes('连接成功')`, 10000, 'llm provider test ok');
    await clickJs(`document.querySelector('.llm-settings-close')`);
    await waitFor(`!document.querySelector('dialog.llm-settings-modal[open]')`, 3000, 'llm settings closed');
    await waitFor(`document.querySelector('.agent-llm-pill')?.textContent.includes('LLM 可用 · deepseek / deepseek-chat')`, 5000, 'LLM pill configured');
    await clickJs(`document.querySelector('.llm-test-top')`);
    await waitFor(`document.querySelector('.llm-config-status.ok')?.textContent.includes('连接成功')`, 10000, 'llm top connection verified');
    await setInput('.agent-input', '用工具搜索 ROC 相关因子，并说明下一步如何验证。');
    await waitFor(`document.querySelector('.agent-send') && !document.querySelector('.agent-send').disabled`, 3000, 'agent send enabled');
    await clickJs(`document.querySelector('.agent-send')`);
    await waitFor(`document.querySelector('.agent-message.assistant .agent-trace.done[data-tool="search_factors"]') && Array.from(document.querySelectorAll('.agent-message.assistant .agent-message-text')).some(el => el.textContent.includes('模拟 LLM Agent 团队')) && !document.querySelector('.agent-thinking')`, 30000, 'agent team tool loop completed');
    const agentInfo = await evalJs(`({ pill:document.querySelector('.agent-llm-pill')?.textContent.replace(/\\n/g,' ').trim(), configStatus:document.querySelector('.llm-config-status')?.textContent.trim(), userMessages:document.querySelectorAll('.agent-message.user').length, assistantMessages:document.querySelectorAll('.agent-message.assistant').length, traces:Array.from(document.querySelectorAll('.agent-trace')).map(el=>({tool:el.dataset.tool, done:el.classList.contains('done')})), teamSteps:Array.from(document.querySelectorAll('.agent-team-step')).map(el=>({role:el.querySelector('.agent-team-role')?.textContent, state:el.querySelector('.agent-team-state')?.textContent.trim()})), answer:Array.from(document.querySelectorAll('.agent-message.assistant .agent-message-text')).map(el=>el.textContent).join('\\n').slice(0,1200), teamCountText:document.querySelector('.agent-team-roster h3 span')?.textContent })`, false);
    console.log('AGENT', JSON.stringify(agentInfo));
    if (!Array.isArray(agentInfo.teamSteps) || agentInfo.teamSteps.length < 4) {
      throw new Error('agent team did not render plan + three specialist contributions');
    }
    await shot('e2e-17-ai-agent.png');

    // DSH-style provider management: add a custom provider, discover models,
    // switch to one, delete it and confirm fallback to the seeded provider.
    actionLog.push('llm provider management');
    await clickJs(`document.querySelector('.llm-open-settings')`);
    await waitFor(`document.querySelector('dialog.llm-settings-modal[open]') && document.querySelector('.llm-add-provider')`, 5000, 'llm settings reopened');
    await clickJs(`document.querySelector('.llm-add-provider')`);
    await waitFor(`document.querySelector('.llm-preset-select')`, 3000, 'add provider form');
    await setSelect('.llm-preset-select', 'custom');
    await waitFor(`document.querySelector('.llm-preset-select')?.value === 'custom' && document.querySelector('.llm-provider-id')?.value === ''`, 3000, 'custom preset selected');
    await setInput('.llm-provider-id', 'mock-lab');
    await setInput('.llm-provider-name', 'Mock Lab');
    await setInput('.llm-base-url', mockBaseUrl);
    await setInput('.llm-api-key', 'test-key-not-real');
    await clickJs(`document.querySelector('.llm-provider-save')`);
    await waitFor(`document.querySelector('.llm-provider-card[data-provider="mock-lab"]') && document.querySelector('.llm-settings-status.ok')?.textContent.includes('已添加提供商')`, 5000, 'custom provider added');
    await clickJs(`document.querySelector('.llm-discover-models')`);
    await waitFor(`document.querySelectorAll('.llm-discovered-item').length === 2`, 5000, 'discovered model list');
    await evalJs(`(() => { for (const input of document.querySelectorAll('.llm-discovered-item input:not(:checked)')) input.click(); return true; })()`, false);
    await waitFor(`document.querySelectorAll('.llm-discovered-item input:checked').length === 2`, 3000, 'discovered models picked');
    await clickJs(`document.querySelector('.llm-add-discovered')`);
    await waitFor(`document.querySelector('.llm-models-input')?.value.includes('mock-alpha') && document.querySelector('.llm-models-input')?.value.includes('mock-beta')`, 3000, 'models added to draft');
    await clickJs(`document.querySelector('.llm-provider-save')`);
    await waitFor(`document.querySelector('.llm-settings-status.ok')?.textContent.includes('已保存') && document.querySelectorAll('.llm-model-pick').length >= 2`, 5000, 'custom provider saved with models');
    await clickJs(`Array.from(document.querySelectorAll('.llm-model-pick')).find(el => el.textContent.includes('mock-alpha'))`);
    await waitFor(`document.querySelector('.llm-model-pick.active')?.textContent.includes('mock-alpha')`, 5000, 'custom active model selected');
    await shot('e2e-18-llm-provider-settings.png');
    await clickJs(`document.querySelector('.llm-settings-close')`);
    await waitFor(`!document.querySelector('dialog.llm-settings-modal[open]')`, 3000, 'llm settings closed after custom');
    await waitFor(`document.querySelector('.agent-llm-pill')?.textContent.includes('mock-lab / mock-alpha')`, 5000, 'LLM model switch reflected');
    const llmProviderInfo = await evalJs(`(async () => { const c = await window.tdxview.llm.getConfig(); return { providerCount:c.providers.length, activeProviderId:c.activeProviderId, activeModel:c.activeModel, providers:c.providers.map(p=>({id:p.id,name:p.name,models:p.models,hasStoredKey:p.hasStoredKey,keyMasked:p.keyMasked,keySource:p.keySource,secureStorage:p.secureStorage})), plainKeyLeakedToRenderer:JSON.stringify(c).includes('test-key-not-real') }; })()`, true);
    console.log('LLM_PROVIDERS', JSON.stringify(llmProviderInfo));
    await clickJs(`document.querySelector('.llm-open-settings')`);
    await waitFor(`document.querySelector('dialog.llm-settings-modal[open]') && document.querySelector('.llm-provider-card[data-provider="mock-lab"]')`, 5000, 'llm settings reopened for delete');
    await clickJs(`document.querySelector('.llm-provider-card[data-provider="mock-lab"]')`);
    await waitFor(`document.querySelector('.llm-provider-name')?.value === 'Mock Lab'`, 3000, 'custom provider selected');
    await clickJs(`document.querySelector('.llm-provider-delete')`);
    await waitFor(`!document.querySelector('.llm-provider-card[data-provider="mock-lab"]') && document.querySelector('.llm-settings-status.ok')?.textContent.includes('已删除')`, 5000, 'custom provider deleted');
    await clickJs(`document.querySelector('.llm-settings-close')`);
    await waitFor(`!document.querySelector('dialog.llm-settings-modal[open]')`, 3000, 'llm settings closed after delete');
    await waitFor(`document.querySelector('.agent-llm-pill')?.textContent.includes('deepseek / deepseek-chat')`, 5000, 'active model fallback after delete');
    await clickJs(`document.querySelector('.llm-open-settings')`);
    await waitFor(`document.querySelector('dialog.llm-settings-modal[open]') && document.querySelector('.llm-key-replace')`, 5000, 'deepseek key settings reopened');
    await clickJs(`document.querySelector('.llm-key-replace')`);
    await waitFor(`document.querySelector('.llm-api-key')`, 3000, 'key replacement input');
    await setInput('.llm-api-key', 'replacement-key-5678');
    await clickJs(`document.querySelector('.llm-provider-save')`);
    await waitFor(`document.querySelector('.llm-settings-status.ok')?.textContent.includes('已保存') && document.querySelector('.llm-key-masked')?.textContent.includes('5678')`, 5000, 'replacement key saved');
    await clickJs(`document.querySelector('.llm-key-clear')`);
    await waitFor(`document.querySelector('.llm-key-clear-note')`, 3000, 'clear key staged');
    await clickJs(`document.querySelector('.llm-provider-save')`);
    await waitFor(`document.querySelector('.llm-settings-status.ok')?.textContent.includes('已保存') && document.querySelector('.llm-key-state.missing')`, 5000, 'stored key cleared');
    await clickJs(`document.querySelector('.llm-settings-close')`);
    await waitFor(`!document.querySelector('dialog.llm-settings-modal[open]')`, 3000, 'llm settings closed after clear');
    await waitFor(`document.querySelector('.agent-llm-pill')?.textContent.includes('LLM 尚未配置')`, 5000, 'LLM pill unconfigured after key clear');
    const llmKeyManagement = await evalJs(`(async () => { const c = await window.tdxview.llm.getConfig(); const p = c.providers.find(x => x.id === 'deepseek'); return { providerCount:c.providers.length, activeProviderId:c.activeProviderId, activeModel:c.activeModel, deepseekHasStoredKey:p.hasStoredKey, deepseekHasKey:p.hasKey, configured:c.configured, pill:document.querySelector('.agent-llm-pill')?.textContent.trim() }; })()`, true);
    console.log('LLM_KEY_MANAGEMENT', JSON.stringify(llmKeyManagement));
    await clickJs(`document.querySelector('.agent-close')`);
    await waitFor(`!document.querySelector('.agent-modal')`, 3000, 'agent modal closed');

    // Auto factor research: deterministic split + screening + combination gate
    // + persistent research ledger, then idempotent reuse of the same snapshot.
    actionLog.push('auto factor research');
    await evalJs(`window.localStorage.setItem('tdxview.strictResearch.lastSeenAsOf', '2026-12-17')`, false);
    await clickText('.topnav-item', '自动研究');
    await waitFor(`document.querySelector('.research-modal') && document.querySelector('.research-factors')`, 5000, 'auto research modal open');
    await waitFor(`document.querySelector('.strict-snapshot-notice')?.textContent.includes('2026-12-17') && document.querySelector('.strict-snapshot-notice')?.textContent.includes('2026-12-18')`, 5000, 'new snapshot notice visible');
    // M1 computes 26 factors over the full PIT union history; default legacy round is ~3 minutes on this machine.
    await waitFor(`document.querySelector('.research-decision') && document.querySelectorAll('.research-candidate-row').length >= 10 && !document.querySelector('.research-banner.running')`, 300000, 'auto research round loaded');
    const researchInfo = await evalJs(`({ decision:document.querySelector('.research-decision')?.innerText.replace(/\\n/g,' '), gatePassed:Number(document.querySelector('.research-decision')?.dataset.gatePassed), evaluated:Number(document.querySelector('[data-metric="evaluated"] strong')?.textContent), passed:Number(document.querySelector('[data-metric="passed"] strong')?.textContent), trials:Number(document.querySelector('[data-metric="trials"] strong')?.textContent), seeds:document.querySelector('[data-metric="seeds"] em')?.textContent.trim(), rows:document.querySelectorAll('.research-candidate-row').length, validRows:document.querySelectorAll('.research-candidate-row[data-status="validated"]').length, split:document.querySelector('.research-split-bar')?.innerText.replace(/\\n/g,' '), historyRows:document.querySelectorAll('.research-history-row').length, summary:Array.from(document.querySelectorAll('.research-summary-grid > div')).map(el=>el.innerText.replace(/\\n/g,' ')).slice(0,6), firstCandidate:document.querySelector('.research-candidate-row')?.dataset.candidateId, firstStatus:document.querySelector('.research-candidate-row')?.dataset.status })`, false);
    console.log('RESEARCH', JSON.stringify(researchInfo));
    await shot('e2e-19-auto-research.png');
    await clickJs(`document.querySelector('.research-candidate-row')`);
    await waitFor(`document.querySelector('.research-candidate-detail')`, 3000, 'research candidate detail opened');
    const researchDetail = await evalJs(`({ candidate:document.querySelector('.research-candidate-row[aria-expanded="true"]')?.dataset.candidateId, gateChecks:document.querySelectorAll('.research-candidate-detail .research-gate-chip').length, failedReason:document.querySelector('.research-fail-reason')?.innerText.trim()||null, segments:Array.from(document.querySelectorAll('.research-seg-table tbody tr')).map(el=>el.innerText.replace(/\\n/g,' ')), backtest:Array.from(document.querySelectorAll('.research-backtest-metrics > div')).map(el=>el.innerText.replace(/\\n/g,' ')) })`, false);
    console.log('RESEARCH_DETAIL', JSON.stringify(researchDetail));
    await shot('e2e-20-auto-research-detail.png');
    await clickJs(`document.querySelector('.research-candidate-row[aria-expanded="true"]')`);
    await clickJs(`document.querySelector('.research-run')`);
    await waitFor(`document.querySelector('.research-notice')?.textContent.includes('复用既有轮次')`, 10000, 'auto research reuse notice');
    const researchReuse = await evalJs(`({ historyRows:document.querySelectorAll('.research-history-row').length, trials:Number(document.querySelector('[data-metric="trials"] strong')?.textContent), notice:document.querySelector('.research-notice')?.innerText.replace(/\\n/g,' '), roundHead:document.querySelector('.research-round-head h2')?.textContent.trim() })`, false);
    console.log('RESEARCH_REUSE', JSON.stringify(researchReuse));
    // One trigger: mine factors, pass eligible positive winners into rotation,
    // then render one explicit use / cash / observe decision.
    actionLog.push('one-trigger auto decision');
    await clickJs(`document.querySelector('[data-auto-decision-run="1"]')`);
    await waitFor(`document.querySelector('.auto-decision') && !document.querySelector('.auto-decision-error') && !document.querySelector('[data-auto-decision-run="1"]')?.disabled`, 300000, 'one-trigger auto decision completed');
    const autoDecisionInfo = await evalJs(`({ action:document.querySelector('.auto-decision')?.dataset.autoDecision, headline:document.querySelector('.auto-decision-head strong')?.innerText.trim(), detail:document.querySelector('.auto-decision-detail')?.innerText.trim(), chain:document.querySelector('.auto-decision-chain')?.innerText.replace(/\\n/g,' '), factors:Array.from(document.querySelectorAll('.auto-decision-factors span')).map(el=>el.innerText.replace(/\\n/g,' ')), error:document.querySelector('.auto-decision-error')?.innerText||null })`, false);
    console.log('AUTO_DECISION', JSON.stringify(autoDecisionInfo));
    if (!['use', 'cash', 'observe', 'blocked'].includes(autoDecisionInfo.action) || !autoDecisionInfo.headline) throw new Error('one-trigger auto decision did not render a valid decision');
    await shot('e2e-21-auto-decision.png');
    // Strict P2 panel: train/validation-only screen, freeze, and consumed-holdout blocking.
    actionLog.push('strict P2 research');
    await waitFor(`document.querySelector('.strict-g0b')?.textContent.includes('G0b 未就绪') && document.querySelector('.strict-g0b')?.textContent.includes('pit_st')`, 5000, 'strict G0b gap warning visible');
    await waitFor(`document.querySelector('.strict-g0b')?.textContent.includes('涨停候选') && document.querySelector('.strict-g0b')?.textContent.includes('尚未接入回测/gate')`, 5000, 'partial tradability diagnostics visible');
    const tradToggleBefore = await evalJs(`document.querySelector('[data-strict-trad-gate="requireTradability"]')?.checked`, false);
    if (tradToggleBefore !== false) throw new Error('requireTradability checkbox should default to unchecked');
    await clickJs(`document.querySelector('[data-strict-trad-gate="requireTradability"]')`);
    await waitFor(`document.querySelector('[data-strict-trad-gate="requireTradability"]')?.checked === true`, 3000, 'requireTradability checkbox checked');
    await setInput('.research-factors', 'ROC20');
    await waitFor(`document.querySelector('.research-factors')?.value === 'ROC20'`, 3000, 'strict candidate list set');
    await clickJs(`Array.from(document.querySelectorAll('.strict-actions button')).find((b) => b.textContent.includes('严格预筛'))`);
    await waitFor(`document.querySelector('.strict-batch') && document.querySelectorAll('.strict-candidate-list .strict-candidate').length >= 1 && document.querySelector('.strict-counts')?.textContent.includes('预筛 1 / 1')`, 30000, 'strict P2 screen completed');
    await waitFor(`document.querySelector('.strict-split')?.textContent.includes('涨跌停暴露') && document.querySelector('.strict-split')?.textContent.includes('仅诊断，未剔除')`, 5000, 'validation tradability exposure visible');
    await waitFor(`document.querySelector('.strict-candidate')?.textContent.includes('约束影子门 通过') && document.querySelector('.strict-candidate')?.textContent.includes('exit 跌停顺延至可卖后超额') && document.querySelector('.strict-candidate')?.textContent.includes('选中行受限') && document.querySelector('.strict-candidate')?.textContent.includes('规则未知')`, 5000, 'tradability shadow and constrained metrics visible');
    await clickJs(`Array.from(document.querySelectorAll('.strict-actions button')).find((b) => b.textContent.includes('冻结'))`);
    await waitFor(`document.querySelector('.strict-counts')?.textContent.includes('冻结 1') && document.querySelector('.strict-next')?.textContent.includes('留出已消费')`, 5000, 'strict P2 frozen and holdout blocked');
    const strictInfo = await evalJs(`({ batch:document.querySelector('.strict-batch-head b')?.textContent.trim(), counts:document.querySelector('.strict-counts')?.textContent.trim(), candidate:document.querySelector('.strict-candidate')?.dataset.candidateId, status:document.querySelector('.strict-candidate')?.className, brief:document.querySelector('.strict-next')?.innerText.replace(/\\n/g,' '), revealDisabled:Array.from(document.querySelectorAll('.strict-actions button')).find((b) => b.textContent.includes('揭盲'))?.disabled, rows:document.querySelectorAll('.strict-candidate').length })`, false);
    console.log('STRICT_P2', JSON.stringify(strictInfo));
    if (!strictInfo.batch || strictInfo.revealDisabled !== true) throw new Error('strict P2 holdout was not blocked after legacy consumption');
    const strictGateOption = await evalJs(`(async () => { const r = await window.tdxview.request('factor_research_p2_detail', { batchId: ${JSON.stringify(strictInfo.batch)} }); const c = r.screen?.candidates?.[0]; return { requireTradability:r.manifest?.params?.requireTradability, checkKeys:(c?.gate?.checks || []).map(x => x.key), totalChecks:c?.gate?.totalChecks, shadowPassed:c?.tradabilityShadow?.passed }; })()`, true);
    console.log('STRICT_GATE_OPTION', JSON.stringify(strictGateOption));
    if (strictGateOption.requireTradability !== true || !strictGateOption.checkKeys?.includes('entryConstrainedExcess') || !strictGateOption.checkKeys?.includes('exitDelayedExcess') || strictGateOption.totalChecks !== 11) throw new Error('strict tradability gate option was not applied');
    await shot('e2e-18-strict-p2.png');
    // Human pre-registration form: an idea card is created, never treated as evidence.
    actionLog.push('hypothesis card UI');
    await clickJs(`document.querySelector('.strict-hyp-form summary')`);
    await setInput('[data-hyp-field="title"]', 'E2E 测试假设');
    await setInput('[data-hyp-field="factors"]', 'ROC5');
    await setSelect('[data-hyp-field="horizon"]', '10');
    await setInput('[data-hyp-field="thesis"]', '只用于端到端验证假设卡登记，不是研究结论。');
    await setInput('[data-hyp-field="falsify"]', '验证窗 bootstrap 下界 <= 0\n验证窗 HAC p 的 BH q > 0.10');
    await clickJs(`document.querySelector('.strict-hyp-actions button[type="submit"]')`);
    await waitFor(`document.querySelector('.strict-notice')?.textContent.includes('已登记人工假设卡') && document.querySelector('.strict-hypotheses')?.textContent.includes('E2E 测试假设')`, 10000, 'hypothesis card registered');
    const hypothesisCard = await evalJs(`({ notice:document.querySelector('.strict-notice')?.innerText.trim(), list:document.querySelector('.strict-hypotheses')?.innerText.replace(/\\n/g,' '), title:document.querySelector('[data-hyp-field="title"]')?.value || '' })`, false);
    console.log('HYPOTHESIS_CARD', JSON.stringify(hypothesisCard));
    if (!hypothesisCard.notice?.includes('idea') || hypothesisCard.title !== '') throw new Error('hypothesis card registration UI did not complete as expected');
    await shot('e2e-18b-hypothesis-card.png');
    await clickJs(`document.querySelector('.strict-hyp-pick')`);
    await waitFor(`document.querySelector('.research-factors')?.value === 'ROC5' && document.querySelector('[data-research-horizon]')?.value === '10'`, 3000, 'hypothesis quick-link applies factors and horizon');
    const linkedHypothesisId = await evalJs(`document.querySelector('[data-strict-hypothesis-link]')?.value || ''`, false);
    if (!linkedHypothesisId) throw new Error('hypothesis quick-link did not select the current pre-screen hypothesis');
    console.log('HYPOTHESIS_LINK', JSON.stringify({ linkedHypothesisId }));
    actionLog.push('hypothesis review UI');
    const reviewHypothesisId = await evalJs(`document.querySelector('[data-review-field="hypothesisId"]')?.value || ''`, false);
    if (!reviewHypothesisId) throw new Error('review form has no hypothesis card to select');
    await clickJs(`document.querySelector('[data-review-field="hypothesisId"]').closest('details').querySelector('summary')`);
    await setSelect('[data-review-field="outcome"]', 'still_open');
    await setInput('[data-review-field="evidenceBatchId"]', strictInfo.batch);
    await setInput('[data-review-field="note"]', 'E2E：仅验证复核追加流程，不构成因子结论。');
    await setInput('[data-review-field="nextCheck"]', '2027-02-01');
    await clickJs(`document.querySelector('[data-review-field="outcome"]').closest('form').querySelector('button[type="submit"]')`);
    await waitFor(`document.querySelector('.strict-notice')?.textContent.includes('still_open')`, 10000, 'hypothesis review still_open appended');
    const deferredReview = await evalJs(`(async () => { const r = await window.tdxview.request('factor_research_hypothesis_list', {}); const h = (r.hypotheses || []).find(x => x.hypothesisId === ${JSON.stringify(reviewHypothesisId)}); return { status:h?.status, nextCheck:h?.nextCheck, due:h?.due, lastReview:h?.lastReview?.outcome }; })()`, true);
    await waitFor(`document.querySelector('[data-review-field="outcome"]').closest('form').querySelector('button[type="submit"]')?.disabled === false`, 5000, 'review form ready for second submission');
    await setSelect('[data-review-field="outcome"]', 'falsified');
    await setInput('[data-review-field="nextCheck"]', '');
    await setInput('[data-review-field="note"]', 'E2E：复核为 falsified，不构成因子结论。');
    await clickJs(`document.querySelector('[data-review-field="outcome"]').closest('form').querySelector('button[type="submit"]')`);
    await waitFor(`document.querySelector('.strict-notice')?.textContent.includes('falsified') && document.querySelector('.strict-hypotheses')?.textContent.includes('falsified')`, 10000, 'hypothesis review falsified appended');
    const hypothesisReview = await evalJs(`({ notice:document.querySelector('.strict-notice')?.innerText.trim(), list:document.querySelector('.strict-hypotheses')?.innerText.replace(/\\n/g,' '), id:${JSON.stringify(reviewHypothesisId)} })`, false);
    console.log('HYPOTHESIS_REVIEW', JSON.stringify({ deferral: deferredReview, final: hypothesisReview }));
    if (deferredReview.status !== 'idea' || deferredReview.nextCheck !== '2027-02-01' || deferredReview.due !== false || deferredReview.lastReview !== 'still_open') throw new Error('still_open review did not defer nextCheck');
    if (!hypothesisReview.notice?.includes('falsified') || !hypothesisReview.list?.includes('falsified')) throw new Error('hypothesis review UI did not append falsified outcome');
    await shot('e2e-18c-hypothesis-review.png');
    await clickJs(`document.querySelector('.research-close')`);
    await waitFor(`!document.querySelector('.research-modal')`, 3000, 'auto research modal closed');

    // Optional real-network check (TDXVIEW_E2E_LIVE=1): the data-state pill is
    // an aria-pressed switch.  Turning it on overlays a live upstream quote,
    // watchlist and chart; turning it off returns to the local snapshot.  The
    // default offline E2E never opens an upstream connection.
    let liveUpstreamInfo = null;
    if (process.env.TDXVIEW_E2E_LIVE === '1') {
      actionLog.push('optional live upstream');
      await clickJs(`document.querySelector('.wl-mini-tab[data-panel="watchlist"]')`);
      await waitFor(`document.querySelectorAll('.wl-row').length >= 10`, 10000, 'local watchlist loaded before live toggle');
      await waitFor(`document.querySelector('.datastate-pill')?.getAttribute('aria-pressed') === 'false'`, 3000, 'live pill initially off');
      await clickJs(`document.querySelector('.datastate-pill')`);
      await waitFor(`document.querySelector('.datastate-pill')?.dataset.liveState === 'live' && document.querySelector('.datastate-pill')?.getAttribute('aria-pressed') === 'true'`, 30000, 'optional live quote loaded');
      await waitFor(`document.querySelector('.chart-source-tag')?.textContent.includes('tdx:') && document.querySelector('.chart-source-tag')?.textContent.includes('实时')`, 30000, 'optional live chart loaded');
      await waitFor(`document.querySelectorAll('.wl-row[data-live="true"]').length >= 5`, 30000, 'optional live watchlist loaded');
      await waitFor(`document.querySelector('.rs-quote-note')?.textContent.includes('上游实时快照')`, 5000, 'optional live sidebar state');
      liveUpstreamInfo = await evalJs(`({ symbol:document.querySelector('.topbar-search-code')?.textContent, price:document.querySelector('.rs-big-price')?.textContent.trim(), quoteNote:document.querySelector('.rs-quote-note')?.textContent.trim(), pill:document.querySelector('.datastate-pill')?.innerText.replace(/\\n/g,' '), pressed:document.querySelector('.datastate-pill')?.getAttribute('aria-pressed'), chartSource:document.querySelector('.chart-source-tag')?.innerText.replace(/\\n/g,' '), chartLive:document.querySelector('.chart-source-tag')?.classList.contains('live'), watchlistLiveRows:document.querySelectorAll('.wl-row[data-live="true"]').length, watchlistFooter:document.querySelector('.wl-footer')?.innerText.replace(/\\n/g,' '), headerSub:document.querySelector('.rs-header-sub')?.textContent })`, false);
      console.log('LIVE_UPSTREAM', JSON.stringify(liveUpstreamInfo));
      await shot('e2e-21-live-upstream.png');
      await clickText('.tf-btn', '分时');
      await waitFor(`document.querySelector('.legend-timeframe')?.textContent.trim() === '分时' && document.querySelector('.chart-source-tag')?.textContent.includes('tdx:tick-chart') && document.querySelector('.chart-source-tag')?.textContent.includes('实时')`, 30000, 'optional live intraday loaded');
      console.log('LIVE_INTRADAY_PROBE', await evalJs(`JSON.stringify({ visibleBars:document.querySelector('.tv-chart-mount')?.dataset.visibleBars, visibleRange:document.querySelector('.tv-chart-mount')?.dataset.visibleRange, attrNames:Array.from(document.querySelector('.tv-chart-mount')?.attributes||[]).map(a=>a.name) })`, false));
      await waitFor(`Number(document.querySelector('.tv-chart-mount')?.dataset.visibleBars) >= 240`, 10000, 'fixed 240-minute intraday axis width');
      liveUpstreamInfo.liveIntraday = await evalJs(`({ chartSource:document.querySelector('.chart-source-tag')?.innerText.replace(/\\n/g,' '), visibleBars:Number(document.querySelector('.tv-chart-mount')?.dataset.visibleBars), legend:document.querySelector('.chart-legend')?.innerText.slice(0,220), timeframe:document.querySelector('.legend-timeframe')?.textContent.trim() })`, false);
      console.log('LIVE_INTRADAY', JSON.stringify(liveUpstreamInfo.liveIntraday));
      await shot('e2e-22-live-intraday-4h.png');
      await clickText('.tf-btn', '5分');
      await waitFor(`document.querySelector('.chart-source-tag')?.textContent.includes('tdx:kline')`, 30000, 'live 5m chart restored');
      await clickJs(`document.querySelector('.datastate-pill')`);
      await waitFor(`document.querySelector('.datastate-pill')?.getAttribute('aria-pressed') === 'false' && document.querySelector('.datastate-pill')?.dataset.liveState === 'idle'`, 3000, 'live mode disabled');
      await waitFor(`document.querySelector('.chart-source-tag') && !document.querySelector('.chart-source-tag')?.textContent.includes('tdx:')`, 30000, 'local chart after live off');
    }

    // Expression layers persist across a renderer reload (localStorage).
    await send('Page.reload', { ignoreCache: true });
    await waitFor(`document.querySelectorAll('.wl-row').length >= 10 && document.querySelectorAll('.tv-chart-mount canvas').length > 0`, 25000, 'reloaded shell');
    await waitFor(`document.querySelectorAll('.legend-expr').length === 3 && document.querySelectorAll('.expr-range-band').length > 0`, 30000, 'expression layers restored after reload');
    const reloadedExpressions = await evalJs(`({title:document.title, layers:document.querySelectorAll('.legend-expr').length, bands:document.querySelectorAll('.expr-range-band').length, session:JSON.parse(localStorage.getItem('tdxview.expressionLayers.v1')||'[]').length})`, false);
    console.log('RELOADED_EXPRESSIONS', JSON.stringify(reloadedExpressions));
    const persistedUi = await evalJs(`({ scale: document.querySelector('.tb-scale-select')?.value, adjust: document.querySelector('.tb-adjust-select')?.value, alertBadge: document.querySelector('.alert-bell-badge')?.textContent || '', alertRules: JSON.parse(localStorage.getItem('tdxview.alerts.v1')||'[]').length, templates: JSON.parse(localStorage.getItem('tdxview.indicatorTemplates.v1')||'[]').length, rsiEnabled: JSON.parse(localStorage.getItem('tdxview.indicators.v1')||'{}').rsi?.enabled, compare: document.querySelector('.trading-chart')?.dataset.compare })`, false);
    console.log('PERSISTED_UI', JSON.stringify(persistedUi));

    const resources = await evalJs(`performance.getEntriesByType('resource').map(r=>r.name).filter(n=>n.startsWith('http'))`, false);
    console.log('HTTP_RESOURCES', JSON.stringify(resources));
    console.log('ERRORS', errors.length);
    const summary = {
      ok: errors.length === 0,
      initial,
      navAudit,
      navModalSwap,
      navDeepLink,
      factorInfo,
      rsqr,
      pickedName,
      expressionPanel,
      expressionInfo,
      expressionError,
      intradayInfo,
      rankingInfo,
      rankingTabs,
      rotationInfo,
      agentInfo,
      llmProviderInfo,
      llmKeyManagement,
      researchInfo,
      researchDetail,
      researchReuse,
      autoDecisionInfo,
      liveUpstreamInfo,
      mockLlm: { requests: mockState.requests, modelDiscoveries: mockState.modelDiscoveries, toolCalls: mockState.toolCalls, final: mockState.final, answers: mockState.answers.length },
      reloadedExpressions,
      strategyInfo,
      dataInfo,
      settingsInfo,
      qfqInfo,
      indicatorParamInfo,
      templateInfo,
      compareInfo,
      alertInfo,
      notificationInfo,
      quadInfo,
      quadAfter,
      textDrawingInfo,
      fibInfo,
      measureInfo,
      editAfterDelete,
      textEditInfo,
      replayInfo,
      persistedUi,
      resources,
      errors,
      actions: actionLog,
      userAgent: await evalJs(`navigator.userAgent`, false),
    };
    fs.writeFileSync(path.join(outDir, 'e2e-result.json'), JSON.stringify(summary, null, 2));
    console.log('E2E_SUCCESS');
    try {
      await evalJs(`window.tdxview.windowControls.close(); 'closing'`, false);
    } catch (_) {}
    await sleep(1200);
  } catch (err) {
    console.error('E2E_FAILED', err.message);
    try {
      await shot('e2e-failure.png');
      console.log('FAILURE_DOM', await evalJs(`document.body.innerText.slice(0,2500)`, false));
    } catch (_) {}
    fs.writeFileSync(path.join(outDir, 'e2e-failure.json'), JSON.stringify({ error: err.message, errors, actions: actionLog }, null, 2));
    process.exitCode = 1;
  } finally {
    try { ws.close(); } catch (_) {}
    await sleep(300);
    if (child.exitCode === null) child.kill();
    try { await new Promise((resolve) => mockServer.close(resolve)); } catch (_) {}
    if (errors.length) console.log('COLLECTED_ERRORS', JSON.stringify(errors.slice(0, 5)));
    const logTail = electronLog.split(/\r?\n/).slice(-20).join('\n');
    fs.writeFileSync(path.join(outDir, 'e2e-electron.log'), electronLog);
    console.log('ELECTRON_LOG_TAIL', logTail.slice(-1600));
  }
})();
