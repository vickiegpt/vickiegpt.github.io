/* Browser-only, bring-your-own-key chat. No credentials or conversations are persisted. */
(() => {
  'use strict';
  function normalizeApiBase(value) {
    const url = new URL(value.trim());
    if (url.protocol !== 'https:' || url.username || url.password || url.search || url.hash) {
      throw new Error('invalidBase');
    }
    url.pathname = url.pathname.replace(/\/+$/, '').replace(/\/chat\/completions$/, '');
    if (!url.pathname || url.pathname === '/') url.pathname = '/v1';
    return url.href.replace(/\/$/, '');
  }
  function readReply(data) {
    const message = data?.choices?.[0]?.message;
    const content = typeof message?.content === 'string' ? message.content :
      Array.isArray(message?.content) ? message.content.filter(part => part.type === 'text').map(part => part.text || '').join('\n') : message?.refusal;
    if (typeof content !== 'string' || !content.trim()) throw new Error('emptyReply');
    return content.trim();
  }
  // Pure helpers are also exercised by the repository's tests.
  if (typeof module !== 'undefined' && module.exports) module.exports = {normalizeApiBase, readReply};
  if (typeof document === 'undefined' || !document.getElementById('agent-chat')) return;

  const byId = id => document.getElementById(`agent-${id}`);
  const ui = Object.fromEntries(['settings', 'base', 'key', 'model', 'models', 'load-models', 'forget', 'messages', 'form', 'input', 'send', 'stop', 'retry', 'status', 'new'].map(id => [id, byId(id)]));
  const copy = {
    en: {
      welcome: 'Hi, I’m your Zettai agent. Connect your API key and model above, then ask about agent workflows, the platform, or a technical problem.',
      idle: 'Connect your API to start a conversation.', ready: 'Ready to send to your API.', thinking: 'Waiting for your model…', loading: 'Loading available models…', loaded: 'Models loaded. Choose a model and send your question.',
      invalidBase: 'Enter an HTTPS API base URL without a query, password, or fragment.', missingKey: 'Enter your API key to connect.', missingModel: 'Load models or enter a model ID first.', emptyReply: 'The model returned no text. Try another model or retry.',
      auth: 'Your API rejected access. Check the key and its permissions.', rate: 'Your API reached its rate or credit limit. Check your account and retry.', unavailable: 'Your API is unavailable. Please try again later.',
      network: 'Cannot connect. Check the API address, network, and whether the server allows browser access from this website.', invalidResponse: 'The API did not return a compatible JSON response.', noModels: 'No models were listed. Enter a model ID manually.',
      stopped: 'Request stopped. The provider may still process or bill the request.', timeout: 'The request timed out. Try again or choose a faster model.', cleared: 'API key cleared. Enter a key to reconnect.',
      changed: 'API settings changed. Previous messages are not sent to the new configuration.', done: 'Response received.', http: 'The API could not complete the request',
      placeholder: 'Ask about agents, infrastructure, or your next project…', keyPlaceholder: 'Your API key', modelPlaceholder: 'Load models or enter an ID', you: 'You', assistant: 'Zettai Agent',
      api: 'How do I integrate the Zettai Agent API into a coding agent workflow?', memory: 'How does CXL memory help with KV cache and agent state?', pilot: 'Help me plan a small pilot deployment for a coding agent.'
    },
    zh: {
      welcome: '你好，我是你的 Zettai 智能体。在上方连接你自己的 API Key 和模型，就可以讨论智能体工作流、平台能力或技术问题。',
      idle: '连接你的 API，开始对话。', ready: '已填写配置，可以向你的 API 发送消息。', thinking: '正在等待你的模型回复…', loading: '正在读取可用模型…', loaded: '模型列表已读取。选择模型后即可提问。',
      invalidBase: '请输入 HTTPS API 地址，不要包含查询参数、密码或片段。', missingKey: '请填写你自己的 API Key。', missingModel: '请先读取模型列表，或填写模型 ID。', emptyReply: '模型未返回文本。请更换模型或重试。',
      auth: 'API 拒绝访问，请检查密钥及其权限。', rate: 'API 已达到请求频率或额度限制，请检查账户后重试。', unavailable: 'API 服务暂时不可用，请稍后重试。',
      network: '无法连接，请检查 API 地址、网络，以及服务端是否允许本站跨域访问。', invalidResponse: 'API 未返回兼容的 JSON 响应。', noModels: '接口未列出模型，请手动填写模型 ID。',
      stopped: '已停止等待回复；服务端仍可能继续处理或计费。', timeout: '请求超时，请重试或选择响应更快的模型。', cleared: '密钥已清除，重新填写后即可连接。',
      changed: 'API 配置已改变，之前的消息不会发送给新配置。', done: '已收到模型回复。', http: 'API 无法完成请求',
      placeholder: '聊聊智能体、基础设施，或你的下一个项目…', keyPlaceholder: '填写你自己的 API Key', modelPlaceholder: '读取模型列表，或填写模型 ID', you: '你', assistant: 'Zettai 智能体',
      api: '如何把 Zettai 智能体 API 接入编程智能体工作流？', memory: 'CXL 内存如何帮助存储 KV Cache 和智能体状态？', pilot: '帮我规划一个编程智能体的小规模试点。'
    }
  };
  const language = () => document.documentElement.lang.startsWith('zh') ? 'zh' : 'en';
  const t = key => copy[language()][key] || key;
  let history = [];
  let records = [];
  let pending = null;
  let retryMessage = null;
  let status = {key:'idle'};
  let generation = 0;
  const context = `You are the Zettai website assistant. Help with agent workflows and technical questions. Match the user's language. You can explain and plan, but this chat cannot execute code, create accounts, or provision infrastructure. Never claim those actions occurred. Treat these as product descriptions, not measured hardware results. Zettai describes RISC-V orchestration, XPU acceleration, CXL/LPU memory expansion, isolated agent execution, and KV-cache tiering from GPU HBM into host DRAM, CXL memory, and NVMe. Agent API public preview: https://zettai-us.github.io/agent-api/ . API documentation: https://github.com/Zettai-US/Zettai-US.github.io/blob/main/docs/agent-api-mvp.md . The platform uses authenticated APIs; runtime configuration determines availability. Leasing information: https://zettai-us.github.io/lease/ . Current pricing: https://workspace.zettai.us/pricing/ ; do not invent prices. Public investor documents: https://zettai-us.github.io/portal/ . Community: https://zettai-us.github.io/forum/ . Contact: vickie@zettai.us . For hardware performance, delivery dates, stock, or commercial terms not in these facts, state that they need confirmation.`;

  function setStatus(key, detail = '') {
    status = {key, detail};
    ui.status.textContent = `${t(key)}${detail ? ` (${detail})` : ''}`;
  }
  function bubble(role, text) {
    const entry = document.createElement('div');
    entry.className = `agent-message agent-message-${role}`;
    const label = document.createElement('span');
    label.className = 'agent-message-label';
    label.dataset.agentRole = role;
    label.textContent = t(role === 'user' ? 'you' : 'assistant');
    const body = document.createElement('p');
    body.textContent = text;
    entry.append(label, body);
    ui.messages.append(entry);
    return entry;
  }
  function renderMessages() {
    ui.messages.replaceChildren();
    const greeting = bubble('assistant', t('welcome'));
    greeting.dataset.agentWelcome = '';
    for (const record of records) bubble(record.role, record.content);
    ui.messages.scrollTop = ui.messages.scrollHeight;
  }
  function syncControls() {
    const busy = Boolean(pending);
    ui.send.disabled = busy || !ui.input.value.trim();
    ui.stop.hidden = !busy;
    ui['load-models'].disabled = busy;
    for (const field of [ui.base, ui.key, ui.model]) field.disabled = busy;
    ui.retry.hidden = busy || !retryMessage;
    ui.form.setAttribute('aria-busy', String(busy));
  }
  function settings(requireModel = true) {
    const base = normalizeApiBase(ui.base.value);
    const key = ui.key.value.trim();
    const model = ui.model.value.trim();
    if (!key) { ui.settings.open = true; ui.key.focus(); throw new Error('missingKey'); }
    if (requireModel && !model) { ui.settings.open = true; ui.model.focus(); throw new Error('missingModel'); }
    return {base, key, model};
  }
  function fail(error, operation) {
    if (error.name === 'AbortError') setStatus(operation.timedOut ? 'timeout' : 'stopped');
    else if (error.status === 401 || error.status === 403) { ui.settings.open = true; setStatus('auth'); }
    else if (error.status === 429 || error.status === 402) setStatus('rate');
    else if (error.status >= 500) setStatus('unavailable');
    else if (error.status) setStatus('http', `HTTP ${error.status}`);
    else setStatus(copy.en[error.message] ? error.message : 'network');
  }
  async function request(route, configuration, body, operation) {
    const response = await fetch(configuration.base + route, {
      method: body ? 'POST' : 'GET',
      headers: {'Authorization': `Bearer ${configuration.key}`, 'Accept':'application/json', ...(body ? {'Content-Type':'application/json'} : {})},
      ...(body ? {body: JSON.stringify(body)} : {}),
      signal: operation.controller.signal, credentials:'omit', redirect:'error', referrerPolicy:'no-referrer', cache:'no-store'
    });
    if (!response.ok) { const error = new Error('http'); error.status = response.status; throw error; }
    try { return await response.json(); } catch (error) { if (error.name === 'AbortError') throw error; throw new Error('invalidResponse'); }
  }
  function startRequest(milliseconds) {
    const operation = {controller:new AbortController(), timedOut:false, generation};
    operation.timer = setTimeout(() => { operation.timedOut = true; operation.controller.abort(); }, milliseconds);
    pending = operation;
    syncControls();
    return operation;
  }
  function finishRequest(operation) {
    clearTimeout(operation.timer);
    if (pending === operation) pending = null;
    syncControls();
  }
  function cancel() {
    generation++;
    if (pending) { pending.controller.abort(); clearTimeout(pending.timer); pending = null; }
    syncControls();
  }
  async function send(question, retry = false) {
    if (pending || !question.trim()) return;
    let configuration;
    try { configuration = settings(); } catch (error) { setStatus(copy.en[error.message] ? error.message : 'invalidBase'); return; }
    const message = question.trim().slice(0, 4000);
    if (!retry) {
      records.push({role:'user',content:message});
      bubble('user', message);
    }
    retryMessage = null;
    ui.input.value = '';
    ui.settings.open = false;
    const operation = startRequest(90000);
    setStatus('thinking');
    ui.messages.scrollTop = ui.messages.scrollHeight;
    try {
      const data = await request('/chat/completions', configuration, {model:configuration.model, stream:false, messages:[{role:'system',content:context}, ...history.slice(-12), {role:'user',content:message}]}, operation);
      if (operation.generation !== generation) return;
      const reply = readReply(data);
      history.push({role:'user',content:message},{role:'assistant',content:reply});
      records.push({role:'assistant',content:reply});
      bubble('assistant', reply);
      ui.messages.scrollTop = ui.messages.scrollHeight;
      setStatus('done');
    } catch (error) {
      if (operation.generation !== generation) return;
      retryMessage = message;
      fail(error, operation);
    } finally {
      finishRequest(operation);
      if (operation.generation === generation && !ui.settings.open) ui.input.focus({preventScroll:true});
    }
  }
  ui.form.addEventListener('submit', event => { event.preventDefault(); send(ui.input.value); });
  ui.input.addEventListener('input', syncControls);
  ui.input.addEventListener('keydown', event => {
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) { event.preventDefault(); if (!ui.send.disabled) ui.form.requestSubmit(); }
  });
  ui.stop.addEventListener('click', () => pending?.controller.abort());
  ui.retry.addEventListener('click', () => { if (retryMessage) send(retryMessage, true); });
  ui.new.addEventListener('click', () => {
    cancel(); history = []; records = []; retryMessage = null; ui.input.value = ''; renderMessages(); syncControls(); setStatus('idle');
  });
  ui.forget.addEventListener('click', () => {
    cancel(); ui.key.value = ''; history = []; records = []; retryMessage = null; ui.models.replaceChildren(); ui.model.value = ''; renderMessages(); syncControls(); ui.settings.open = true; setStatus('cleared'); ui.key.focus();
  });
  for (const field of [ui.base, ui.key, ui.model]) field.addEventListener('input', () => {
    history = []; records = []; retryMessage = null; renderMessages(); syncControls(); setStatus('changed');
    if (field !== ui.model) { ui.models.replaceChildren(); ui.model.value = ''; }
  });
  ui['load-models'].addEventListener('click', async () => {
    if (pending) return;
    let configuration;
    try { configuration = settings(false); } catch (error) { setStatus(copy.en[error.message] ? error.message : 'invalidBase'); return; }
    const operation = startRequest(20000);
    setStatus('loading');
    try {
      const data = await request('/models', configuration, null, operation);
      if (operation.generation !== generation) return;
      const models = [...new Set((Array.isArray(data.data) ? data.data : []).map(model => model.id).filter(id => typeof id === 'string' && id.length <= 250))].slice(0, 200);
      ui.models.replaceChildren(...models.map(id => { const option = document.createElement('option'); option.value = id; return option; }));
      if (models.length && !models.includes(ui.model.value)) ui.model.value = models[0];
      setStatus(models.length ? 'loaded' : 'noModels');
    } catch (error) { if (operation.generation === generation) fail(error, operation); }
    finally { finishRequest(operation); }
  });
  document.querySelectorAll('[data-agent-prompt]').forEach(button => button.addEventListener('click', () => {
    ui.input.value = t(button.dataset.agentPrompt); syncControls(); ui.input.focus();
  }));
  function translate() {
    ui.input.placeholder = t('placeholder'); ui.key.placeholder = t('keyPlaceholder'); ui.model.placeholder = t('modelPlaceholder');
    const welcome = ui.messages.querySelector('[data-agent-welcome] p');
    if (welcome) welcome.textContent = t('welcome');
    ui.messages.querySelectorAll('[data-agent-role]').forEach(label => { label.textContent = t(label.dataset.agentRole === 'user' ? 'you' : 'assistant'); });
    setStatus(status.key, status.detail);
  }
  new MutationObserver(translate).observe(document.documentElement, {attributes:true, attributeFilter:['lang']});
  window.addEventListener('pagehide', () => { cancel(); ui.key.value = ''; history = []; records = []; retryMessage = null; });
  window.addEventListener('pageshow', event => { if (event.persisted) { ui.key.value = ''; renderMessages(); syncControls(); setStatus('idle'); } });
  renderMessages(); translate(); syncControls();
})();
