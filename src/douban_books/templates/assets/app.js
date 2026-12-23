const { t, tLabel, isEn, getLang, setLang } = window.I18N;
const labels={all:'全部书籍',tag:'标签',doulist:'豆列',series:'丛书',top250:'Top 250'};
const sourcePrompts={tag:['查找标签','输入标签名'],doulist:['查找豆列','输入豆列名'],series:['查找丛书','输入丛书名']};
let catalog=null,kind='all',source=null,books=[],page=1,totalPages=1,resultCount=0,requestId=0,allWorker=null,pageSize=50;
const $=selector=>document.querySelector(selector);
const esc=value=>String(value??'').replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
const pageStore=new BookPageStore();

let pickerKind = 'all';
let filters = { query: '', minRating: 0, minVotes: 0 };

function showFailure(key, retry) {
  $('#status').textContent = t(key);
  const button = $('#load-retry');
  button.hidden = false;
  button.onclick = retry;
}

function showCatalogInfo() {
  const count = catalog.all_books.count;
  const formatted = count.toLocaleString(isEn() ? 'en-US' : 'zh-CN');
  $('#all-count').textContent = !isEn() && count >= 10000 ? (count / 10000).toFixed(1) + '万' : formatted;
  $('#modal-all-count-pill').textContent = formatted;
  $('#formula').textContent = t('formula', { formula: catalog.formula });
  $('#generated-at').textContent = t('updated', { date: new Date(catalog.generated_at).toLocaleString(isEn() ? 'en-US' : 'zh-CN') });
}

async function loadCatalog() {
  const controls = document.querySelectorAll('.tab, #all-book-search, #all-threshold-controls input, #all-threshold-controls button, #page-size, #openCategoryFromFilter, #mobileDrawerSwitchCategory, #mobileDrawerSearch');
  controls.forEach(el => { el.disabled = true; });
  $('#load-retry').hidden = true;
  $('#status').textContent = t('loadingCatalog');
  try {
    const response = await fetch('data/catalog.json', { cache: 'no-cache' });
    if (!response.ok) throw Error(response.status);
    const data = await response.json();
    for (const name of ['tag', 'doulist', 'series']) $('#'+name+'-count').textContent = data.categories[name].length;
    catalog = data;
    pageStore.version = data.generated_at;
    showCatalogInfo();
  } catch (error) {
    catalog = null;
    console.error(error);
    showFailure('catalogFail', loadCatalog);
    return;
  }
  controls.forEach(el => { el.disabled = false; });
  chooseKind('all');
}

document.querySelectorAll('.tab').forEach(button => button.addEventListener('click', () => chooseKind(button.dataset.kind)));
$('#source-search').addEventListener('input', renderSources);

function applyFilters() {
  if (!catalog || kind !== 'all') return;
  filters = {
    query: $('#all-book-search').value.trim(),
    minRating: Math.max(0, Math.min(10, Number($('#min-rating').value) || 0)),
    minVotes: Math.max(0, Math.floor(Number($('#min-votes').value) || 0)),
  };
  $('#min-rating').value = filters.minRating.toFixed(1);
  $('#min-votes').value = String(filters.minVotes);
  loadPage(1, false);
}

$('#all-threshold-controls').addEventListener('submit', event => {
  event.preventDefault();
  applyFilters();
});
$('#reset-all-filters').addEventListener('click', () => {
  $('#all-threshold-controls').reset();
  applyFilters();
});
$('#all-book-search').addEventListener('keydown', event => {
  if (event.key === 'Enter' && !event.isComposing && event.keyCode !== 229) {
    event.preventDefault();
    applyFilters();
    if (window.innerWidth <= 800) closeSwitchCategoryModal();
  }
});
$('#first-page').addEventListener('click',()=>loadPage(1));
$('#previous-page').addEventListener('click',()=>loadPage(page-1));
$('#next-page').addEventListener('click',()=>loadPage(page+1));
$('#last-page').addEventListener('click',()=>loadPage(totalPages));
$('#go-page').addEventListener('click',goToInputPage);
$('#page-number').addEventListener('keydown',event=>{if(event.key==='Enter')goToInputPage()});
$('#page-size').addEventListener('change',()=>{pageSize=Number($('#page-size').value)||50;loadPage(1)});

