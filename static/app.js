/* ReadWise 前端逻辑：阅读 / 划词 / 记录 / 收藏 / 出题 */
(() => {
  'use strict';

  /* ------------------------------------------------------------ 工具 */
  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  function el(tag, attrs, ...children) {
    const node = document.createElement(tag);
    Object.entries(attrs || {}).forEach(([k, v]) => {
      if (v === null || v === undefined || v === false) return;
      if (k === 'class') node.className = v;
      else if (k === 'text') node.textContent = v;
      else if (k === 'html') node.innerHTML = v;
      else if (k.startsWith('on')) node.addEventListener(k.slice(2), v);
      else if (k === 'dataset') Object.assign(node.dataset, v);
      else node.setAttribute(k, v);
    });
    children.flat().forEach((c) => {
      if (c === null || c === undefined || c === false) return;
      node.appendChild(typeof c === 'string' ? document.createTextNode(c) : c);
    });
    return node;
  }

  let toastTimer = null;
  function toast(msg, ms = 2000) {
    const box = $('#toast');
    box.textContent = msg;
    box.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { box.hidden = true; }, ms);
  }

  async function apiGet(path) {
    const res = await fetch(path, { headers: { Accept: 'application/json' } });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || ('请求失败 ' + res.status));
    return data;
  }
  async function apiPost(path, body) {
    const res = await fetch(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {}),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || ('请求失败 ' + res.status));
    return data;
  }
  async function apiDelete(path) {
    const res = await fetch(path, { method: 'DELETE' });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || ('删除失败 ' + res.status));
    return data;
  }

  const state = {
    view: 'read',
    articles: [],
    article: null,
    favorites: new Set(),
    stats: {},
    dict: {},
    quiz: null,
    favSelection: new Set(),
  };

  /* ------------------------------------------------------------ 视图切换 */
  function setView(name) {
    if (name === state.view) return;
    state.view = name;
    $$('.view').forEach((v) => v.classList.remove('active'));
    const target = $('#view-' + name);
    if (target) target.classList.add('active');
    $$('.tab').forEach((t) => t.classList.toggle('active', t.dataset.view === name));
    if (name === 'records') loadRecords();
    if (name === 'favorites') loadFavorites();
    if (name === 'quiz') prepareQuizView();
    if (name === 'settings') loadSettings();
  }

  /* ------------------------------------------------------------ 顶栏状态 */
  async function loadHealth() {
    try {
      const h = await apiGet('/api/health');
      state.dict = h;
      $('#statusText').textContent = '词库 ' + h.words + ' 词' + (h.spacy ? ' · spaCy' : ' · 规则引擎');
      $('#statusBox').title = '词库来源：' + h.source + '\n前缀 ' + h.prefixes + ' 个，后缀 ' + h.suffixes + ' 个';
    } catch (e) {
      $('#statusText').textContent = '服务未连接';
      $('#statusBox').querySelector('.dot').classList.add('off');
    }
  }

  async function refreshStats() {
    try {
      const s = await apiGet('/api/stats');
      state.stats = s;
      $('#tabRecordsBadge').textContent = s.records ? String(s.records) : '';
      $('#tabFavBadge').textContent = s.favorites ? String(s.favorites) : '';
    } catch (e) { /* ignore */ }
  }

  /* ------------------------------------------------------------ 文章列表 */
  async function loadArticles() {
    const data = await apiGet('/api/articles');
    state.articles = data.articles || [];
    renderArticles();
    const sel = $('#recordArticle');
    const keep = sel.value;
    sel.innerHTML = '<option value="">全部文章</option>';
    state.articles.forEach((a) => sel.appendChild(el('option', { value: String(a.id) }, a.title)));
    sel.value = keep;
  }

  function renderArticles() {
    const list = $('#articleList');
    list.innerHTML = '';
    if (!state.articles.length) {
      list.appendChild(el('li', { class: 'tiny muted', style: 'padding:10px' }, '还没有文章'));
      return;
    }
    state.articles.forEach((a) => {
      const active = state.article && state.article.id === a.id;
      const item = el('li', {
        class: 'article-item' + (active ? ' active' : ''),
        onclick: (ev) => {
          if (ev.target.classList.contains('del')) return;
          openArticle(a.id);
        },
      },
        el('button', {
          class: 'del', title: '删除文章',
          onclick: async (ev) => {
            ev.stopPropagation();
            if (!confirm('删除《' + a.title + '》及其查询记录？')) return;
            await apiDelete('/api/articles/' + a.id);
            if (state.article && state.article.id === a.id) {
              state.article = null;
              $('#articleBody').innerHTML = '';
              $('#articleTitle').textContent = '还没有打开文章';
              $('#articleMeta').textContent = '';
              $('#emptyHint').hidden = false;
            }
            await loadArticles();
            await refreshStats();
            loadRecords();
          },
        }, '✕'),
        el('div', { class: 't' }, a.title),
        el('div', { class: 'm' },
          el('span', {}, a.word_count + ' 词'),
          el('span', {}, a.record_count + ' 次查询')),
      );
      list.appendChild(item);
    });
  }

  /* ------------------------------------------------------------ 打开文章 */
  async function openArticle(id) {
    const art = await apiGet('/api/articles/' + id);
    state.article = art;
    $('#articleTitle').textContent = art.title;
    const d = new Date(art.created_at);
    $('#articleMeta').textContent = '';
    $('#articleMeta').append(
      el('span', {}, art.word_count + ' 词'),
      el('span', {}, art.sentence_count + ' 句'),
      el('span', {}, d.toLocaleDateString('zh-CN')),
    );
    const body = $('#articleBody');
    body.innerHTML = '';
    (art.segments || []).forEach((para) => {
      const p = el('p');
      (para.sentences || []).forEach((s) => {
        const span = el('span', { class: 'sent', dataset: { sid: s.id, wordcount: s.words } });
        span.textContent = s.text + ' ';
        p.appendChild(span);
      });
      body.appendChild(p);
    });
    $('#emptyHint').hidden = true;
    renderArticles();
    resetSide();
    document.querySelector('.reader').scrollTop = 0;
    setView('read');
  }

  function resetSide() {
    $('#sideBody').innerHTML = '';
    const empty = el('div', { class: 'side-empty', id: 'sideEmpty' },
      el('div', { class: 'hint-ring' }, 'Aa'),
      el('p', {}, '在正文里选中', el('strong', {}, '单词'), '或', el('strong', {}, '句子')),
      el('p', { class: 'muted tiny' }, '单词给出词性、中文释义与词缀拆解；句子只给整句译文。'));
    $('#sideBody').appendChild(empty);
    $('#sideFoot').hidden = true;
  }

  /* ------------------------------------------------------------ 划词 */
  function clearHighlights() {
    $$('#articleBody mark.q').forEach((m) => {
      const parent = m.parentNode;
      while (m.firstChild) parent.insertBefore(m.firstChild, m);
      parent.removeChild(m);
      parent.normalize();
    });
  }

  function highlight(range, isFav) {
    try {
      if (!range || range.startContainer.nodeType !== Node.TEXT_NODE) return null;
      if (range.startContainer !== range.endContainer) return null;
      const text = range.toString();
      if (!text.trim()) return null;
      const mark = el('mark', { class: 'q' + (isFav ? ' fav' : '') });
      const frag = range.extractContents();
      mark.appendChild(frag);
      range.insertNode(mark);
      return mark;
    } catch (e) {
      return null;
    }
  }

  const isSingleWord = (text) => {
    const t = text.trim();
    if (!/^[A-Za-z][A-Za-z'\u2019-]*$/.test(t)) return false;
    // 单字母只处理 a / i（正文里 (a)(b) 这类编号不是词）
    if (t.length === 1) return t.toLowerCase() === 'a' || t.toLowerCase() === 'i';
    return true;
  };

  const WORD_CHAR = /[A-Za-z'\u2019-]/;

  /* 选区落在单词中间（漏选一截、或多带了个标点）时，向两侧补全成完整单词 */
  function expandWordBounds(text, start, end) {
    let s = start;
    let e = end;
    while (s > 0 && WORD_CHAR.test(text[s - 1])) s -= 1;
    while (e < text.length && WORD_CHAR.test(text[e])) e += 1;
    return [s, e];
  }

  function snapRangeToWord(range) {
    try {
      if (!range || range.startContainer !== range.endContainer) return range;
      const node = range.startContainer;
      if (!node || node.nodeType !== Node.TEXT_NODE) return range;
      const text = node.textContent || '';
      const [s, e] = expandWordBounds(text, range.startOffset, range.endOffset);
      if (s === range.startOffset && e === range.endOffset) return range;
      const r = document.createRange();
      r.setStart(node, s);
      r.setEnd(node, e);
      return r;
    } catch (err) {
      return range;
    }
  }

  async function onSelect() {
    const sel = window.getSelection();
    if (!sel || sel.isCollapsed) return;

    // 先把选区补全到完整单词，避免 "moderatel" 这种半截词查不到卡住。
    // 选区里已经含空格时不补全——那是真的要查短语/整句。
    const raw = sel.getRangeAt(0);
    const rawText = raw.toString();
    const range = rawText && !/\s/.test(rawText) ? snapRangeToWord(raw) : raw;
    if (range !== raw) {
      try { sel.removeAllRanges(); sel.addRange(range); } catch (e) { /* ignore */ }
    }
    const text = range.toString().trim();
    if (!text || text.length > 400) return;

    let node = range.startContainer;
    if (node.nodeType === Node.TEXT_NODE) node = node.parentElement;
    const sentEl = node && node.closest ? node.closest('.sent') : null;
    const sentence = sentEl ? sentEl.textContent.trim() : text;
    const articleId = state.article ? state.article.id : null;

    if (isSingleWord(text)) {
      if (text.length > 30) return;
      await showWord(text, sentence, articleId, range);
      return;
    }
    const words = text.split(/\s+/).filter(Boolean);
    const kind = words.length <= 5 && !/[.!?]$/.test(text) ? 'phrase' : 'sentence';
    await showTranslation(text, sentence, kind);
  }

  async function showWord(word, sentence, articleId, range) {
    const card = el('div', { class: 'side-empty' },
      el('div', { class: 'hint-ring' }, '…'),
      el('p', {}, '查询中…'));
    $('#sideBody').innerHTML = '';
    $('#sideBody').appendChild(card);
    try {
      const data = await apiPost('/api/lookup', { word, sentence, article_id: articleId });
      const isFav = state.favorites.has(data.word.toLowerCase());
      const mark = range ? highlight(range, isFav) : null;
      renderWordCard(data, isFav, mark);
      refreshStats();
    } catch (e) {
      $('#sideBody').innerHTML = '';
      $('#sideBody').appendChild(el('div', { class: 'side-empty' },
        el('p', { class: 'muted' }, e.message)));
    }
  }

  function affixFlow(affix) {
    const parts = (affix && affix.parts) || [];
    if (!parts.length) return null;
    const flow = el('div', { class: 'affix-flow' });
    parts.forEach((p, i) => {
      // “+”与后面的词缀绑在一个 flex 项里，换行时不会把加号留在行尾
      flow.appendChild(el('span', { class: 'affix-item' },
        i > 0 ? el('span', { class: 'plus' }, '+') : null,
        el('div', {
          class: 'affix-part ' + p.kind,
          title: [p.form, p.text, p.note].filter(Boolean).join(' · '),
        },
          el('div', { class: 'f' }, p.form),
          p.text ? el('div', { class: 'm' }, p.text) : null,
        )));
    });
    return flow;
  }

  function renderWordCard(data, isFav, mark) {
    const body = $('#sideBody');
    body.innerHTML = '';

    const head = el('div', { class: 'wc-head' },
      el('div', { class: 'wc-word' }, data.word),
      data.phonetic ? el('div', { class: 'wc-phon' }, '/' + data.phonetic + '/') : null,
    );

    const tags = el('div', { class: 'wc-tags' },
      el('span', { class: 'pill pos' }, data.pos),
      el('span', { class: 'pill' }, data.pos_cn),
      data.form_note ? el('span', { class: 'pill form' }, data.form_note) : null,
      data.ai_generated ? el('span', { class: 'pill form' }, 'AI 补全') : null,
      (!data.in_dict && !data.ai_generated) ? el('span', { class: 'pill' }, '词库未收录') : null,
    );

    const hasCands = (data.candidates || []).length > 0;
    const cn = el('div', { class: 'wc-cn' }, data.cn
      || (hasCands ? '（可能是拼写不完整，见下方候选词）' : '（词库未收录，见下方词缀推测）'));

    const lemmaLine = data.lemma
      ? el('div', { class: 'wc-lemma' }, '原形 ', el('b', {}, data.lemma),
        data.lemma_note ? ' · ' + data.lemma_note : '')
      : (data.pos_source && data.pos_source !== '词库'
        ? el('div', { class: 'wc-lemma tiny' }, '词性来源：' + data.pos_source) : null);

    body.append(head, tags, cn);
    if (lemmaLine) body.appendChild(lemmaLine);
    if (data.example && data.example.en) {
      body.appendChild(el('div', { class: 'block' },
        el('div', { class: 'block-title' }, '例句（AI 生成）'),
        el('div', { class: 'ai-ex' },
          el('div', { class: 'en' }, data.example.en),
          data.example.cn ? el('div', { class: 'tiny muted' }, data.example.cn) : null)));
    }

    const flow = affixFlow(data.affix);
    if (flow) {
      const block = el('div', { class: 'block' },
        el('div', { class: 'block-title' }, '词缀拆解'), flow);
      if (data.affix && data.affix.note) block.appendChild(el('div', { class: 'affix-note' }, data.affix.note));
      body.appendChild(block);
    }

    if (data.candidates && data.candidates.length) {
      const cands = el('div', { class: 'block' },
        el('div', { class: 'block-title' }, '是不是想查'),
        el('div', { class: 'affix-flow' },
          data.candidates.map((c) => el('button', {
            class: 'pill', style: 'cursor:pointer',
            onclick: () => showWord(c, data.sentence, state.article ? state.article.id : null, null),
          }, c))));
      body.appendChild(cands);
    }

    if (data.sentence) {
      body.appendChild(el('div', { class: 'block' },
        el('div', { class: 'block-title' }, '原句语境'),
        el('div', { class: 'sent-box' }, data.sentence)));
    }

    const favBtn = el('button', { class: 'btn' + (isFav ? ' fav-on' : '') },
      isFav ? '★ 已在生词本' : '☆ 加入生词本');
    favBtn.addEventListener('click', async () => {
      if (state.favorites.has(data.word.toLowerCase())) {
        await apiDelete('/api/favorites/' + encodeURIComponent(data.word));
        state.favorites.delete(data.word.toLowerCase());
        favBtn.textContent = '☆ 加入生词本';
        favBtn.classList.remove('fav-on');
        if (mark) mark.classList.remove('fav');
        toast('已从生词本移除');
      } else {
        await apiPost('/api/favorites', {
          word: data.word, pos: data.pos, cn: data.cn, phonetic: data.phonetic,
          affix: data.affix, sentence: data.sentence, article_id: state.article ? state.article.id : null,
        });
        state.favorites.add(data.word.toLowerCase());
        favBtn.textContent = '★ 已在生词本';
        favBtn.classList.add('fav-on');
        if (mark) mark.classList.add('fav');
        toast('已加入生词本');
      }
      refreshStats();
    });

    const copyBtn = el('button', { class: 'btn btn-ghost' }, '复制');
    copyBtn.addEventListener('click', () => {
      navigator.clipboard.writeText(data.word + ' ' + data.pos + ' ' + data.cn)
        .then(() => toast('已复制')).catch(() => toast('复制失败'));
    });

    const aiBlock = el('div', { class: 'block', hidden: true });
    const aiBtn = el('button', { class: 'btn btn-ghost', title: '调用大模型，结合原句给出这句里的意思' },
      '✨ AI 语境释义');
    aiBtn.addEventListener('click', async () => {
      aiBtn.disabled = true;
      aiBtn.textContent = 'AI 分析中…';
      try {
        const res = await apiPost('/api/explain', { word: data.word, sentence: data.sentence });
        if (!res.ok) {
          toast(res.reason || 'AI 暂不可用', 2800);
          aiBtn.disabled = false;
          aiBtn.textContent = '✨ AI 语境释义';
          return;
        }
        aiBlock.hidden = false;
        aiBlock.innerHTML = '';
        aiBlock.append(
          el('div', { class: 'block-title' }, 'AI 语境释义'),
          el('div', { class: 'ai-cn' }, res.cn),
          res.why ? el('div', { class: 'ai-why' }, res.why) : null,
          res.example_en ? el('div', { class: 'ai-ex' },
            el('div', { class: 'en' }, res.example_en),
            el('div', { class: 'tiny muted' }, res.example_cn)) : null,
          el('div', { class: 'tiny muted', style: 'margin-top:8px' },
            '由 ' + (res.model || '大模型') + ' 生成' + (res.cached ? ' · 命中缓存' : '')),
        );
        aiBtn.remove();
      } catch (e) {
        toast(e.message, 2600);
        aiBtn.disabled = false;
        aiBtn.textContent = '✨ AI 语境释义';
      }
    });

    body.appendChild(el('div', { class: 'actions' }, favBtn, copyBtn, aiBtn));
    body.appendChild(aiBlock);
    state.lastAiBtn = aiBtn;
    $('#sideFoot').hidden = false;
    $('#sideSource').textContent = data.source || '';
  }

  async function showTranslation(text, sentence, kind) {
    const body = $('#sideBody');
    body.innerHTML = '';
    body.appendChild(el('div', { class: 'side-empty' },
      el('div', { class: 'hint-ring' }, '译'),
      el('p', {}, '翻译中…')));
    try {
      const res = await apiPost('/api/translate', { sentence: sentence || text });
      body.innerHTML = '';
      body.appendChild(el('div', { class: 'wc-tags' },
        el('span', { class: 'pill pos' }, kind === 'phrase' ? '短语' : '整句'),
        el('span', { class: 'pill' }, (text.split(/\s+/).filter(Boolean).length) + ' 个词')));
      body.appendChild(el('div', { class: 'block', style: 'margin-top:14px' },
        el('div', { class: 'tr-text' }, res.text)));
      if (res.provider !== 'llm') {
        body.appendChild(el('div', { class: 'tr-note' },
          el('span', { class: 'tag' }, '离线直译'), res.note || '未配置大模型'));
      }
      body.appendChild(el('details', { class: 'original' },
        el('summary', {}, '查看英文原文'),
        el('p', {}, sentence || text)));
      $('#sideFoot').hidden = false;
      $('#sideSource').textContent = res.provider === 'llm' ? '由大模型翻译' : '离线模式：未配置大模型';
    } catch (e) {
      body.innerHTML = '';
      body.appendChild(el('div', { class: 'side-empty' }, el('p', { class: 'muted' }, e.message)));
    }
  }

  /* ------------------------------------------------------------ 查询记录 */
  async function loadRecords() {
    const q = $('#recordSearch').value.trim();
    const aid = $('#recordArticle').value;
    const params = new URLSearchParams();
    if (q) params.set('q', q);
    if (aid) params.set('article_id', aid);
    let data;
    try { data = await apiGet('/api/records?' + params.toString()); }
    catch (e) { return; }
    const rows = data.records || [];
    const tbody = $('#recordsTable tbody');
    tbody.innerHTML = '';
    $('#recordsEmpty').hidden = rows.length > 0;
    rows.forEach((r) => {
      const star = el('button', {
        class: 'star' + (r.favorite ? ' on' : ''),
        title: r.favorite ? '取消收藏' : '加入生词本',
      }, r.favorite ? '★' : '☆');
      star.addEventListener('click', async () => {
        if (r.favorite) {
          await apiDelete('/api/favorites/' + encodeURIComponent(r.word));
          state.favorites.delete(r.word);
          r.favorite = false;
          star.classList.remove('on');
          star.textContent = '☆';
        } else {
          await apiPost('/api/favorites', {
            word: r.word, pos: r.pos, cn: r.cn, sentence: r.sentence, article_id: r.article_id,
          });
          state.favorites.add(r.word);
          r.favorite = true;
          star.classList.add('on');
          star.textContent = '★';
        }
        refreshStats();
        loadFavorites();
      });
      const del = el('button', {
        class: 'star', title: '删除这条记录',
        onclick: async () => {
          await apiDelete('/api/records/' + r.id);
          loadRecords();
          refreshStats();
        },
      }, '✕');
      tbody.appendChild(el('tr', {},
        el('td', {}, el('span', { class: 'w' }, r.word)),
        el('td', {}, r.pos || ''),
        el('td', { class: 'cn' }, r.cn || '—'),
        el('td', { class: 'num' }, String(r.count)),
        el('td', { class: 'time' }, (r.last_at || '').replace('T', ' ').slice(5, 16)),
        el('td', {},
          r.article_id
            ? el('button', {
              class: 'link', onclick: () => openArticle(r.article_id),
            }, r.article_title || ('#' + r.article_id))
            : el('span', { class: 'muted' }, '—')),
        el('td', {}, star, del),
      ));
    });
  }

  /* ------------------------------------------------------------ 生词本 */
  async function loadFavorites() {
    const q = $('#favSearch').value.trim();
    const status = $('#favStatus').value;
    const params = new URLSearchParams({ status });
    if (q) params.set('q', q);
    let data;
    try { data = await apiGet('/api/favorites?' + params.toString()); }
    catch (e) { return; }
    const favs = data.favorites || [];
    try {
      const all = await apiGet('/api/favorites');
      state.favorites = new Set((all.favorites || []).map((f) => f.word));
    } catch (e) { /* ignore */ }
    const grid = $('#favGrid');
    grid.innerHTML = '';
    $('#favEmpty').hidden = favs.length > 0;

    favs.forEach((f) => {
      const chk = el('input', { type: 'checkbox', class: 'chk' });
      chk.checked = state.favSelection.has(f.word);
      chk.addEventListener('change', () => {
        if (chk.checked) state.favSelection.add(f.word);
        else state.favSelection.delete(f.word);
        card.classList.toggle('sel', chk.checked);
      });
      const af = (f.affix && f.affix.parts || []).map((p) => p.form).join(' + ');
      const statusLabel = { new: '未练', practicing: '练习中', mastered: '已掌握' }[f.status] || '未练';
      const card = el('div', { class: 'fav-card' + (chk.checked ? ' sel' : '') },
        el('div', { class: 'st' }, el('span', { class: 'pill-status ' + f.status }, statusLabel)),
        el('div', { class: 'w' }, f.word),
        el('div', { class: 'cn' }, (f.pos ? f.pos + ' ' : '') + (f.cn || '—')),
        af ? el('div', { class: 'af' }, af) : null,
        f.sentence ? el('div', { class: 'sent-box', style: 'margin-top:10px;font-size:12px' }, f.sentence) : null,
        el('div', { class: 'row' },
          el('label', { style: 'display:flex;gap:7px;align-items:center;font-size:12px;color:#78838f' }, chk, '选择'),
          el('div', { style: 'display:flex;gap:6px' },
            el('button', {
              class: 'link', onclick: () => openArticle(f.article_id),
            }, '看原文'),
            el('button', {
              class: 'link', style: 'color:#d64545',
              onclick: async () => {
                await apiDelete('/api/favorites/' + encodeURIComponent(f.word));
                state.favSelection.delete(f.word);
                loadFavorites();
                refreshStats();
                toast('已移除');
              },
            }, '删除'),
          )),
      );
      grid.appendChild(card);
    });
  }

  /* ------------------------------------------------------------ 测验 */
  function prepareQuizView() {
    $('#quizSetup').hidden = false;
    $('#quizRun').hidden = true;
    $('#quizResult').hidden = true;
    apiGet('/api/stats').then((s) => {
      $('#quizPoolHint').textContent = '生词本共 ' + (s.favorites || 0) + ' 词，至少需要 2 词才能出题';
    }).catch(() => {});
  }

  async function startQuiz(extra) {
    const body = Object.assign({
      count: parseInt($('#quizCount').value, 10),
      direction: $('#quizDirection').value,
      mode: $('#quizMode').value,
      scope: $('#quizScope').value,
    }, extra || {});
    let data;
    try { data = await apiPost('/api/quiz/build', body); }
    catch (e) { toast(e.message, 2600); return; }
    state.quiz = { paperId: data.paper_id, questions: data.questions, index: 0, answers: {}, graded: {} };
    $('#quizSetup').hidden = true;
    $('#quizResult').hidden = true;
    $('#quizRun').hidden = false;
    renderQuestion();
  }

  function renderQuestion() {
    const q = state.quiz;
    const cur = q.questions[q.index];
    const card = $('#quizCard');
    card.innerHTML = '';
    $('#quizCounter').textContent = (q.index + 1) + ' / ' + q.questions.length;
    $('#quizProgress').style.width = ((q.index) / q.questions.length * 100) + '%';
    $('#btnSubmitQuiz').hidden = true;

    const dirLabel = cur.direction === 'cn2en' ? '看中文，写出/选出英文单词' : '看英文，选出中文释义';
    card.appendChild(el('div', { class: 'q-index' }, dirLabel));

    if (cur.direction === 'cn2en') {
      card.appendChild(el('div', { class: 'q-prompt' },
        cur.prompt_cn, el('span', { class: 'pos' }, cur.prompt_pos || '')));
    } else {
      card.appendChild(el('div', { class: 'q-prompt' }, cur.prompt_word));
      if (cur.sentence) {
        card.appendChild(el('div', { class: 'q-sent' }, cur.sentence.length > 130
          ? cur.sentence.slice(0, 130) + '…' : cur.sentence));
      }
    }

    const fb = el('div', { class: 'feedback', hidden: true });
    card.appendChild(fb);

    if (cur.mode === 'spell') {
      const input = el('input', { class: 'input spell-input', placeholder: '在此输入英文单词…', autocomplete: 'off' });
      const btn = el('button', { class: 'btn btn-primary', style: 'margin-top:12px' }, '确认');
      const submitSpell = async () => {
        if (fb.dataset.done) return;
        const text = input.value.trim();
        if (!text) { toast('请输入答案'); return; }
        btn.disabled = true;
        await gradeOne(cur, { text }, fb, null);
        input.disabled = true;
      };
      btn.addEventListener('click', submitSpell);
      input.addEventListener('keydown', (e) => { if (e.key === 'Enter') submitSpell(); });
      card.append(input, btn);
      setTimeout(() => input.focus(), 50);
    } else {
      const box = el('div', { class: 'options' });
      cur.options.forEach((opt) => {
        const btn = el('button', { class: 'option' },
          el('span', { class: 'key' }, opt.key), el('span', {}, opt.label));
        btn.addEventListener('click', async () => {
          if (fb.dataset.done) return;
          btn.classList.add('picked');
          await gradeOne(cur, { key: opt.key }, fb, btn, box);
        });
        box.appendChild(btn);
      });
      card.appendChild(box);
    }
    card.appendChild(fb);
  }

  async function gradeOne(cur, answer, fb, btn, box) {
    try {
      const res = await apiPost('/api/quiz/answer', Object.assign({ paper_id: state.quiz.paperId, qid: cur.qid }, answer));
      state.quiz.answers[cur.qid] = answer;
      fb.dataset.done = '1';
      fb.hidden = false;
      fb.className = 'feedback ' + (res.correct ? 'ok' : 'no');
      fb.textContent = '';
      fb.appendChild(el('div', {}, res.correct ? '✓ 正确' : ('✗ 正确答案：' + (res.answer_label || res.answer))));
      if (res.card && res.card.cn) {
        fb.appendChild(el('div', { class: 'tiny muted', style: 'margin-top:4px' },
          res.card.word + ' ' + (res.card.pos || '') + ' · ' + res.card.cn));
      }
      if (res.card && res.card.affix && res.card.affix.parts && res.card.affix.parts.length) {
        fb.appendChild(el('div', { class: 'af tiny' },
          res.card.affix.parts.map((p) => p.form).join(' + ')));
      }
      // 标记正确选项
      if (box) {
        Array.from(box.children).forEach((b) => {
          const key = b.querySelector('.key').textContent;
          if (key === res.answer) b.classList.add('right');
          else if (b.classList.contains('picked')) b.classList.add('wrong');
        });
      }
      advanceQuiz();
    } catch (e) {
      toast(e.message);
    }
  }

  function advanceQuiz() {
    const q = state.quiz;
    const last = q.index >= q.questions.length - 1;
    if (last) {
      $('#btnSubmitQuiz').hidden = false;
      $('#quizProgress').style.width = '100%';
      $('#btnSubmitQuiz').focus();
      return;
    }
    q.index += 1;
    setTimeout(renderQuestion, 420);
  }

  async function submitQuiz() {
    const res = await apiPost('/api/quiz/submit', {
      paper_id: state.quiz.paperId,
      answers: state.quiz.answers,
    });
    $('#quizRun').hidden = true;
    const box = $('#quizResult');
    box.hidden = false;
    box.innerHTML = '';
    const pct = Math.round(res.accuracy * 100);
    box.appendChild(el('div', { class: 'result-head' },
      el('div', { class: 'result-score' }, pct + '%'),
      el('div', {},
        el('h3', {}, '本套练习完成'),
        el('p', { class: 'muted tiny' }, '答对 ' + res.correct + ' / ' + res.total + ' 题，掌握状态已回写生词本'))));
    const list = el('div', { class: 'result-list' });
    res.details.forEach((d) => {
      list.appendChild(el('div', { class: 'result-row ' + (d.correct ? 'ok' : 'no') },
        el('span', { class: 'mark' }, d.correct ? '✓' : '✗'),
        el('div', {},
          el('span', { class: 'w' }, d.card.word || d.word),
          el('span', { class: 'muted' }, ' ' + (d.card.pos || '')),
          el('div', { class: 'tiny muted' }, d.card.cn || ''),
          d.card.sentence ? el('div', { class: 'tiny muted', style: 'margin-top:2px' }, d.card.sentence) : null,
        )));
    });
    box.appendChild(list);
    box.appendChild(el('div', { class: 'actions' },
      el('button', {
        class: 'btn btn-primary',
        onclick: () => { prepareQuizView(); },
      }, '再来一套'),
      el('button', {
        class: 'btn btn-ghost', onclick: () => setView('favorites'),
      }, '查看生词本')));
  }

  /* ------------------------------------------------------------ 设置 */
  async function loadSettings() {
    const s = await apiGet('/api/settings');
    $('#llmBase').value = s.llm_base_url || '';
    $('#llmModel').value = s.llm_model || '';
    $('#llmKey').value = '';
    $('#llmKey').placeholder = s.llm_api_key_set ? '已保存（留空则不修改）' : 'sk-…（只保存在本机）';
    $('#llmTimeout').value = s.llm_timeout || '8';
    $('#llmEnabled').checked = s.llm_enabled === '1';
    $('#llmDictFallback').checked = (s.llm_dict_fallback || '1') === '1';
    const st = await apiGet('/api/stats');
    const box = $('#statBox');
    box.innerHTML = '';
    const items = [
      ['文章', st.articles], ['查询记录', st.records], ['累计查词', st.lookups],
      ['生词本', st.favorites],
    ];
    items.forEach(([k, v]) => box.appendChild(el('div', {}, el('div', { class: 'k' }, k), el('div', { class: 'v' }, String(v)))));

    const health = await apiGet('/api/health').catch(() => null);
    const dictBox = $('#dictBox');
    dictBox.innerHTML = '';
    if (health) {
      [['词库词条', health.words], ['来源', health.source]].forEach(([k, v]) =>
        dictBox.appendChild(el('div', {}, el('div', { class: 'k' }, k), el('div', { class: 'v' }, String(v)))));
      $('#dictHint').textContent = health.spacy ? 'spaCy 已启用' : '规则引擎（未装 spaCy）';
    }
  }

  async function reloadDict() {
    const btn = $('#btnReloadDict');
    btn.disabled = true;
    $('#dictHint').textContent = '加载中…（ECICT 约 3 秒）';
    try {
      const res = await apiPost('/api/dict/reload', {});
      $('#dictHint').textContent = '已加载 ' + res.words + ' 词，用时 ' + res.seconds + ' 秒，清理旧缓存 ' + res.purged + ' 条';
      toast('词库已更新：' + res.words + ' 词');
      await loadHealth();
      await loadSettings();
    } catch (e) {
      $('#dictHint').textContent = e.message;
    } finally {
      btn.disabled = false;
    }
  }

  async function saveSettings() {
    const body = {
      llm_base_url: $('#llmBase').value.trim(),
      llm_model: $('#llmModel').value.trim(),
      llm_timeout: $('#llmTimeout').value.trim() || '8',
      llm_enabled: $('#llmEnabled').checked,
      llm_dict_fallback: $('#llmDictFallback').checked,
    };
    if ($('#llmKey').value.trim()) body.llm_api_key = $('#llmKey').value.trim();
    await apiPost('/api/settings', body);
    toast('已保存');
  }

  /* ------------------------------------------------------------ 绑定事件 */
  function bind() {
    $$('.tab').forEach((t) => t.addEventListener('click', () => setView(t.dataset.view)));
    $$('[data-go]').forEach((b) => b.addEventListener('click', () => setView(b.dataset.go)));

    const modal = $('#modal');
    const openModal = () => { modal.hidden = false; $('#newText').focus(); };
    const closeModal = () => { modal.hidden = true; };
    $('#btnNewArticle').addEventListener('click', openModal);
    $('#btnNewArticle2').addEventListener('click', openModal);
    $('#modalClose').addEventListener('click', closeModal);
    modal.addEventListener('click', (e) => { if (e.target === modal) closeModal(); });
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && !modal.hidden) closeModal();
    });

    $('#newText').addEventListener('input', () => {
      const n = ($('#newText').value.match(/[A-Za-z]+/g) || []).length;
      $('#newHint').textContent = n ? (n + ' 个英文词') : '';
    });

    $('#btnSaveArticle').addEventListener('click', async () => {
      const text = $('#newText').value.trim();
      if (text.length < 20) { toast('正文太短'); return; }
      try {
        const art = await apiPost('/api/articles', { title: $('#newTitle').value.trim(), text });
        $('#newText').value = '';
        $('#newTitle').value = '';
        closeModal();
        await loadArticles();
        await openArticle(art.id);
        toast('已导入：' + art.title);
      } catch (e) { toast(e.message); }
    });

    const loadDemo = async () => {
      try {
        const demo = await apiGet('/api/demo');
        const art = await apiPost('/api/articles', { title: demo.title, text: demo.text });
        await loadArticles();
        await openArticle(art.id);
        toast('已载入示例文章，试着选中 undoubtedly');
      } catch (e) { toast(e.message); }
    };
    $('#btnLoadDemo').addEventListener('click', loadDemo);
    $('#btnLoadDemo2').addEventListener('click', loadDemo);

    const paper = $('#articleBody');
    // 新的一次划词开始前，先清掉上一次的高亮，避免 Range 失效
    document.addEventListener('mousedown', (e) => {
      if (e.target.closest && e.target.closest('#articleBody')) clearHighlights();
    });
    paper.addEventListener('mouseup', () => setTimeout(onSelect, 10));
    paper.addEventListener('keyup', (e) => { if (e.shiftKey) setTimeout(onSelect, 10); });

    $('#recordSearch').addEventListener('input', debounce(loadRecords, 260));
    $('#recordArticle').addEventListener('change', loadRecords);
    $('#btnClearRecords').addEventListener('click', async () => {
      if (!confirm('清空全部查询记录？生词本不受影响。')) return;
      await apiPost('/api/records/clear', {});
      loadRecords();
      refreshStats();
    });

    $('#favSearch').addEventListener('input', debounce(loadFavorites, 260));
    $('#favStatus').addEventListener('change', loadFavorites);
    $('#btnQuizFromFav').addEventListener('click', () => {
      const words = Array.from(state.favSelection);
      if (!words.length) { toast('先勾选几个词，或直接去“出题练习”'); return; }
      if (words.length < 2) { toast('至少选 2 个词'); return; }
      setView('quiz');
      $('#quizCount').value = Math.min(20, words.length);
      startQuiz({ words, scope: 'all' });
      state.favSelection.clear();
    });

    $('#btnStartQuiz').addEventListener('click', () => startQuiz());
    $('#btnQuitQuiz').addEventListener('click', () => prepareQuizView());
    $('#btnSubmitQuiz').addEventListener('click', submitQuiz);

    $('#btnSaveSettings').addEventListener('click', saveSettings);
    $('#btnTestLLM').addEventListener('click', async () => {
      $('#llmHint').textContent = '测试中…';
      const res = await apiPost('/api/settings/test-llm', {});
      $('#llmHint').textContent = res.message + (res.sample ? '（示例：' + res.sample + '）' : '');
    });
    $('#btnClearCache').addEventListener('click', async () => {
      await apiPost('/api/cache/clear', {});
      toast('缓存已清空');
    });
    $('#btnReloadDict').addEventListener('click', reloadDict);
    $('#statusBox').addEventListener('click', () => setView('settings'));
  }

  function debounce(fn, ms) {
    let t = null;
    return (...args) => {
      clearTimeout(t);
      t = setTimeout(() => fn(...args), ms);
    };
  }

  /* 用文字位置构造一个 Range，供深链与测试脚本使用 */
  function rangeOfWord(word) {
    const target = word.toLowerCase();
    const sents = $$('#articleBody .sent');
    for (const s of sents) {
      const node = s.firstChild;
      if (!node || node.nodeType !== Node.TEXT_NODE) continue;
      const idx = node.textContent.toLowerCase().indexOf(target);
      if (idx < 0) continue;
      const range = document.createRange();
      range.setStart(node, idx);
      range.setEnd(node, idx + word.length);
      return { range: range, sentence: s.textContent.trim() };
    }
    return null;
  }

  /* ------------------------------------------------------------ 启动 */
  async function boot() {
    bind();
    setView('read');
    $$('.tab').forEach((t) => t.classList.toggle('active', t.dataset.view === 'read'));
    await loadHealth();
    await loadArticles();
    await refreshStats();
    const favs = await apiGet('/api/favorites').catch(() => ({ favorites: [] }));
    state.favorites = new Set((favs.favorites || []).map((f) => f.word));

    // 深链：?article=<id>&select=<单词或句子> 可直接打开文章并查询
    const params = new URLSearchParams(location.search);
    const aid = params.get('article');
    if (aid) {
      try { await openArticle(Number(aid)); } catch (e) { /* ignore */ }
      const sel = params.get('select') || params.get('word');
      if (sel) {
        if (isSingleWord(sel)) {
          const hit = rangeOfWord(sel);
          await showWord(sel, hit ? hit.sentence : '', Number(aid), hit ? hit.range : null);
          if (params.get('ai') && state.lastAiBtn) state.lastAiBtn.click();
        } else {
          await showTranslation(sel, sel, 'sentence');
        }
      }
    }
    const view = params.get('view');
    if (view && $('#view-' + view)) setView(view);
    if (view === 'quiz' && params.get('autostart')) startQuiz();
    if (!state.articles.length) {
      $('#emptyHint').hidden = false;
    }
  }

  // 允许在 Node 里单独测试纯函数（不启动浏览器）
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = { expandWordBounds, isSingleWord };
  }
  if (typeof document !== 'undefined') {
    document.addEventListener('DOMContentLoaded', boot);
  }
})();
