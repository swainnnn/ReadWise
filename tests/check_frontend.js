// 前端纯函数测试：划词补全 + 单词判定（node tests/check_frontend.js）
const path = require('path');
const fs = require('fs');

// app.js 是 IIFE，末尾有 module.exports 导出；这里用 vm 在无 DOM 环境下加载
const vm = require('vm');
const code = fs.readFileSync(path.join(__dirname, '..', 'static', 'app.js'), 'utf8');
const sandbox = { module: { exports: {} }, console };
sandbox.exports = sandbox.module.exports;
vm.createContext(sandbox);
vm.runInContext(code, sandbox);
const { expandWordBounds, isSingleWord } = sandbox.module.exports;

let fail = 0;
function eq(name, got, want) {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (!ok) fail += 1;
  console.log((ok ? 'PASS ' : 'FAIL ') + name + (ok ? '' : '  got=' + JSON.stringify(got) + ' want=' + JSON.stringify(want)));
}

const sentence = 'The report was widely criticized as an undoubted overstatement.';
function boundsOf(text, snippet, offsetInSnippet, len) {
  const start = text.indexOf(snippet) + offsetInSnippet;
  return expandWordBounds(text, start, start + len);
}
function slice(text, b) { return text.slice(b[0], b[1]); }

// ① 漏选前半截：选中 "moderatel"（少了 y）
eq('漏选末尾', slice(sentence, boundsOf(sentence, 'criticized', 0, 9)), 'criticized');
eq('漏选开头', slice(sentence, boundsOf(sentence, 'criticized', 3, 7)), 'criticized');
eq('中间一小段', slice(sentence, boundsOf(sentence, 'overstatement', 4, 3)), 'overstatement');
// ② 多选了标点（选区不含空格时才会补全）
eq('带空格不补全（由 onSelect 判定）', expandWordBounds(sentence, sentence.indexOf('report'), sentence.indexOf('report') + 4).length, 2);
const withComma = 'widely, criticized';
const idx = withComma.indexOf('widely') + 3;
eq('带逗号', withComma.slice(...expandWordBounds(withComma, idx, idx + 2)), 'widely');
// ③ 整词选中不变
eq('整词不变', expandWordBounds('undoubted', 0, 9), [0, 9]);
// ④ 撇号算词内字符
const contra = "it doesn't matter";
const ci = contra.indexOf("doesn't") + 5;
eq('撇号', contra.slice(...expandWordBounds(contra, ci, ci + 1)), "doesn't");
// ⑤ 连字符复合词
const comp = 'a long-term plan';
const li = comp.indexOf('long') + 2;
eq('连字符', comp.slice(...expandWordBounds(comp, li, li + 1)), 'long-term');
// ⑥ 单词判定
eq('单字母 b 忽略', isSingleWord('b'), false);
eq('单字母 I 接受', isSingleWord('I'), true);
eq('带标点不是单词', isSingleWord('word,'), false);
eq('撇号词是单词', isSingleWord("don't"), true);

console.log(fail ? '\n' + fail + ' 项失败' : '\n前端纯函数测试全部通过 ✓');
process.exit(fail ? 1 : 0);