// A tab in the phone picker changes the available choices, not the active list.
function chooseKind(nextKind) {
  if (!catalog) return;
  pickerKind = nextKind;
  document.querySelectorAll('.tab').forEach(item => {
    const selected = item.dataset.kind === pickerKind;
    item.classList.toggle('active', selected);
    item.setAttribute('aria-pressed', String(selected));
  });
  $('#all-controls').hidden = pickerKind !== 'all';
  $('#source-controls').hidden = pickerKind === 'all';
  $('#source-search-fields').hidden = pickerKind === 'top250';
  $('#source-search').value = '';
  if (sourcePrompts[pickerKind]) {
    const [label, placeholder] = sourcePrompts[pickerKind];
    $('#source-search-label').textContent = tLabel(label);
    $('#source-search').placeholder = tLabel(placeholder);
  }
  renderSources();
  if (!switchCategoryModal.open) {
    if (pickerKind === 'all') selectSource(null);
    else selectSource(catalog.categories[pickerKind][0] ?? null);
  }
}

function selectSource(item) {
  pageStore.cancel();
  kind = pickerKind;
  source = item;
  const all = kind === 'all';
  if (switchCategoryModal.open) closeSwitchCategoryModal();
  $('#all-threshold-controls').hidden = !all;
  $('#kind-label').textContent = tLabel(labels[kind]);
  $('#source-title').textContent = all ? tLabel(labels.all) : source?.label || t('noSourceMatch');
  updateMobileCategoryLabel();
  if (!all) {
    document.querySelectorAll('#source-list button').forEach(button => {
      const active = button.dataset.key === String(source?.key);
      button.classList.toggle('active', active);
      button.setAttribute('aria-pressed', String(active));
    });
  }
  loadPage(1, false);
}

function renderSources() {
  if (!catalog || pickerKind === 'all') return;
  const list = $('#source-list');
  list.classList.toggle('is-tag-category', pickerKind === 'tag');
  const query = $('#source-search').value.trim().toLowerCase();
  const matches = catalog.categories[pickerKind].filter(item => (item.label + ' ' + item.key).toLowerCase().includes(query));
  list.replaceChildren();
  for (const item of matches) {
    const button = document.createElement('button');
    button.className = 'source-item' + (source === item ? ' active' : '');
    button.title = item.label;
    button.dataset.key = item.key;
    button.setAttribute('aria-pressed', String(source === item));
    button.innerHTML = '<span>' + esc(item.label) + '</span><span>' + item.count.toLocaleString() + '</span>';
    button.addEventListener('click', () => selectSource(item));
    list.appendChild(button);
  }
  if (!matches.length) list.textContent = t('noSourceMatch');
}

function filterAllBooks(target, current, done, fail) {
  if (!allWorker) allWorker = new Worker('assets/all-books-worker.js?v=20261023-1');
  const worker = allWorker;
  worker.onmessage = ({ data }) => {
    if (data.requestId !== current || current !== requestId) return;
    if (data.error) fail(data.error);
    else done(data);
  };
  worker.onerror = worker.onmessageerror = event => {
    event.preventDefault();
    worker.terminate();
    if (allWorker === worker) allWorker = null;
    fail(event.message || event.type);
  };
  worker.postMessage({ requestId: current, file: catalog.all_books.file, page: target, pageSize, ...filters });
}

