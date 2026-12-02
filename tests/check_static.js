// 静态检查：$('#id') 引用的元素是否都存在；事件绑定到的元素是否都存在
const fs = require('fs');
const path = require('path');

const dir = path.join(__dirname, '..', 'static');
const js = fs.readFileSync(path.join(dir, 'app.js'), 'utf8');
const html = fs.readFileSync(path.join(dir, 'index.html'), 'utf8');

const ids = new Set([...html.matchAll(/id="([^"]+)"/g)].map((m) => m[1]));
const refs = [...js.matchAll(/\$\('#([A-Za-z0-9_-]+)'\)/g)].map((m) => m[1]);
const missing = [...new Set(refs)].filter((r) => !ids.has(r));

// 选择器：#view-xxx 是否都有对应 section
const views = [...new Set([...js.matchAll(/setView\('([a-z]+)'\)/g)].map((m) => m[1]))];
const missingViews = views.filter((v) => !ids.has('view-' + v));

// data-view 与 view id 是否对应
const tabViews = [...html.matchAll(/data-view="([a-z]+)"/g)].map((m) => m[1]);
const orphanTabs = [...new Set(tabViews)].filter((v) => !ids.has('view-' + v));

console.log('HTML 中 id 数量:', ids.size);
console.log("JS 引用 id 数量:", new Set(refs).size);
console.log('缺失的 id:', missing.length ? missing : '无');
console.log('缺失的视图容器:', missingViews.length ? missingViews : '无');
console.log('无对应视图的 tab:', orphanTabs.length ? orphanTabs : '无');
process.exit(missing.length || missingViews.length || orphanTabs.length ? 1 : 0);
