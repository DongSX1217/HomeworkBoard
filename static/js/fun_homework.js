/* 题目解析助手 —— 前端逻辑
 * 1. 图片：点击 / 拖拽 / 粘贴上传，前端压缩后以 multipart 提交
 * 2. 提交到 solve.api（/902504/api/solve），带 CSRF 头
 * 3. 读取后端 SSE 流，实时更新加载遮罩中的步骤状态与 OCR 文本
 * 4. 结束后渲染结果 / OCR，并支持复制；所有请求失败都会关闭遮罩并恢复页面滚动
 */
(function () {
  'use strict';

  /* ---------- DOM ---------- */
  var form = document.getElementById('form');
  if (!form) return;

  var userText = document.getElementById('userText');
  var drop = document.getElementById('drop');
  var imageInput = document.getElementById('imageInput');
  var dropHint = document.getElementById('dropHint');
  var preview = document.getElementById('preview');
  var clearBtn = document.getElementById('clearBtn');
  var submitBtn = document.getElementById('submitBtn');
  var btnText = submitBtn ? submitBtn.querySelector('.btn-text') : null;
  var formError = document.getElementById('formError');
  var overlay = document.getElementById('overlay');
  var stepText = document.getElementById('stepText');
  var step1El = document.getElementById('step1');
  var step2El = document.getElementById('step2');
  var resultCard = document.getElementById('result');
  var resultText = document.getElementById('resultText');
  var ocrBox = document.getElementById('ocrBox');
  var ocrText = document.getElementById('ocrText');
  var copyBtn = document.getElementById('copyBtn');

  /* ---------- 配置 ---------- */
  var apiUrl = form.getAttribute('data-api-url') || '/902504/api/solve';
  var loginUrl = form.getAttribute('data-login-url') || '';

  /* ---------- 状态 ---------- */
  var imageBlob = null;          // 压缩后的图片 Blob
  var imageName = 'image.jpg';
  var objectUrl = null;          // 预览用的临时 URL
  var running = false;           // 防止重复提交
  var previousBodyOverflow = null;
  var toastEl = null;
  var toastTimer = 0;
  var copyTimer = 0;

  var STEP_LABEL = {
    1: '正在识别图片中的题目…',
    2: '正在思考并生成答案与易错答案…'
  };

  /* =========================================================
   *  通用工具
   * ======================================================= */

  function csrfHeaders(extra) {
    if (window.HB && typeof window.HB.csrfHeaders === 'function') {
      return window.HB.csrfHeaders(extra || {});
    }
    var meta = document.querySelector('meta[name="csrf-token"]');
    var token = meta ? meta.content : '';
    var headers = { 'X-CSRF-Token': token };
    if (extra) {
      Object.keys(extra).forEach(function (key) { headers[key] = extra[key]; });
    }
    return headers;
  }

  function clearElement(el) {
    while (el.firstChild) el.removeChild(el.firstChild);
  }

  function toast(message) {
    if (!toastEl) {
      toastEl = document.createElement('div');
      toastEl.className = 'solver-toast';
      toastEl.setAttribute('role', 'status');
      toastEl.setAttribute('aria-live', 'polite');
      document.body.appendChild(toastEl);
    }
    toastEl.textContent = String(message == null ? '' : message);
    toastEl.classList.add('show');
    if (toastTimer) window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(function () {
      if (toastEl) toastEl.classList.remove('show');
      toastTimer = 0;
    }, 4200);
  }

  function showFormError(message, options) {
    if (!formError) return;
    options = options || {};
    clearElement(formError);
    formError.appendChild(document.createTextNode(String(message || '请求失败，请稍后重试。')));
    if (options.loginRequired && loginUrl) {
      formError.appendChild(document.createTextNode(' '));
      var link = document.createElement('a');
      link.href = loginUrl;
      link.textContent = '重新登录';
      formError.appendChild(link);
    }
    formError.hidden = false;
  }

  function hideFormError() {
    if (!formError) return;
    formError.hidden = true;
    clearElement(formError);
  }

  function makeError(message, loginRequired) {
    var err = new Error(message || '请求失败，请稍后重试。');
    if (loginRequired) err.loginRequired = true;
    return err;
  }

  function httpError(status, serverText) {
    var text = String(serverText || '').trim();
    if (status === 401) {
      return makeError(text || '登录状态已失效，请重新登录后再试。', true);
    }
    if (status === 400) {
      return makeError(text || '请求无效或校验失败，请刷新页面后重试。');
    }
    if (status === 403) {
      return makeError(text || '请求校验失败，请刷新页面后重试。');
    }
    if (status === 413) {
      return makeError(text || '上传内容过大，请压缩或更换图片后重试。');
    }
    if (status === 429) {
      return makeError(text || '请求过于频繁，请稍后再试。');
    }
    return makeError(text || ('请求失败（HTTP ' + status + '），请稍后重试。'));
  }

  async function safeJson(response) {
    try {
      return await response.json();
    } catch (e) {
      return null;
    }
  }

  /* 读取非 2xx 响应中的错误文案；不会把原始 HTML 展示给用户 */
  async function readServerError(response) {
    try {
      var contentType = (response.headers.get('content-type') || '').toLowerCase();
      if (contentType.indexOf('application/json') !== -1) {
        var data = await response.json();
        if (data && typeof data === 'object') {
          var message = data.error || data.message || '';
          return String(message).trim().slice(0, 500);
        }
        return '';
      }
      var text = String(await response.text()).trim();
      if (!text || /<[a-z][\s\S]*>/i.test(text)) return '';
      return text.slice(0, 300);
    } catch (e) {
      return '';
    }
  }

  /* =========================================================
   *  图片处理
   * ======================================================= */

  function loadImage(file) {
    return new Promise(function (resolve, reject) {
      var url = URL.createObjectURL(file);
      var img = new Image();
      img.onload = function () {
        URL.revokeObjectURL(url);
        resolve(img);
      };
      img.onerror = function () {
        URL.revokeObjectURL(url);
        reject(new Error('图片读取失败'));
      };
      img.src = url;
    });
  }

  /** 压缩图片，避免请求体过大（长边 <= maxSide） */
  async function compressImage(file, maxSide, quality) {
    maxSide = maxSide || 1600;
    quality = quality || 0.85;
    var img = await loadImage(file);
    var w = img.naturalWidth || img.width;
    var h = img.naturalHeight || img.height;
    var scale = Math.min(1, maxSide / Math.max(w, h));
    w = Math.max(1, Math.round(w * scale));
    h = Math.max(1, Math.round(h * scale));

    var canvas = document.createElement('canvas');
    canvas.width = w;
    canvas.height = h;
    var ctx = canvas.getContext('2d');
    if (!ctx) throw new Error('当前浏览器不支持图片压缩');
    ctx.fillStyle = '#ffffff';           // 透明 PNG 转 JPEG 时铺白底
    ctx.fillRect(0, 0, w, h);
    ctx.drawImage(img, 0, 0, w, h);

    return new Promise(function (resolve) {
      canvas.toBlob(function (blob) {
        resolve(blob || file);
      }, 'image/jpeg', quality);
    });
  }

  async function setImage(file) {
    if (running) {
      toast('正在生成中，请等待本次解析完成');
      return;
    }
    if (!file || !file.type || file.type.indexOf('image/') !== 0) {
      toast('请上传图片文件');
      return;
    }
    try {
      var blob = await compressImage(file);
      imageBlob = blob;
      imageName = ((file.name || 'image').replace(/\.[^.]+$/, '') || 'image') + '.jpg';

      if (objectUrl) URL.revokeObjectURL(objectUrl);
      objectUrl = URL.createObjectURL(blob);
      preview.src = objectUrl;
      preview.hidden = false;
      drop.classList.add('has-image');
      dropHint.textContent = '已选择图片，点击可更换（或直接粘贴新图）';
    } catch (err) {
      toast('图片处理失败：' + (err && err.message ? err.message : err));
    }
  }

  function clearImage() {
    imageBlob = null;
    imageInput.value = '';
    if (objectUrl) {
      URL.revokeObjectURL(objectUrl);
      objectUrl = null;
    }
    preview.removeAttribute('src');
    preview.hidden = true;
    drop.classList.remove('has-image');
    dropHint.textContent = '点击、拖拽或粘贴图片到此处上传';
  }

  /* 点击 / 键盘 */
  drop.addEventListener('click', function () { imageInput.click(); });
  drop.addEventListener('keydown', function (e) {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      imageInput.click();
    }
  });
  imageInput.addEventListener('change', function () {
    if (imageInput.files && imageInput.files[0]) setImage(imageInput.files[0]);
    imageInput.value = '';   // 允许再次选择同一文件
  });
  /* 程序触发的 click 会冒泡回 drop，阻止后再由 drop 统一处理 */
  imageInput.addEventListener('click', function (e) { e.stopPropagation(); });

  /* 拖拽 */
  ['dragenter', 'dragover'].forEach(function (ev) {
    drop.addEventListener(ev, function (e) {
      e.preventDefault();
      e.stopPropagation();
      drop.classList.add('dragover');
    });
  });
  drop.addEventListener('dragleave', function (e) {
    e.preventDefault();
    e.stopPropagation();
    drop.classList.remove('dragover');
  });
  drop.addEventListener('drop', function (e) {
    e.preventDefault();
    e.stopPropagation();
    drop.classList.remove('dragover');
    var dt = e.dataTransfer;
    if (dt && dt.files && dt.files[0]) setImage(dt.files[0]);
  });

  function dragHasFiles(e) {
    var dt = e.dataTransfer;
    if (!dt) return false;
    if (dt.files && dt.files.length) return true;
    if (!dt.types) return false;
    return Array.prototype.indexOf.call(dt.types, 'Files') !== -1;
  }

  /* 仅当拖入的是文件时阻止浏览器打开图片，避免影响文本拖拽 */
  ['dragover', 'drop'].forEach(function (ev) {
    window.addEventListener(ev, function (e) {
      if (dragHasFiles(e)) e.preventDefault();
    });
  });

  /* 粘贴 */
  document.addEventListener('paste', function (e) {
    if (running) return;
    var items = e.clipboardData && e.clipboardData.items;
    if (!items) return;
    for (var i = 0; i < items.length; i++) {
      if (items[i].type && items[i].type.indexOf('image/') === 0) {
        var f = items[i].getAsFile();
        if (f) {
          e.preventDefault();
          setImage(f);
          break;
        }
      }
    }
  });

  /* 清空 */
  clearBtn.addEventListener('click', function () {
    if (running) return;
    userText.value = '';
    clearImage();
    resultCard.hidden = true;
    ocrBox.hidden = true;
    ocrText.textContent = '';
    resultText.textContent = '';
    hideFormError();
    userText.focus();
  });

  /* =========================================================
   *  加载遮罩 / 步骤状态 / 页面滚动
   * ======================================================= */

  function lockBodyScroll() {
    if (previousBodyOverflow !== null) return;
    previousBodyOverflow = document.body.style.overflow || '';
    document.body.style.overflow = 'hidden';
  }

  function unlockBodyScroll() {
    if (previousBodyOverflow === null) return;
    document.body.style.overflow = previousBodyOverflow;
    previousBodyOverflow = null;
  }

  /* 页面被隐藏 / 卸载或被浏览器前进后退缓存恢复时兜底复位，避免遮罩卡住 */
  window.addEventListener('pagehide', function () {
    if (running) finishLoading();
    else unlockBodyScroll();
  });
  window.addEventListener('pageshow', function (event) {
    if (event.persisted && running) finishLoading();
  });

  function setStepState(step, state) {
    var el = step === 1 ? step1El : step2El;
    if (el) el.className = state;
  }

  function startLoading(hasImage) {
    running = true;
    submitBtn.disabled = true;
    submitBtn.classList.add('is-loading');
    if (btnText) btnText.textContent = '正在生成…';

    setStepState(1, hasImage ? 'pending' : 'skipped');
    setStepState(2, 'pending');
    if (stepText) stepText.textContent = hasImage ? '正在准备识别图片…' : '正在准备生成答案…';

    hiddenOcrAndResult();
    hideFormError();
    if (overlay) overlay.hidden = false;
    lockBodyScroll();
  }

  function hiddenOcrAndResult() {
    ocrBox.hidden = true;
    ocrText.textContent = '';
    resultCard.hidden = true;
  }

  function finishLoading() {
    running = false;
    submitBtn.disabled = false;
    submitBtn.classList.remove('is-loading');
    if (btnText) btnText.textContent = '开始生成';
    if (overlay) overlay.hidden = true;
    unlockBodyScroll();
  }

  /* =========================================================
   *  SSE 解析（按空行切分事件，跨 chunk 缓冲）
   * ======================================================= */

  function dispatchSSE(raw, onEvent) {
    var eventName = 'message';
    var dataLines = [];
    raw.split(/\r?\n/).forEach(function (line) {
      if (!line || line.charAt(0) === ':') return;
      if (line.indexOf('event:') === 0) {
        eventName = line.slice(6).trim();
      } else if (line.indexOf('data:') === 0) {
        dataLines.push(line.slice(5).replace(/^ /, ''));
      }
    });
    if (!dataLines.length) return;
    var data = dataLines.join('\n');
    if (data.trim() === '[DONE]') {
      onEvent('done-marker', null);
      return;
    }
    var payload;
    try {
      payload = JSON.parse(data);
    } catch (e) {
      return;
    }
    onEvent(eventName, payload);
  }

  function drainSSE(buffer, onEvent, flush) {
    var separator = /\r?\n\r?\n/;
    var match;
    while ((match = separator.exec(buffer)) !== null) {
      var raw = buffer.slice(0, match.index);
      buffer = buffer.slice(match.index + match[0].length);
      dispatchSSE(raw, onEvent);
    }
    if (flush && buffer.trim()) {
      dispatchSSE(buffer, onEvent);
      buffer = '';
    }
    return buffer;
  }

  async function streamSSE(response, onEvent) {
    if (!response.body || typeof response.body.getReader !== 'function' || typeof TextDecoder !== 'function') {
      var all = await response.text();
      if (all) drainSSE(all + '\n\n', onEvent, true);
      return;
    }
    var reader = response.body.getReader();
    var decoder = new TextDecoder('utf-8');
    var buffer = '';
    try {
      while (true) {
        var result = await reader.read();
        if (result.done) break;
        buffer += decoder.decode(result.value, { stream: true });
        buffer = drainSSE(buffer, onEvent, false);
      }
      buffer += decoder.decode();
      drainSSE(buffer, onEvent, true);
    } finally {
      try { reader.releaseLock(); } catch (e) { /* 忽略 */ }
    }
  }

  /* =========================================================
   *  提交
   * ======================================================= */

  form.addEventListener('submit', async function (e) {
    e.preventDefault();
    if (running) return;

    var text = userText.value.trim();
    if (!text && !imageBlob) {
      toast('请输入文字或上传图片');
      return;
    }

    var hasImage = !!imageBlob;
    startLoading(hasImage);

    var requestError = null;
    var streamError = '';
    var doneData = null;
    var finished = false;

    try {
      var fd = new FormData();
      fd.append('text', text);
      if (imageBlob) fd.append('image', imageBlob, imageName);

      var response = await fetch(apiUrl, {
        method: 'POST',
        credentials: 'same-origin',
        headers: csrfHeaders({
          'X-Requested-With': 'XMLHttpRequest',
          'Accept': 'text/event-stream, application/json'
        }),
        body: fd
      });

      if (!response.ok) {
        var serverText = await readServerError(response);
        throw httpError(response.status, serverText);
      }

      var contentType = (response.headers.get('content-type') || '').toLowerCase();

      if (contentType.indexOf('application/json') !== -1) {
        /* 正常情况下题目解析返回 SSE；若返回 JSON，则只可能是错误或提示 */
        var data = await safeJson(response);
        if (data && typeof data === 'object') {
          if (data.error || (data.ok === false && data.message)) {
            throw makeError(String(data.error || data.message));
          }
          if (data.ok === true && typeof data.result === 'string') {
            doneData = { result: data.result, ocr: data.ocr || '' };
            finished = true;
          }
        }
        if (!finished) throw makeError('服务器响应格式异常，请稍后重试。');
      } else if (contentType.indexOf('text/event-stream') !== -1 || contentType.indexOf('text/plain') !== -1) {
        await streamSSE(response, function (eventName, payload) {
          if (!payload || typeof payload !== 'object') return;

          if (eventName === 'step') {
            var step = parseInt(payload.step, 10);
            var status = payload.status;
            if (step === 1 || step === 2) {
              setStepState(step, status || 'pending');
              if (status === 'running' && stepText) {
                stepText.textContent = STEP_LABEL[step] || '处理中…';
              }
            }
          } else if (eventName === 'ocr') {
            ocrText.textContent = payload.text || '';
            ocrBox.hidden = !payload.text;
          } else if (eventName === 'done') {
            finished = true;
            doneData = payload;
            setStepState(1, hasImage ? 'done' : 'skipped');
            setStepState(2, 'done');
            if (stepText) stepText.textContent = '已完成';
          } else if (eventName === 'error') {
            finished = true;
            streamError = String(payload.message || payload.error || '未知错误');
            setStepState(2, 'error');
            if (stepText) stepText.textContent = '生成失败';
          }
        });
      } else if (response.redirected) {
        throw makeError('登录状态可能已失效，请重新登录后再试。', true);
      } else {
        throw makeError('服务器响应格式异常，请刷新页面后重试。');
      }
    } catch (err) {
      requestError = err || new Error('请求失败，请稍后重试。');
      if (requestError && requestError.name === 'TypeError') {
        requestError = makeError('网络异常，无法连接服务器，请检查网络后重试。');
      }
    } finally {
      finishLoading();
    }

    if (requestError) {
      var errMessage = requestError && requestError.message ? requestError.message : '请求失败，请稍后重试。';
      showFormError(errMessage, { loginRequired: !!(requestError && requestError.loginRequired) });
      toast(errMessage);
      return;
    }

    if (streamError) {
      var failMessage = streamError.indexOf('生成失败') === 0 ? streamError : ('生成失败：' + streamError);
      showFormError(failMessage);
      toast(failMessage);
      return;
    }

    if (!finished || !doneData) {
      var endMessage = '连接意外结束，请重试。';
      showFormError(endMessage);
      toast(endMessage);
      return;
    }

    renderResult(doneData.result, doneData.ocr);
  });

  /* =========================================================
   *  结果渲染
   * ======================================================= */

  function renderResult(result, ocr) {
    resultText.textContent = result || '（后端未返回内容）';

    /* done 事件若未携带 ocr，则沿用本次 ocr 事件已显示的文字 */
    var ocrValue = ocr || ocrText.textContent || '';
    if (ocrValue) {
      ocrText.textContent = ocrValue;
      ocrBox.hidden = false;
    } else {
      ocrBox.hidden = true;
      ocrText.textContent = '';
    }

    resultCard.hidden = false;

    var reduceMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    try {
      resultCard.scrollIntoView({ behavior: reduceMotion ? 'auto' : 'smooth', block: 'start' });
    } catch (e) {
      try { resultCard.scrollIntoView(); } catch (e2) { /* 忽略 */ }
    }

    if (copyBtn) copyBtn.textContent = '复制';
  }

  copyBtn.addEventListener('click', async function () {
    var txt = resultText.textContent || '';
    if (!txt) return;
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(txt);
      } else {
        var ta = document.createElement('textarea');
        ta.value = txt;
        ta.setAttribute('readonly', 'readonly');
        ta.style.position = 'fixed';
        ta.style.top = '-1000px';
        ta.style.opacity = '0';
        document.body.appendChild(ta);
        ta.select();
        var ok = document.execCommand('copy');
        ta.remove();
        if (!ok) throw new Error('浏览器不支持自动复制');
      }
      copyBtn.textContent = '已复制 ✓';
      if (copyTimer) window.clearTimeout(copyTimer);
      copyTimer = window.setTimeout(function () {
        copyBtn.textContent = '复制';
        copyTimer = 0;
      }, 1800);
    } catch (e) {
      toast('复制失败，请手动选择文本');
    }
  });

  /* 暴露给调试（可选） */
  window.__solver = { toast: toast };
})();