async function loadPage(target, move = true) {
  if (!catalog) return;
  const current = ++requestId;
  const all = kind === 'all';
  const { query, minRating, minVotes } = filters;
  const useIndex = all && (query || minRating || minVotes || !catalog.all_books.paged);
  $('#load-retry').hidden = true;
  $('#book-rows').replaceChildren();
  $('#pagination').hidden = true;
  const summary = $('#active-filters');
  const parts = [
    query && '“' + query + '”',
    minRating && t('ratingFilter', { n: minRating.toFixed(1) }),
    minVotes && t('votesFilter', { n: minVotes }),
  ].filter(Boolean);
  summary.hidden = !all || !parts.length;
  summary.textContent = t('activeFilters', { conditions: parts.join(' · ') });
  if (!all && !source) {
    $('#status').textContent = t('noSourceMatch');
    return;
  }
  $('#status').textContent = useIndex ? t('filterAll') : t('loadingPage', { page: target });

  function fail(error) {
    if (current !== requestId) return;
    console.error(error);
    showFailure(useIndex ? 'allIndexFail' : 'pageFail', () => loadPage(target, move));
  }
  function done(data) {
    if (current !== requestId) return;
    books = all ? data.books.map(item => ({ id: item[0], title: item[1], rating: item[2], rating_count: item[3], author: item[4] ?? null, url: 'https://book.douban.com/subject/' + item[0] + '/' })) : data.books;
    page = data.page;
    totalPages = data.pages;
    resultCount = data.count;
    renderBookRows(pageSize);
    $('#status').textContent = t('pageStatus', { page, total: totalPages, count: books.length, result: resultCount.toLocaleString(isEn() ? 'en-US' : 'zh-CN') });
    updatePagination();
    if (move && !document.querySelector('dialog[open]')) {
      $('#status').focus({ preventScroll: true });
      $('#status').scrollIntoView({ block: 'start' });
    }
  }
  try {
    if (useIndex) {
      pageStore.cancel();
      filterAllBooks(target, current, done, fail);
    } else {
      done(await pageStore.range(all ? catalog.all_books.paged : source, target, pageSize));
    }
  } catch (error) { fail(error); }
}

function openBook(url) {
  window.open(url, "_blank", "noopener,noreferrer");
}

function renderBookRows(pageSize){
  if (books.length === 0) {
    $('#book-rows').innerHTML = '<tr><td colspan="6" class="message">' + t('empty') + '</td></tr>';
    return;
  }
  const offset = (page - 1) * pageSize;
  $('#book-rows').innerHTML = books.map((book, index) => {
    const rank = offset + index + 1;
    const ratingStr = book.rating == null ? '—' : Number(book.rating).toFixed(1);
    const votesStr = book.rating_count == null ? '—' : book.rating_count.toLocaleString();
    const url = encodeURI(book.url);
    const safeTitle = esc(book.title);
    const safeAuthor = esc(book.author);
    const authorCell = safeAuthor
      ? `<span class="author-name" title="${safeAuthor}">${safeAuthor}</span>`
      : '—';
    return `<tr data-url="${url}" tabindex="0" role="link" aria-label="${esc(t('open.aria',{title:book.title}))}">` +
      `<td class="rank">${rank}</td>` +
      `<td class="id">${book.id}</td>` +
      `<td class="title"><a class="book-title-link" href="${url}" target="_blank" rel="noopener">${safeTitle}</a><span class="inline-id">ID ${book.id}</span></td>` +
      `<td class="author">${authorCell}</td>` +
      `<td class="rating">${ratingStr}</td>` +
      `<td class="rating-count">${votesStr}</td>` +
    `</tr>`;
  }).join('');
}

function updatePagination(){
  $('#pagination').hidden=totalPages<=1;
  $('#page-number').value=page;$('#page-number').max=totalPages;
  $('#page-total').textContent=t('pagination.total',{pages:totalPages});
  $('#first-page').disabled=page===1;$('#previous-page').disabled=page===1;
  $('#next-page').disabled=page===totalPages;$('#last-page').disabled=page===totalPages;
}

function goToInputPage(){loadPage($('#page-number').value)}


// ---- 主题、抽屉、切类弹窗控制器 ----
const themeToggleBtn = document.getElementById('theme-toggle-btn');
const mobileThemeToggle = document.getElementById('mobile-theme-toggle');
const drawerLayer = document.getElementById('mobile-drawer-layer');
const drawerToggle = document.getElementById('mobile-drawer-toggle');
const drawerClose = document.getElementById('mobile-drawer-close');
const drawerBackdrop = document.getElementById('mobile-drawer-backdrop');

const switchCategoryModal = document.getElementById('switch-category-modal');
const closeSwitchCategoryModalBtn = document.getElementById('closeSwitchCategoryModal');
const openCategoryFromFilter = document.getElementById('openCategoryFromFilter');
const mobileDrawerSwitchCategory = document.getElementById('mobileDrawerSwitchCategory');

const formulaModal = document.getElementById('formula-modal');
const closeFormulaModalBtn = document.getElementById('closeFormulaModal');
const mobileDrawerFormula = document.getElementById('mobileDrawerFormula');
const mobileDrawerSearch = document.getElementById('mobileDrawerSearch');

