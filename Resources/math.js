// MDView 數學公式：markdown-it 外掛，用本機 KaTeX 渲染
// 語法同 adm2026 md_editor：$..$、$$..$$、\(..\)、\[..\]、```math／```latex／```katex
// 輸出 <span class="math-inline"> / <div class="math-block">，data-tex 存原始 LaTeX（編輯與轉回 Markdown 用）
(function () {
  const escAttr = t => t.replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  function mathHTML(tex, block) {
    let inner;
    try { inner = katex.renderToString(tex, { displayMode: block, throwOnError: false, strict: 'ignore' }); }
    catch (e) { inner = '<code>' + escAttr(tex) + '</code>'; }
    const tag = block ? 'div' : 'span';
    return '<' + tag + ' class="math-' + (block ? 'block' : 'inline') + '" contenteditable="false" data-tex="' + escAttr(tex) + '">' + inner + '</' + tag + '>';
  }
  window.mathHTML = mathHTML;

  function mathInline(state, silent) {
    const src = state.src, pos = state.pos, c = src.charCodeAt(pos);
    let m = null;
    const s = src.slice(pos, state.posMax);
    if (c === 0x5C /* \ */) { if (src[pos + 1] === '(') m = s.match(/^\\\(([\s\S]+?)\\\)/); }
    else if (c === 0x24 /* $ */) m = s.match(/^\$\$([^$]+?)\$\$/) || s.match(/^\$(?![\s$])([^$\n]*?[^\s$\\])\$(?!\d)/) || s.match(/^\$([^\s$])\$(?!\d)/);
    if (!m) return false;
    if (!silent) { const t = state.push('math_inline', 'span', 0); t.content = m[1]; t.markup = m[0]; }
    state.pos += m[0].length;
    return true;
  }

  function mathBlock(state, start, end, silent) {
    if (state.sCount[start] - state.blkIndent >= 4) return false;
    const lineAt = i => state.src.slice(state.bMarks[i] + state.tShift[i], state.eMarks[i]);
    const first = lineAt(start);
    let close;
    if (first.startsWith('$$')) close = '$$'; else if (first.startsWith('\\[')) close = '\\]'; else return false;
    const rest = first.slice(2).trimEnd();
    let tex, last = start;
    if (rest.endsWith(close) && rest.slice(0, -close.length).trim()) {
      tex = rest.slice(0, -close.length);              // 單行 $$ ... $$
    } else if (!rest.includes(close.charAt(0) === '$' ? '$$' : '\\]')) {
      const body = [rest];
      let found = false;
      for (last = start + 1; last < end; last++) {
        const l = state.src.slice(state.bMarks[last], state.eMarks[last]), t = l.trimEnd();
        if (t.endsWith(close)) { body.push(t.slice(0, -close.length)); found = true; break; }
        body.push(l);
      }
      if (!found) return false;
      tex = body.join('\n');
    } else return false;                               // 同一行後面還有文字：當行內公式
    if (silent) return true;
    const t = state.push('math_block', 'div', 0);
    t.block = true; t.content = tex.trim(); t.map = [start, last + 1]; t.markup = close;
    state.line = last + 1;
    return true;
  }

  window.markdownitMath = function (md) {
    md.inline.ruler.before('escape', 'math_inline', mathInline);
    md.block.ruler.before('fence', 'math_block', mathBlock, { alt: ['paragraph', 'reference', 'blockquote', 'list'] });
    md.renderer.rules.math_inline = (t, i) => mathHTML(t[i].content, false);
    md.renderer.rules.math_block = (t, i) => mathHTML(t[i].content, true) + '\n';
    const fence = md.renderer.rules.fence;
    md.renderer.rules.fence = (t, i, o, env, self) => {
      const lang = (t[i].info || '').trim().split(/\s+/)[0].toLowerCase();
      if (lang === 'math' || lang === 'latex' || lang === 'katex' || lang === 'tex') return mathHTML(t[i].content.replace(/\n$/, ''), true) + '\n';
      return fence(t, i, o, env, self);
    };
  };
})();