function getStoredTheme() {
  const saved = localStorage.getItem('douban_books_theme');
  if (saved === 'dark' || saved === 'light') return saved;
  return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
}

function applyTheme(theme) {
  const isDark = theme === 'dark';
  document.documentElement.setAttribute('data-theme', isDark ? 'dark' : 'light');
  try {
    localStorage.setItem('douban_books_theme', theme);
  } catch (_) {}

  const navSun = document.getElementById('theme-icon-sun');
  const navMoon = document.getElementById('theme-icon-moon');
  if (navSun) navSun.style.display = isDark ? 'inline-block' : 'none';
  if (navMoon) navMoon.style.display = isDark ? 'none' : 'inline-block';

  const drawerSun = document.getElementById('drawer-theme-icon-sun');
  const drawerMoon = document.getElementById('drawer-theme-icon-moon');
  if (drawerSun) drawerSun.style.display = isDark ? 'none' : 'inline-block';
  if (drawerMoon) drawerMoon.style.display = isDark ? 'inline-block' : 'none';
}

function toggleTheme() {
  const current = document.documentElement.getAttribute('data-theme') || getStoredTheme();
  applyTheme(current === 'dark' ? 'light' : 'dark');
}

applyTheme(getStoredTheme());

if (themeToggleBtn) themeToggleBtn.addEventListener('click', toggleTheme);
if (mobileThemeToggle) mobileThemeToggle.addEventListener('click', toggleTheme);

function openDrawer() {
  if (drawerLayer) {
    drawerLayer.hidden = false;
    drawerLayer.showModal();
    drawerToggle?.setAttribute('aria-expanded', 'true');
    document.body.style.overflow = 'hidden';
  }
}

drawerLayer?.addEventListener('cancel', (event) => {
  event.preventDefault();
  closeDrawer();
});

function closeDrawer() {
  if (drawerLayer) {
    drawerLayer.close();
    drawerLayer.hidden = true;
    drawerToggle?.setAttribute('aria-expanded', 'false');
    document.body.style.overflow = '';
  }
}

if (drawerToggle) drawerToggle.addEventListener('click', openDrawer);
if (drawerClose) drawerClose.addEventListener('click', closeDrawer);
if (drawerBackdrop) drawerBackdrop.addEventListener('click', closeDrawer);

function openSwitchCategoryModal() {
  if (switchCategoryModal) {
    switchCategoryModal.hidden = false;
    switchCategoryModal.showModal();
    chooseKind(kind);
    document.body.style.overflow = 'hidden';
  }
}

switchCategoryModal?.addEventListener('cancel', (event) => {
  event.preventDefault();
  closeSwitchCategoryModal();
});

function closeSwitchCategoryModal() {
  if (switchCategoryModal) {
    if (pickerKind !== kind) chooseKind(kind);
    switchCategoryModal.close();
    switchCategoryModal.hidden = true;
    document.body.style.overflow = '';
  }
}

if (closeSwitchCategoryModalBtn) closeSwitchCategoryModalBtn.addEventListener('click', closeSwitchCategoryModal);
if (switchCategoryModal) {
  switchCategoryModal.addEventListener('click', (e) => {
    if (e.target === switchCategoryModal) closeSwitchCategoryModal();
  });
}
if (openCategoryFromFilter) {
  openCategoryFromFilter.addEventListener('click', openSwitchCategoryModal);
}
if (mobileDrawerSwitchCategory) {
  mobileDrawerSwitchCategory.addEventListener('click', () => {
    closeDrawer();
    openSwitchCategoryModal();
  });
}

function openFormulaModal() {
  if (formulaModal) {
    formulaModal.hidden = false;
    formulaModal.showModal();
    document.body.style.overflow = 'hidden';
  }
}

formulaModal?.addEventListener('cancel', (event) => {
  event.preventDefault();
  closeFormulaModal();
});

function closeFormulaModal() {
  if (formulaModal) {
    formulaModal.close();
    formulaModal.hidden = true;
    document.body.style.overflow = '';
  }
}

if (closeFormulaModalBtn) closeFormulaModalBtn.addEventListener('click', closeFormulaModal);
if (formulaModal) {
  formulaModal.addEventListener('click', (e) => {
    if (e.target === formulaModal) closeFormulaModal();
  });
}
if (mobileDrawerFormula) {
  mobileDrawerFormula.addEventListener('click', () => {
    closeDrawer();
    openFormulaModal();
  });
}

if (mobileDrawerSearch) {
  mobileDrawerSearch.addEventListener('click', () => {
    closeDrawer();
    if (kind !== 'all' && window.innerWidth <= 800) openSwitchCategoryModal();
    const searchInput = kind==='all' ? $('#all-book-search') : kind==='top250' ? null : $('#source-search');
    if (searchInput) {
      searchInput.focus();
      searchInput.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
  });
}

window.addEventListener('keydown', (e) => {
  if (e.defaultPrevented || e.ctrlKey || e.altKey || e.metaKey || e.isComposing || e.keyCode === 229 || e.repeat || document.activeElement?.isContentEditable) return;
  const isInputActive = ['INPUT', 'SELECT', 'TEXTAREA'].includes(document.activeElement?.tagName);
  if ((e.key === 'd' || e.key === 'D') && !isInputActive) {
    e.preventDefault();
    toggleTheme();
  }
});

function updateMobileCategoryLabel(subLabel) {
  const mobileVal = document.getElementById('mobileCurrentCategory');
  if (!mobileVal) return;
  const mainLabel = tLabel(labels[kind] || '全部书籍');
  if (subLabel) {
    mobileVal.textContent = `${mainLabel} / ${subLabel}`;
  } else if (kind === 'all') {
    mobileVal.textContent = tLabel('全部书籍');
  } else if (source && source.label) {
    mobileVal.textContent = `${mainLabel} / ${source.label}`;
  } else {
    mobileVal.textContent = mainLabel;
  }
}

// 动态响应式转移 Tabs 和 Source-Panel（桌面端在顶部和侧边，移动端在切类弹窗中）
function syncCategoryPlacement() {
  const isMobile = window.innerWidth <= 800;
  if (window.innerWidth > 720 && drawerLayer && !drawerLayer.hidden) closeDrawer();
  if (!isMobile && switchCategoryModal && !switchCategoryModal.hidden) closeSwitchCategoryModal();
  const desktopCatSlot = document.getElementById('desktop-category-slot');
  const desktopSrcSlot = document.getElementById('desktop-source-slot');
  const modalCatSlot = document.getElementById('modal-category-slot');
  const tabsNav = document.getElementById('category-tabs-nav');
  const srcPanel = document.getElementById('source-panel');

  if (!tabsNav || !srcPanel || !desktopCatSlot || !desktopSrcSlot || !modalCatSlot) return;

  if (isMobile) {
    if (modalCatSlot.firstElementChild !== tabsNav) {
      modalCatSlot.appendChild(tabsNav);
      modalCatSlot.appendChild(srcPanel);
    }
  } else {
    if (desktopCatSlot.firstElementChild !== tabsNav) {
      desktopCatSlot.appendChild(tabsNav);
    }
    if (desktopSrcSlot.firstElementChild !== srcPanel) {
      desktopSrcSlot.appendChild(srcPanel);
    }
  }
}

window.addEventListener('resize', syncCategoryPlacement);
syncCategoryPlacement();


$('#modalAllBooksChoiceBtn').addEventListener('click', () => selectSource(null));
loadCatalog();

// 书籍卡片点击整行跳转与键盘回车交互
const bookRowsTable = document.getElementById('book-rows');
if (bookRowsTable) {
  bookRowsTable.addEventListener('click', (e) => {
    const row = e.target.closest('tr[data-url]');
    if (!row) return;
    if (e.target.closest('a')) return;
    const url = row.dataset.url;
    if (url) openBook(url);
  });
  bookRowsTable.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' || e.key === ' ') {
      const row = e.target.closest('tr[data-url]');
      if (row && e.target === row) {
        e.preventDefault();
        const url = row.dataset.url;
        if (url) openBook(url);
      }
    }
  });
}

// 语言切换后重渲染当前视图（静态文案由 assets/i18n.js 处理）
document.addEventListener('i18n:change', () => {
  if (!catalog) return;
  showCatalogInfo();
  $('#kind-label').textContent = tLabel(labels[kind]);
  $('#source-title').textContent = kind === 'all' ? tLabel('全部书籍') : (source ? source.label : t('pickSource'));
  updateMobileCategoryLabel(source && source.label ? source.label : undefined);
  loadPage(page || 1, false);
});
