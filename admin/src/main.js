import './style.css';
import './pull-to-refresh.css';
import './motion.css';
import { setCount, animateRows } from './motion.js';
import { createIcons, RefreshCw, LogOut, Search, ArrowLeft, ArrowRight, Send, Reply, X, Image, MoreVertical, Copy, Menu, LayoutDashboard, Phone, Bell, BellRing, Edit3, Activity, ChevronDown, ChevronUp, Megaphone, Download, SlidersHorizontal } from 'lucide';

// One refresh icon everywhere (same artwork as the home screen's refresh button),
// and the same chat bubble as the Inbox tab for empty states.
const RefreshIcon = [
  ['path', { d: 'M19.52 14.74A8 8 0 1 1 13.39 4.12' }],
  ['path', { d: 'M16.8 4.7 12.9 1 11.9 6.9z', fill: 'currentColor', 'stroke-linejoin': 'round' }],
];
const ChatBubbleIcon = [
  ['path', { d: 'M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z' }],
];
const SWIPE_CALL_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72c.13.96.36 1.9.7 2.81a2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45c.91.34 1.85.57 2.81.7A2 2 0 0 1 22 16.92z"/></svg>';
const SWIPE_TAG_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20.59 13.41l-7.17 7.17a2 2 0 0 1-2.83 0L2 12V2h10l8.59 8.59a2 2 0 0 1 0 2.82z"/><line x1="7" y1="7" x2="7.01" y2="7"/></svg>';
const SPINNER_SVG = '<svg class="spin" viewBox="0 0 24 24" aria-hidden="true"><path d="M19.52 14.74A8 8 0 1 1 13.39 4.12"/><path d="M16.8 4.7 12.9 1 11.9 6.9z" fill="currentColor" stroke-linejoin="round"/></svg>';

// ── STATE ─────────────────────────────────────────────────────────
let adminUsername = localStorage.getItem('admin_username') || '';
// Password is never kept client-side; auth is an HttpOnly session cookie set by /admin/login.
// Legacy: a password stored by older versions is migrated to a cookie once, then deleted.
const legacyStoredPassword = localStorage.getItem('admin_password') || '';
localStorage.removeItem('admin_password');
let isMasterAdmin = localStorage.getItem('is_master_admin') === 'true';
let currentBizId = localStorage.getItem('current_biz_id') || '';
let activeSessionId = null;
let activeSessionLastUpdated = null;
let chats = [];
let activeHistory = [];
let pollTimer = null;
let lastChatsHash = '';
let chatsFetchInFlight = false;
let chatsOffset = 0;
let hasMoreChats = true;
let isLoadingMore = false;
let historyFetchInFlightForSession = null;
let historyOffset = 0;
let hasMoreHistory = true;
let historyLoading = false;
const historyCache = {}; // In-memory cache for chat history keyed by sessionId
let replyingToMessageId = null;
let replyingToText = '';
let selectedImageFile = null;
let selectedImageUrl = null;
let activeDateRange = localStorage.getItem('admin_date_range') || '7d';
let activeKpiFilter = null;
let chatTabActive = 'organic';
let suppressStatusFilterListener = false;
let swRegistration = null;
let pendingNotificationRoute = null;
const bizNames = {}; // biz_id -> display name
const NOTIFICATION_UNSUPPORTED = !('Notification' in window) || !('serviceWorker' in navigator) || !('PushManager' in window);
const NOTIFICATION_STORAGE_KEY = 'admin_notifications_enabled';

function parseSessionId(sessionId) {
  const sid = String(sessionId || '');
  const sep = sid.indexOf(':');
  const hotelId = sep >= 0 ? sid.slice(0, sep) : '';
  const channelPart = sep >= 0 ? sid.slice(sep + 1) : sid;
  return { hotelId, channelPart };
}

async function getBusinessName(bizId) {
  const id = String(bizId || '').trim();
  if (!id) return '';
  if (bizNames[id]) return bizNames[id];
  try {
    const res = await fetch('/admin/me');
    if (res.ok) {
      const me = await res.json();
      if (me.biz_id) bizNames[me.biz_id] = me.biz_name || me.biz_id;
    }
  } catch (e) { /* fall back to the id */ }
  return bizNames[id] || id;
}

async function updateAdminHeaderTitle() {
  const scopeBizId = isMasterAdmin ? (currentBizId || '') : '';
  const bizName = scopeBizId ? await getBusinessName(scopeBizId) : (await getBusinessName(adminUsername) || adminUsername);
  const label = `${bizName || 'Vyapo'} Admin`.trim();
  const headerEl = document.getElementById('admin-header-title');
  // The home header shows just the business name; "Admin" stays in the login title and tab title.
  if (headerEl) headerEl.textContent = label.replace(/\s+Admin$/i, '') || label;
  const loginEl = document.getElementById('login-title');
  if (loginEl) loginEl.textContent = label;
  document.title = label;
  updatePropertySwitcherUI();
}

// ── HOME: property switcher, status chips, bottom navigation ───────
function hasPropertySwitcher() {
  const select = document.getElementById('property-select');
  return !!select && !select.classList.contains('hidden') && select.options.length > 1;
}

function updatePropertySwitcherUI() {
  const btn = document.getElementById('property-btn');
  if (!btn) return;
  const switchable = hasPropertySwitcher();
  btn.disabled = !switchable;
  document.getElementById('property-chevron')?.classList.toggle('hidden', !switchable);
  const label = document.getElementById('home-hdr-label');
  if (label) label.textContent = switchable ? 'Business' : 'Business admin';
  if (!switchable) closePropertyPanel();
}

function isPropertyPanelOpen() {
  return document.getElementById('property-panel')?.classList.contains('open') || false;
}

function openPropertyPanel() {
  const select = document.getElementById('property-select');
  const panel = document.getElementById('property-panel');
  if (!select || !panel || !hasPropertySwitcher()) return;
  closeMainMenu();
  const options = document.getElementById('property-options');
  options.innerHTML = [...select.options].map(opt => `
    <button type="button" class="property-opt ${opt.value === select.value ? 'on' : ''}"
            role="option" aria-selected="${opt.value === select.value}" data-id="${escapeHtml(opt.value)}">
      <span class="property-radio"></span>${escapeHtml(opt.textContent)}
    </button>`).join('');
  options.querySelectorAll('.property-opt').forEach(btn => {
    btn.addEventListener('click', () => {
      const id = btn.dataset.id;
      closePropertyPanel();
      if (select.value !== id) {
        select.value = id;
        select.dispatchEvent(new Event('change'));
      }
    });
  });
  panel.classList.add('open');
  panel.setAttribute('aria-hidden', 'false');
  document.getElementById('property-scrim')?.classList.add('open');
  document.getElementById('property-btn')?.setAttribute('aria-expanded', 'true');
}

function closePropertyPanel() {
  const panel = document.getElementById('property-panel');
  if (!panel) return;
  panel.classList.remove('open');
  panel.setAttribute('aria-hidden', 'true');
  document.getElementById('property-scrim')?.classList.remove('open');
  document.getElementById('property-btn')?.setAttribute('aria-expanded', 'false');
}

function setupHomeNav() {
  document.getElementById('property-btn')?.addEventListener('click', () => {
    if (isPropertyPanelOpen()) closePropertyPanel();
    else openPropertyPanel();
  });
  setupHomeCollapse();
  setupRowSwipe();
  setupStatusSheet();
  document.getElementById('property-scrim')?.addEventListener('click', closePropertyPanel);
  document.getElementById('property-panel-handle')?.addEventListener('click', closePropertyPanel);
  document.getElementById('more-scrim')?.addEventListener('click', closeMainMenu);

  // Status chips drive the (hidden) status select so the existing filter code keeps working.
  document.querySelectorAll('#status-chips .home-chip[data-status]').forEach(chip => {
    chip.addEventListener('click', () => {
      const select = document.getElementById('status-filter');
      select.value = chip.dataset.status;
      handleStatusFilterChange();
    });
  });

  document.getElementById('tab-inbox')?.addEventListener('click', () => {
    closeMainMenu();
    if (chatTabActive === 'marketing') switchChatTab('organic');
    else document.getElementById('chat-list')?.scrollTo({ top: 0, behavior: 'smooth' });
  });
  document.getElementById('tab-actionables')?.addEventListener('click', () => {
    closeMainMenu();
    showActionables();
  });
  document.getElementById('tab-dashboard')?.addEventListener('click', () => {
    closeMainMenu();
    showDashboard();
  });

  // Keep the dimmed background and the "More" tab highlight in step with the menu,
  // whichever code path opens or closes it.
  const menu = document.getElementById('main-dropdown-menu');
  if (menu) {
    new MutationObserver(syncHomeTabs).observe(menu, { attributes: true, attributeFilter: ['class'] });
    syncHomeTabs();
  }
}

// The Dashboard and Actionables screens carry their own copy of the bottom nav so the four
// tabs behave like one tab bar: Inbox/More return to the list, the other two swap screens.
function setupSharedTabs() {
  document.querySelectorAll('.home-nav-copy .home-tab').forEach(tab => {
    tab.addEventListener('click', () => {
      const target = tab.dataset.tab;
      const onDashboard = document.getElementById('view-dashboard')?.classList.contains('active');
      const onActionables = document.getElementById('view-actionables')?.classList.contains('active');
      if (target === 'dashboard') { if (!onDashboard) showDashboard(); return; }
      if (target === 'actionables') { if (!onActionables) showActionables(); return; }
      if (onDashboard) goToListFromDashboard();
      if (onActionables) goToListFromActionables();
      if (target === 'inbox') {
        if (chatTabActive === 'marketing') switchChatTab('organic');
      } else if (target === 'more') {
        document.getElementById('main-dropdown-menu')?.classList.remove('hidden');
        document.getElementById('main-menu-btn')?.setAttribute('aria-expanded', 'true');
      }
    });
  });
}

// ── Swipe actions on chat rows (touch): right = call, left = set status ──
function setupRowSwipe() {
  const list = document.getElementById('chat-list');
  if (!list) return;
  const THRESHOLD = 84;
  const MAX = 132;
  let item = null, row = null, startX = 0, startY = 0, dx = 0, axis = '';

  const reset = (animate = true) => {
    if (!row) return;
    row.style.transition = animate ? 'transform 0.2s ease' : 'none';
    row.style.transform = '';
    const done = item;
    if (done) {
      done.classList.remove('armed-call', 'armed-status');
      // keep the action colour visible while the row slides back
      setTimeout(() => done.classList.remove('swiping'), animate ? 220 : 0);
    }
    item = row = null;
    axis = '';
    dx = 0;
  };

  list.addEventListener('touchstart', (e) => {
    if (e.touches.length !== 1) return;
    const target = e.target.closest('.swipe-item');
    if (!target) return;
    item = target;
    row = target.querySelector('.home-row');
    startX = e.touches[0].clientX;
    startY = e.touches[0].clientY;
    dx = 0;
    axis = '';
    if (row) row.style.transition = 'none';
  }, { passive: true });

  list.addEventListener('touchmove', (e) => {
    if (!item || !row) return;
    const t = e.touches[0];
    const mx = t.clientX - startX;
    const my = t.clientY - startY;
    if (!axis) {
      if (Math.abs(mx) < 8 && Math.abs(my) < 8) return;
      axis = Math.abs(mx) > Math.abs(my) * 1.2 ? 'x' : 'y';
      if (axis === 'y') { reset(false); return; }
      item.classList.add('swiping');
    }
    if (axis !== 'x') return;
    e.preventDefault();
    // Resistance past the maximum so the row never leaves the screen.
    dx = Math.max(-MAX, Math.min(MAX, mx));
    row.style.transform = `translateX(${dx}px)`;
    item.classList.toggle('armed-call', dx >= THRESHOLD);
    item.classList.toggle('armed-status', dx <= -THRESHOLD);
    item.dataset.dir = dx > 0 ? 'right' : dx < 0 ? 'left' : '';
  }, { passive: false });

  const finish = () => {
    if (!item || !row) return;
    const session = item.dataset.session;
    const fired = axis === 'x' && Math.abs(dx) >= THRESHOLD ? (dx > 0 ? 'call' : 'status') : '';
    if (axis === 'x') swipeSuppressClickUntil = Date.now() + 400;
    reset(true);
    if (fired === 'call') dialChat(session);
    else if (fired === 'status') openStatusSheet(session);
  };
  list.addEventListener('touchend', finish);
  list.addEventListener('touchcancel', () => reset(true));
}

// Bottom sheet for picking a lead status without opening the chat.
let statusSheetSession = null;

function isStatusSheetOpen() {
  return document.getElementById('status-sheet')?.classList.contains('open');
}

function openStatusSheet(sessionId) {
  const chat = chats.find(c => c.session_id === sessionId);
  if (!chat) return;
  statusSheetSession = sessionId;
  const current = chat.lead_status || '';
  document.getElementById('status-sheet-sub').textContent = getGuestName(chat) || formatPhoneDisplay(getDisplayName(chat));
  document.querySelectorAll('#status-sheet-options .lead-opt').forEach(btn => {
    const on = btn.dataset.status === current;
    btn.classList.toggle('on', on);
    btn.setAttribute('aria-pressed', on ? 'true' : 'false');
  });
  const sheet = document.getElementById('status-sheet');
  sheet.classList.add('open');
  sheet.setAttribute('aria-hidden', 'false');
  document.getElementById('status-sheet-scrim')?.classList.add('open');
}

function closeStatusSheet() {
  const sheet = document.getElementById('status-sheet');
  sheet?.classList.remove('open');
  sheet?.setAttribute('aria-hidden', 'true');
  document.getElementById('status-sheet-scrim')?.classList.remove('open');
}

function setupStatusSheet() {
  document.getElementById('status-sheet-scrim')?.addEventListener('click', closeStatusSheet);
  document.getElementById('status-sheet-handle')?.addEventListener('click', closeStatusSheet);
  document.querySelectorAll('#status-sheet-options .lead-opt').forEach(btn => {
    btn.addEventListener('click', async () => {
      const session = statusSheetSession;
      const status = btn.dataset.status;
      closeStatusSheet();
      if (!session || !status) return;
      const chat = chats.find(c => c.session_id === session);
      if (chat && (chat.lead_status || '') === status) return;
      await submitLeadStatus(status, session);
    });
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && isStatusSheetOpen()) closeStatusSheet();
  });
}

// Highlights Inbox or More (More is "on" while its menu is open or while campaign chats are shown).
function syncHomeTabs() {
  const menu = document.getElementById('main-dropdown-menu');
  const open = !!menu && !menu.classList.contains('hidden');
  const campaigns = chatTabActive === 'marketing';
  document.getElementById('more-scrim')?.classList.toggle('open', open);
  document.getElementById('main-menu-btn')?.classList.toggle('on', open || campaigns);
  document.getElementById('tab-inbox')?.classList.toggle('on', !open && !campaigns);
  document.getElementById('campaign-bar')?.classList.toggle('hidden', !campaigns);
}

// Scrolling down the chat list slides the property header and search away so the filter
// chips stay pinned at the top; scrolling back up slides them in again.
function setupHomeCollapse() {
  const view = document.getElementById('view-list');
  const list = document.getElementById('chat-list');
  const head = document.getElementById('home-collapse');
  if (!view || !list || !head) return;

  const SETTLE_MS = 260; // ignore the scroll events caused by the slide itself
  let lastY = list.scrollTop;
  let settleUntil = 0;
  let ticking = false;

  const setCollapsed = (collapsed) => {
    if (view.classList.contains('home-collapsed') === collapsed) return;
    if (collapsed) view.style.setProperty('--home-collapse-h', `${head.offsetHeight}px`);
    view.classList.toggle('home-collapsed', collapsed);
    settleUntil = performance.now() + SETTLE_MS;
  };

  const update = () => {
    ticking = false;
    const y = Math.max(0, list.scrollTop);
    const dy = y - lastY;
    lastY = y;

    if (window.innerWidth >= 768) { setCollapsed(false); return; } // two-pane desktop: always visible
    if (performance.now() < settleUntil) return;

    const collapsed = view.classList.contains('home-collapsed');
    if (y <= 4) { setCollapsed(false); return; }
    if (!collapsed && dy > 8 && y > 48) {
      // Only collapse when the list is long enough to keep scrolling after it grows.
      const room = list.scrollHeight - list.clientHeight;
      if (room > head.offsetHeight + 120) setCollapsed(true);
    } else if (collapsed && dy < -8) {
      setCollapsed(false);
    }
  };

  list.addEventListener('scroll', () => {
    if (ticking) return;
    ticking = true;
    requestAnimationFrame(update);
  }, { passive: true });
  window.addEventListener('resize', () => {
    if (window.innerWidth >= 768) setCollapsed(false);
  });
}

function updateHomeBadges(scopeChats) {
  const actionableCount = getActionableChats(chats).length;
  document.querySelectorAll('.js-actionables-badge').forEach(badge => {
    badge.textContent = actionableCount > 99 ? '99+' : String(actionableCount);
    badge.classList.toggle('hidden', actionableCount === 0);
  });

  const active = document.getElementById('status-filter')?.value || '';
  const labels = {
    '': 'All', in_progress: 'In progress', interested: 'Interested', qualified: 'Qualified', confirmed: 'Confirmed', junk: 'Junk',
  };
  document.querySelectorAll('#status-chips .home-chip[data-status]').forEach(chip => {
    const status = chip.dataset.status;
    const count = status === '' ? scopeChats.length : scopeChats.filter(c => c.lead_status === status).length;
    const dot = chip.querySelector('.home-chip-dot');
    chip.textContent = '';
    if (dot) chip.appendChild(dot);
    chip.appendChild(document.createTextNode(`${labels[status]} ${count}`));
    const on = status === active;
    chip.classList.toggle('on', on);
    chip.setAttribute('aria-pressed', on ? 'true' : 'false');
  });
  const countEl = document.getElementById('campaign-bar-count');
  if (countEl) countEl.textContent = `· ${scopeChats.length}`;
  syncHomeTabs();
}

// ── CREATE BUSINESS LOGIN (super admin) ────────────────────────────
function showCreateAdminModal() {
  if (!currentBizId) { toast('Pick a business first'); return; }
  document.getElementById('create-admin-biz').textContent = bizNames[currentBizId] || currentBizId;
  document.getElementById('new-admin-username').value = '';
  document.getElementById('new-admin-password').value = '';
  document.getElementById('create-admin-msg').classList.add('hidden');
  const modal = document.getElementById('create-admin-modal');
  modal.classList.remove('hidden');
  modal.setAttribute('aria-hidden', 'false');
  document.getElementById('new-admin-username').focus();
}

function hideCreateAdminModal() {
  const modal = document.getElementById('create-admin-modal');
  modal.classList.add('hidden');
  modal.setAttribute('aria-hidden', 'true');
  document.getElementById('new-admin-password').value = '';
}

async function submitCreateAdmin() {
  const msg = document.getElementById('create-admin-msg');
  const username = document.getElementById('new-admin-username').value.trim();
  const password = document.getElementById('new-admin-password').value;
  msg.classList.add('hidden');
  try {
    const res = await fetch(`/admin/businesses/${encodeURIComponent(currentBizId)}/admins`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ username, password }) });
    if (res.ok) {
      hideCreateAdminModal();
      toast(`Login "${username}" created for ${bizNames[currentBizId] || currentBizId}`);
      return;
    }
    const err = await res.json().catch(() => ({}));
    msg.textContent = typeof err.detail === 'string' ? err.detail : 'Could not create the login.';
  } catch {
    msg.textContent = 'Could not reach the server.';
  }
  msg.classList.remove('hidden');
}

async function maybeInitMasterAdmin(username = '') {
  // Only the super admin may list businesses; everyone else gets 403 and has one fixed business.
  try {
    const res = await fetch('/admin/businesses');
    if (res.ok) {
      isMasterAdmin = true;
      localStorage.setItem('is_master_admin', 'true');
      const businesses = await res.json();
      const select = document.getElementById('property-select');
      const clonedSelect = select.cloneNode(false);
      select.parentNode.replaceChild(clonedSelect, select);
      businesses.forEach(b => { bizNames[b.id] = b.name; });
      clonedSelect.innerHTML = businesses.map(b => `<option value="${escapeHtml(b.id)}">${escapeHtml(b.name)}</option>`).join('');
      clonedSelect.classList.remove('hidden');
      if (!currentBizId || !businesses.find(b => b.id === currentBizId)) {
        currentBizId = businesses[0]?.id || '';
      }
      clonedSelect.value = currentBizId;
      localStorage.setItem('current_biz_id', currentBizId);
      clonedSelect.addEventListener('change', (e) => {
        currentBizId = e.target.value;
        localStorage.setItem('current_biz_id', currentBizId);
        activeSessionId = null;
        chats = [];
        document.getElementById('messages-container').innerHTML = '';
        updateAdminHeaderTitle();
        fetchChats(true);
        syncNotificationStatus();
      });
      updateAdminHeaderTitle();
      document.getElementById('create-admin-btn')?.classList.remove('hidden');
      return true;
    }
  } catch (e) {
    console.warn('Not super admin', e);
  }

  isMasterAdmin = false;
  localStorage.removeItem('is_master_admin');
  document.getElementById('create-admin-btn')?.classList.add('hidden');
  document.getElementById('property-select').classList.add('hidden');
  updateAdminHeaderTitle();
  return false;
}

// ── SOURCE CONFIG ──────────────────────────────────────────────────
function getDisplayName(chat) {
  const { channelPart } = parseSessionId(chat.session_id);
  if (channelPart.startsWith('wa_')) return '+' + channelPart.replace('wa_', '');
  if (channelPart.startsWith('web_')) return 'Web #' + channelPart.replace('web_', '').substring(0, 8);
  if (channelPart.startsWith('ig_')) return '@' + channelPart.replace('ig_', '');
  // Legacy bare phone number (old format)
  if (/^\d{10,}$/.test(channelPart)) return '+' + channelPart;
  return channelPart.substring(0, 10);
}

function getGuestName(chat) {
  return (chat && chat.guest_name) ? String(chat.guest_name).trim() : '';
}

function getCampaignName(chat) {
  return (chat && chat.campaign_name) ? String(chat.campaign_name).trim() : '';
}

function getCampaignTemplate(chat) {
  return (chat && chat.campaign_template) ? String(chat.campaign_template).trim() : '';
}

function getOrigin(chat) {
  return (chat && chat.origin) ? String(chat.origin).trim() : '';
}

function getCampaignBadge(chat) {
  const campaignName = getCampaignName(chat);
  if (!campaignName) return '';
  return `<span class="campaign-badge" title="Campaign lead">${escapeHtml(campaignName)}</span>`;
}

function getSource(chat) {
  // If source field is present and valid, use it
  if (chat.source && SOURCES[chat.source]) return SOURCES[chat.source];
  const { channelPart } = parseSessionId(chat.session_id);
  // Infer from session_id prefix for legacy entries
  if (channelPart.startsWith('wa_') || /^\d{10,}$/.test(channelPart)) return SOURCES.whatsapp;
  if (channelPart.startsWith('web_')) return SOURCES.web;
  if (channelPart.startsWith('ig_')) return SOURCES.instagram;
  return SOURCES.unknown;
}

const SOURCES = {
  whatsapp: { icon: '📱', label: 'WhatsApp', color: '#0B5F55', bg: '#e8f5e9' },
  web: { icon: '🌐', label: 'Website', color: '#1565C0', bg: '#e3f2fd' },
  instagram: { icon: '📸', label: 'Instagram', color: '#C13584', bg: '#fce4ec' },
  unknown: { icon: '❓', label: 'Other', color: '#757575', bg: '#f5f5f5' },
};

function getNotificationHotelScope() {
  if (isMasterAdmin) return currentBizId || '';
  return adminUsername || '';
}

function isIOSDevice() {
  const ua = navigator.userAgent || '';
  return /iPad|iPhone|iPod/.test(ua);
}

function closeMainMenu() {
  const mainMenu = document.getElementById('main-dropdown-menu');
  if (mainMenu) mainMenu.classList.add('hidden');
  document.getElementById('main-menu-btn')?.setAttribute('aria-expanded', 'false');
}

function urlBase64ToUint8Array(base64String) {
  const padding = '='.repeat((4 - base64String.length % 4) % 4);
  const base64 = (base64String + padding).replace(/-/g, '+').replace(/_/g, '/');
  const rawData = atob(base64);
  return Uint8Array.from([...rawData].map(char => char.charCodeAt(0)));
}

function capturePendingNotificationRoute() {
  const params = new URLSearchParams(window.location.search);
  // `?chat=<session id>` is the link in a business's lead sheet; the business is the part before the colon
  const chat = params.get('chat') || '';
  const hotelId = params.get('notif_hotel_id') || chat.split(':')[0] || '';
  const sessionId = params.get('notif_session_id') || chat;
  const eventType = params.get('notif_event_type') || '';
  if (!hotelId && !sessionId) return;
  pendingNotificationRoute = { hotelId, sessionId, eventType };
  const cleanUrl = `${window.location.pathname}${window.location.hash || ''}`;
  window.history.replaceState({}, '', cleanUrl);
}

function maybeApplyPendingNotificationRoute(latestChats = chats) {
  if (!pendingNotificationRoute) return;
  const targetHotel = pendingNotificationRoute.hotelId || '';
  const targetSession = pendingNotificationRoute.sessionId || '';

  if (isMasterAdmin && targetHotel && currentBizId !== targetHotel) {
    currentBizId = targetHotel;
    localStorage.setItem('current_biz_id', currentBizId);
    const select = document.getElementById('property-select');
    if (select) select.value = currentBizId;
    fetchChats(true);
    return;
  }

  if (targetSession && latestChats.some(chat => chat.session_id === targetSession)) {
    openChat(targetSession);
    pendingNotificationRoute = null;
    return;
  }

  if (!targetSession) {
    pendingNotificationRoute = null;
  }
}

function setNotificationsMenuLabel(label) {
  // label looks like "Notifications: ON" / "Notifications: OFF" / "Notifications: Blocked" ...
  const state = String(label || '').split(':')[1]?.trim() || '';
  const el = document.getElementById('notifications-menu-label');
  if (el) el.textContent = 'Notifications';
  const isOn = state.toUpperCase() === 'ON';
  const stateEl = document.getElementById('notifications-state');
  if (stateEl) {
    stateEl.textContent = isOn ? 'On' : (state.toUpperCase() === 'OFF' ? 'Off' : state);
    stateEl.classList.toggle('off', !isOn);
  }
  document.getElementById('notifications-switch')?.classList.toggle('on', isOn);
  document.getElementById('notifications-toggle-btn')?.setAttribute('aria-checked', isOn ? 'true' : 'false');
}

function renderNotificationMenuState(permission = 'default', subscribed = false) {
  if (NOTIFICATION_UNSUPPORTED) {
    setNotificationsMenuLabel('Notifications: Unsupported');
    return;
  }
  if (permission === 'unavailable') {
    setNotificationsMenuLabel('Notifications: Setup Needed');
    return;
  }
  if (permission === 'denied') {
    setNotificationsMenuLabel('Notifications: Blocked');
    return;
  }
  setNotificationsMenuLabel(subscribed ? 'Notifications: ON' : 'Notifications: OFF');
}

function showNotificationsHelpModal() {
  const modal = document.getElementById('notifications-help-modal');
  if (!modal) return;
  const iosHint = document.getElementById('ios-install-hint');
  if (iosHint) iosHint.classList.toggle('hidden', !isIOSDevice());
  modal.classList.remove('hidden');
  modal.setAttribute('aria-hidden', 'false');
}

function hideNotificationsHelpModal() {
  const modal = document.getElementById('notifications-help-modal');
  if (!modal) return;
  modal.classList.add('hidden');
  modal.setAttribute('aria-hidden', 'true');
}

// ── 24-HOUR WINDOW ─────────────────────────────────────────────────
// Nothing is checked up front. The lead sends first; only when Meta rejects the
// send (WHATSAPP_24H_WINDOW_CLOSED) do we show the banner and lock the composer.
const failedSends = {}; // session_id -> { text, at }

function getFailedSend(sessionId = activeSessionId) {
  const failed = failedSends[sessionId];
  if (!failed) return null;
  // The window reopens once the lead messages again after the failed send.
  const reopened = (activeHistory || []).some(m => {
    if (m.role !== 'user' || !m.created_at) return false;
    const d = parseMessageTimestamp(m.created_at);
    return !!d && d.getTime() > failed.at;
  });
  if (reopened) {
    delete failedSends[sessionId];
    return null;
  }
  return failed;
}

function applyWindowClosedState() {
  const failed = activeSessionId ? getFailedSend(activeSessionId) : null;
  document.getElementById('wa-window-banner')?.classList.toggle('hidden', !failed);
  document.querySelector('#view-chat .input-bar-container')?.classList.toggle('window-closed', !!failed);
}

async function ensureServiceWorkerRegistration() {
  if (NOTIFICATION_UNSUPPORTED) return null;
  if (!swRegistration) {
    swRegistration = await navigator.serviceWorker.register('/admin/sw.js');
  }
  await navigator.serviceWorker.ready;
  return swRegistration;
}

async function fetchVapidPublicKey() {
  const res = await fetch('/admin/notifications/vapid-public-key');
  if (!res.ok) throw new Error('VAPID public key is not configured on the server');
  const data = await res.json();
  if (!data.public_key) throw new Error('Invalid VAPID key response');
  return data.public_key;
}

async function getExistingPushSubscription() {
  if (NOTIFICATION_UNSUPPORTED) return null;
  const reg = await ensureServiceWorkerRegistration();
  if (!reg) return null;
  return reg.pushManager.getSubscription();
}

async function registerSubscriptionOnServer(subscription, permissionState = 'granted') {
  const hotelId = getNotificationHotelScope();
  if (!hotelId || !adminUsername) throw new Error('Admin auth missing');
  const res = await fetch('/admin/notifications/subscribe', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      admin_username: adminUsername,
      hotel_id: hotelId,
      subscription,
      permission_state: permissionState,
      enabled: true,
    }),
  });
  if (!res.ok) {
    let detail = '';
    try {
      const data = await res.json();
      detail = data?.detail || '';
    } catch {
      detail = await res.text();
    }
    throw new Error(`Failed to register notification subscription (${res.status})${detail ? `: ${detail}` : ''}`);
  }
}

async function disableSubscriptionOnServer(endpoint = '') {
  const hotelId = getNotificationHotelScope();
  if (!hotelId || !adminUsername) throw new Error('Admin auth missing');
  const res = await fetch('/admin/notifications/unsubscribe', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      admin_username: adminUsername,
      hotel_id: hotelId,
      endpoint: endpoint || undefined,
    }),
  });
  if (!res.ok) {
    let detail = '';
    try {
      const data = await res.json();
      detail = data?.detail || '';
    } catch {
      detail = await res.text();
    }
    throw new Error(`Failed to disable notifications (${res.status})${detail ? `: ${detail}` : ''}`);
  }
}

async function subscribeDeviceForPush() {
  const reg = await ensureServiceWorkerRegistration();
  const vapidPublicKey = await fetchVapidPublicKey();
  let subscription = await reg.pushManager.getSubscription();
  if (!subscription) {
    subscription = await reg.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: urlBase64ToUint8Array(vapidPublicKey),
    });
  }
  await registerSubscriptionOnServer(subscription.toJSON(), Notification.permission || 'default');
  localStorage.setItem(NOTIFICATION_STORAGE_KEY, 'true');
  await syncNotificationStatus();
}

async function unsubscribeDeviceFromPush() {
  const subscription = await getExistingPushSubscription();
  const endpoint = subscription?.endpoint || '';
  await disableSubscriptionOnServer(endpoint);
  if (subscription) await subscription.unsubscribe();
  localStorage.setItem(NOTIFICATION_STORAGE_KEY, 'false');
  await syncNotificationStatus();
}

async function fetchNotificationStatus(endpoint = '') {
  const hotelId = getNotificationHotelScope();
  if (!adminUsername || !hotelId) return null;

  const url = new URL('/admin/notifications/status', window.location.origin);
  url.searchParams.set('admin_username', adminUsername);
  url.searchParams.set('hotel_id', hotelId);
  if (endpoint) url.searchParams.set('endpoint', endpoint);

  const res = await fetch(url.toString());
  if (!res.ok) return null;
  return res.json();
}

async function syncNotificationStatus() {
  try {
    if (NOTIFICATION_UNSUPPORTED) {
      renderNotificationMenuState('default', false);
      return;
    }
    const permission = Notification.permission || 'default';
    const subscription = await getExistingPushSubscription();
    const endpoint = subscription?.endpoint || '';
    const hotelId = getNotificationHotelScope();

    if (!adminUsername || !hotelId) {
      const cachedEnabled = localStorage.getItem(NOTIFICATION_STORAGE_KEY) === 'true';
      renderNotificationMenuState(permission, permission === 'granted' && !!subscription && cachedEnabled);
      return;
    }

    const data = await fetchNotificationStatus(endpoint);
    if (!data) {
      const cachedEnabled = localStorage.getItem(NOTIFICATION_STORAGE_KEY) === 'true';
      renderNotificationMenuState(permission, permission === 'granted' && !!subscription && cachedEnabled);
      return;
    }
    if (data.status === 'unconfigured') {
      localStorage.setItem(NOTIFICATION_STORAGE_KEY, 'false');
      renderNotificationMenuState('unavailable', false);
      return;
    }
    const subscribed = permission === 'granted' && !!subscription && !!data.enabled;
    localStorage.setItem(NOTIFICATION_STORAGE_KEY, subscribed ? 'true' : 'false');
    renderNotificationMenuState(permission, subscribed);
  } catch {
    const permission = Notification.permission || 'default';
    const cachedEnabled = localStorage.getItem(NOTIFICATION_STORAGE_KEY) === 'true';
    let subscription = null;
    try {
      subscription = await getExistingPushSubscription();
    } catch {
      subscription = null;
    }
    renderNotificationMenuState(permission, permission === 'granted' && !!subscription && cachedEnabled);
    return;    
  }
}

async function handleNotificationsToggleClick() {
  closeMainMenu();
  if (NOTIFICATION_UNSUPPORTED) {
    toast('This browser/device does not support push notifications.');
    return;
  }
  if (!adminUsername) {
    toast('Login first to manage notifications');
    return;
  }

  const existingSubscription = await getExistingPushSubscription();
  const status = await fetchNotificationStatus(existingSubscription?.endpoint || '');
  if (status?.status === 'unconfigured') {
    localStorage.setItem(NOTIFICATION_STORAGE_KEY, 'false');
    renderNotificationMenuState('unavailable', false);
    toast(status.detail || 'Notifications are not fully configured on the server');
    return;
  }

  const permission = Notification.permission || 'default';
  if (permission === 'denied') {
    showNotificationsHelpModal();
    return;
  }

  if (permission === 'default') {
    const result = await Notification.requestPermission();
    if (result === 'denied') {
      renderNotificationMenuState('denied', false);
      showNotificationsHelpModal();
      return;
    }
    if (result !== 'granted') {
      renderNotificationMenuState(result, false);
      return;
    }
  }

  try {
    const enabled = localStorage.getItem(NOTIFICATION_STORAGE_KEY) === 'true';
    if (enabled) {
      await unsubscribeDeviceFromPush();
      toast('Notifications disabled');
    } else {
      await subscribeDeviceForPush();
      toast('Notifications enabled');
    }
  } catch (err) {
    toast(err.message || 'Failed to update notifications');
  }
}

// ── INIT ───────────────────────────────────────────────────────────
const AVATAR_GRADIENTS = [
  ['#00a884', '#0f9d58'],
  ['#1d4ed8', '#0891b2'],
  ['#7c3aed', '#c026d3'],
  ['#dc2626', '#ea580c'],
  ['#0f766e', '#2563eb'],
  ['#4338ca', '#a21caf'],
  ['#be123c', '#7c2d12'],
  ['#166534', '#0284c7'],
];

function hashString(input) {
  let hash = 0;
  const text = String(input || '');
  for (let i = 0; i < text.length; i += 1) {
    hash = (hash * 31 + text.charCodeAt(i)) >>> 0;
  }
  return hash;
}

function getAvatarLabel(chat) {
  const src = getSource(chat);
  const { channelPart } = parseSessionId(chat.session_id);
  if (src.label === 'WhatsApp') {
    const phoneDigits = channelPart.replace(/^wa_/, '').replace(/\D/g, '');
    return phoneDigits.length >= 2 ? phoneDigits.slice(-2) : 'WA';
  }
  if (src.label === 'Website') return 'WB';
  if (src.label === 'Instagram') return 'IG';
  return 'NA';
}

function getAvatarStyle(chat) {
  const seed = `${chat.session_id || ''}:${chat.source || ''}`;
  const idx = hashString(seed) % AVATAR_GRADIENTS.length;
  const [start, end] = AVATAR_GRADIENTS[idx];
  return {
    label: getAvatarLabel(chat),
    background: `linear-gradient(135deg, ${start}, ${end})`,
  };
}

async function init() {
  hideToastImmediately();
  capturePendingNotificationRoute();
  createIcons({ icons: { RefreshCw: RefreshIcon, LogOut, Search, ArrowLeft, ArrowRight, Send, Reply, X, Image, MoreVertical: MoreVertical, Copy: Copy, Send: Send, Menu, LayoutDashboard, Phone, Bell, BellRing, Edit3, Activity, ChevronDown, ChevronUp, Megaphone, Download, SlidersHorizontal } });
  registerServiceWorker();

  // Event listeners
  document.getElementById('login-btn').addEventListener('click', handleLogin);
  document.getElementById('admin-password').addEventListener('keypress', e => {
    if (e.key === 'Enter') handleLogin();
  });
  document.getElementById('admin-username').addEventListener('keypress', e => {
    if (e.key === 'Enter') document.getElementById('admin-password').focus();
  });
  document.getElementById('logout-btn')?.addEventListener('click', handleLogout);
  document.getElementById('create-admin-btn')?.addEventListener('click', () => {
    document.getElementById('main-dropdown-menu').classList.add('hidden');
    document.getElementById('main-menu-btn').setAttribute('aria-expanded', 'false');
    showCreateAdminModal();
  });
  document.getElementById('create-admin-cancel-btn')?.addEventListener('click', hideCreateAdminModal);
  document.getElementById('create-admin-submit-btn')?.addEventListener('click', submitCreateAdmin);
  document.getElementById('refresh-chats-btn').addEventListener('click', handleManualRefresh);

  // Main menu & Dashboard
  document.getElementById('main-menu-btn')?.addEventListener('click', () => {
    const mainMenu = document.getElementById('main-dropdown-menu');
    const isOpening = mainMenu.classList.contains('hidden');
    mainMenu.classList.toggle('hidden');
    document.getElementById('main-menu-btn').setAttribute('aria-expanded', isOpening ? 'true' : 'false');
  });
  document.getElementById('nav-actionables-btn')?.addEventListener('click', () => {
    document.getElementById('main-dropdown-menu').classList.add('hidden');
    document.getElementById('main-menu-btn').setAttribute('aria-expanded', 'false');
    showActionables();
  });
  document.getElementById('nav-dashboard-btn')?.addEventListener('click', () => {
    document.getElementById('main-dropdown-menu').classList.add('hidden');
    document.getElementById('main-menu-btn').setAttribute('aria-expanded', 'false');
    showDashboard();
  });
  document.getElementById('notifications-toggle-btn')?.addEventListener('click', async () => {
    await handleNotificationsToggleClick();
  });
  document.getElementById('dash-back-btn')?.addEventListener('click', () => {
    goToListFromDashboard();
  });
  document.getElementById('actionables-back-btn')?.addEventListener('click', () => {
    goToListFromActionables();
  });
  setupHomeNav();
  setupSharedTabs();
  document.getElementById('back-btn').addEventListener('click', goToList);
  document.getElementById('send-btn').addEventListener('click', sendMessage);
  const msgInput = document.getElementById('msg-input');
  msgInput.addEventListener('keydown', e => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  });
  msgInput.addEventListener('input', resizeMessageInput);
  document.getElementById('ai-toggle').addEventListener('change', toggleAI);
  document.getElementById('chat-search').addEventListener('input', filterChats);
  document.getElementById('status-filter').addEventListener('change', handleStatusFilterChange);
  document.getElementById('date-range-select')?.addEventListener('change', handleDateRangeChange);
  document.getElementById('lead-status-select').addEventListener('change', updateLeadStatus);
  document.getElementById('sales-outcome-select')?.addEventListener('change', updateSalesOutcome);
  document.querySelectorAll('.kpi-action').forEach(card => {
    card.addEventListener('click', () => applyKpiFilter(card.dataset.status || ''));
  });
  
  // Menu Listeners
  document.getElementById('menu-toggle-btn').addEventListener('click', toggleOverflowMenu);
  document.getElementById('copy-summary-btn').addEventListener('click', copyLeadSummary);
  document.getElementById('turn-trace-btn').addEventListener('click', openTurnTrace);
  document.getElementById('turn-trace-export-btn').addEventListener('click', exportTurnTrace);
  document.getElementById('turn-trace-refresh-btn').addEventListener('click', refreshTurnTrace);
  document.getElementById('turn-trace-close-btn').addEventListener('click', closeTurnTrace);
  document.getElementById('copy-phone-btn').addEventListener('click', copyPhoneNumber);
  document.getElementById('msg-whatsapp-btn').addEventListener('click', messageOnWhatsApp);
  document.getElementById('call-lead-btn').addEventListener('click', callLead);
  document.getElementById('update-remark-btn').addEventListener('click', () => openLeadPanel(true));
  document.getElementById('call-header-btn')?.addEventListener('click', callLead);
  setupLeadPanel();
  setupJumpToLatest();
  document.getElementById('notifications-help-close-btn')?.addEventListener('click', hideNotificationsHelpModal);
  document.getElementById('wa-banner-msg-btn')?.addEventListener('click', messageOnWhatsApp);
  document.getElementById('wa-banner-call-btn')?.addEventListener('click', callLead);
  
  // Close menu on click outside
  document.addEventListener('click', e => {
    const menu = document.getElementById('chat-overflow-menu');
    const btn = document.getElementById('menu-toggle-btn');
    if (!menu.classList.contains('hidden') && !menu.contains(e.target) && !btn.contains(e.target)) {
      menu.classList.add('hidden');
    }

    const mainMenu = document.getElementById('main-dropdown-menu');
    const mainBtn = document.getElementById('main-menu-btn');
    if (mainMenu && mainBtn && !mainMenu.classList.contains('hidden') && !mainMenu.contains(e.target) && !mainBtn.contains(e.target)) {
      mainMenu.classList.add('hidden');
      mainBtn.setAttribute('aria-expanded', 'false');
    }

    const modal = document.getElementById('notifications-help-modal');
    if (modal && !modal.classList.contains('hidden') && e.target === modal) {
      hideNotificationsHelpModal();
    }
    const traceModal = document.getElementById('turn-trace-modal');
    if (traceModal && !traceModal.classList.contains('hidden') && e.target === traceModal) {
      closeTurnTrace();
    }
  });

  document.addEventListener('keydown', e => {
    if (e.key !== 'Escape') return;
    const chatMenu = document.getElementById('chat-overflow-menu');
    const mainMenu = document.getElementById('main-dropdown-menu');
    const notifModal = document.getElementById('notifications-help-modal');
    if (isLeadPanelOpen()) closeLeadPanel();
    if (isPropertyPanelOpen()) closePropertyPanel();
    if (chatMenu && !chatMenu.classList.contains('hidden')) chatMenu.classList.add('hidden');
    if (mainMenu && !mainMenu.classList.contains('hidden')) {
      mainMenu.classList.add('hidden');
      document.getElementById('main-menu-btn')?.setAttribute('aria-expanded', 'false');
    }
    if (notifModal && !notifModal.classList.contains('hidden')) {
      hideNotificationsHelpModal();
    }
    const traceModal = document.getElementById('turn-trace-modal');
    if (traceModal && !traceModal.classList.contains('hidden')) closeTurnTrace();
  });

  // Image Upload Listeners
  const imageInput = document.getElementById('image-input');
  document.getElementById('attach-btn').addEventListener('click', () => imageInput.click());
  imageInput.addEventListener('change', handleImageSelect);
  document.getElementById('image-remove-btn').addEventListener('click', clearImageSelect);

  // Swipe gestures
  setupSwipeBack();
  setupPullToRefresh();
  const chatList = document.getElementById('chat-list');
  if (chatList) {
    chatList.addEventListener('scroll', () => {
      if (chatList.scrollTop + chatList.clientHeight >= chatList.scrollHeight - 50) {
        fetchChats(false, false, true);
      }
    });
  }
  const messagesContainer = document.getElementById('messages-container');
  if (messagesContainer) {
    messagesContainer.addEventListener('scroll', () => {
      if (messagesContainer.scrollTop <= 10 && hasMoreHistory && !historyLoading) {
        loadOlderHistory();
      }
    });
  }
  syncDateRangeUI();
  syncNotificationStatus();

  if (window.location.pathname.endsWith('/install')) {
    showPwaInstallPage();
    return;
  }

  if (legacyStoredPassword && adminUsername) {
    try {
      await fetch('/admin/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ admin_username: adminUsername, password: legacyStoredPassword }),
      });
    } catch {}
  }
  if (adminUsername) verifyAndShowDashboard();
}

// ── PWA ────────────────────────────────────────────────────────────
let deferredPrompt = null;

window.addEventListener('beforeinstallprompt', (e) => {
  e.preventDefault();
  deferredPrompt = e;
  
  if (window.location.pathname.endsWith('/install')) {
    renderPwaInstallContent();
  } else {
    injectPwaInstallModal();
    const installModal = document.getElementById('pwa-install-modal');
    if (installModal) {
      installModal.classList.remove('hidden');
      installModal.removeAttribute('aria-hidden');
    }
  }
});

function injectPwaInstallModal() {
  if (document.getElementById('pwa-install-modal')) return;
  
  const modalHtml = `
    <div id="pwa-install-modal" class="modal-backdrop pwa-modal hidden">
      <div class="modal-card pwa-modal-card">
        <div class="pwa-emoji">📱</div>
        <h3 class="pwa-title">Install Vyapo</h3>
        <p class="pwa-text">Set up the admin app on your home screen in one tap to work offline and receive instant lead notifications.</p>

        <div class="pwa-features">
          <div class="pwa-feature"><span class="pwa-feature-icon">⚡</span><span>One tap setup</span></div>
          <div class="pwa-feature"><span class="pwa-feature-icon">📶</span><span>Works offline</span></div>
          <div class="pwa-feature"><span class="pwa-feature-icon">🔔</span><span>Get instant lead notifications</span></div>
        </div>

        <div class="pwa-actions">
          <button id="pwa-install-btn" class="pwa-btn primary">Install Now</button>
          <button id="pwa-dismiss-btn" class="pwa-btn ghost">Not Now</button>
        </div>
      </div>
    </div>
  `;
  document.body.insertAdjacentHTML('beforeend', modalHtml);
  
  document.getElementById('pwa-install-btn').addEventListener('click', async () => {
    if (deferredPrompt) {
      deferredPrompt.prompt();
      const { outcome } = await deferredPrompt.userChoice;
      console.log('[PWA] Install prompt outcome: ' + outcome);
      deferredPrompt = null;
    }
    closeInstallModal();
  });
  
  document.getElementById('pwa-dismiss-btn').addEventListener('click', () => {
    closeInstallModal();
  });
}

function closeInstallModal() {
  const modal = document.getElementById('pwa-install-modal');
  if (modal) {
    modal.classList.add('hidden');
    modal.setAttribute('aria-hidden', 'true');
  }
}

function showPwaInstallPage() {
  const loginScr = document.getElementById('login-screen');
  const appScr = document.getElementById('app-screen');
  if (loginScr) {
    loginScr.classList.remove('active');
    loginScr.classList.add('hidden');
  }
  if (appScr) {
    appScr.classList.remove('active');
    appScr.classList.add('hidden');
  }
  
  let container = document.getElementById('pwa-install-page');
  if (!container) {
    container = document.createElement('div');
    container.id = 'pwa-install-page';
    container.className = 'pwa-page';
    document.body.appendChild(container);
  }
  
  renderPwaInstallContent();
}

function renderPwaInstallContent() {
  const container = document.getElementById('pwa-install-page');
  if (!container) return;
  
  const isStandalone = window.matchMedia('(display-mode: standalone)').matches || window.navigator.standalone;
  if (isStandalone) {
    container.innerHTML = `
      <div class="pwa-card">
        <div class="pwa-emoji big">🎉</div>
        <h2 class="pwa-title lg">Already Installed!</h2>
        <p class="pwa-text">Vyapo Admin is already configured and running on your home screen.</p>
        <button onclick="window.location.href='/admin/'" class="pwa-btn primary">Open Dashboard</button>
      </div>
    `;
    return;
  }

  const isIOS = /iPad|iPhone|iPod/.test(navigator.userAgent) && !window.MSStream;
  
  if (isIOS) {
    container.innerHTML = `
      <div class="pwa-card">
        <div class="pwa-head">
          <div class="pwa-emoji">📱</div>
          <h2 class="pwa-title lg">Install Vyapo on iOS</h2>
          <p class="pwa-text">Follow these simple steps in Safari to add the app to your Home Screen:</p>
        </div>

        <div class="pwa-steps">
          <div class="pwa-step">
            <div class="pwa-step-num">1</div>
            <p>Tap the <b>Share</b> button <span class="pwa-key">⎋</span> at the bottom of Safari.</p>
          </div>
          <div class="pwa-step">
            <div class="pwa-step-num">2</div>
            <p>Scroll down and select <b>Add to Home Screen</b> <span class="pwa-key">⊞</span>.</p>
          </div>
          <div class="pwa-step">
            <div class="pwa-step-num">3</div>
            <p>Tap <b>Add</b> in the top-right corner to complete setup.</p>
          </div>
        </div>

        <button onclick="window.location.href='/admin/'" class="pwa-btn ghost">Or, Continue to Web Version</button>
      </div>
    `;
    return;
  }

  const hasPrompt = !!deferredPrompt;
  container.innerHTML = `
    <div class="pwa-card">
      <div class="pwa-head">
        <div class="pwa-emoji">📱</div>
        <h2 class="pwa-title lg">Install Vyapo</h2>
        <p class="pwa-text">One-tap setup to enable offline support and receive instant lead notifications.</p>
      </div>

      <div class="pwa-features">
          <div class="pwa-feature"><span class="pwa-feature-icon">⚡</span><span>One tap setup</span></div>
          <div class="pwa-feature"><span class="pwa-feature-icon">📶</span><span>Works offline</span></div>
          <div class="pwa-feature"><span class="pwa-feature-icon">🔔</span><span>Get instant lead notifications</span></div>
        </div>

      <div class="pwa-actions">
        ${hasPrompt ? `
          <button id="pwa-page-install-btn" class="pwa-btn primary">Install Now</button>
        ` : `
          <div class="pwa-hint">
            <p>If you don't see an install button, tap your browser's menu button <b>⋮</b> and choose <b>Add to Home Screen</b> / <b>Install App</b>.</p>
          </div>
        `}
        <button onclick="window.location.href='/admin/'" class="pwa-btn ghost">Continue to Web Version</button>
      </div>
    </div>
  `;

  if (hasPrompt) {
    document.getElementById('pwa-page-install-btn').addEventListener('click', async () => {
      if (deferredPrompt) {
        deferredPrompt.prompt();
        const { outcome } = await deferredPrompt.userChoice;
        console.log('[PWA Page] Install prompt outcome: ' + outcome);
        deferredPrompt = null;
      }
      renderPwaInstallContent(); // refresh view
    });
  }
}

function registerServiceWorker() {
  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('/admin/sw.js').then((registration) => {
      swRegistration = registration;
      console.log('[Vyapo] Service Worker registered');
      syncNotificationStatus();
    }).catch(err => console.warn('[Vyapo] SW failed:', err));
  }
}

// ── AUTH ───────────────────────────────────────────────────────────
async function handleLogin() {
  const userInp = document.getElementById('admin-username');
  const passInp = document.getElementById('admin-password');
  
  const user = userInp.value.trim() || adminUsername;
  const pass = passInp.value;
  if (!user || !pass) return;

  userInp.disabled = true;
  passInp.disabled = true;
  document.getElementById('login-btn').textContent = 'Signing in…';

  try {
    const loginRes = await fetch('/admin/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ admin_username: user, password: pass }),
    });
    if (!loginRes.ok) {
      showLoginError(userInp, passInp);
      return;
    }
    await maybeInitMasterAdmin(user);
    const url = isMasterAdmin && currentBizId ? `/admin/chats?biz_id=${currentBizId}` : `/admin/chats`;
    const res = await fetch(url);
    if (res.ok) {
      adminUsername = user;
      localStorage.setItem('admin_username', user);
      document.getElementById('login-error').classList.add('hidden');
      showScreen('app-screen');
      updateAdminHeaderTitle();
      fetchChats();
      startPolling();
      syncNotificationStatus();
    } else {
      showLoginError(userInp, passInp);
    }
  } catch {
    showLoginError(userInp, passInp);
  } finally {
    userInp.disabled = false;
    passInp.disabled = false;
    document.getElementById('login-btn').textContent = 'Login';
  }
}

async function verifyAndShowDashboard() {
  try {
    await maybeInitMasterAdmin(adminUsername);
    const url = isMasterAdmin && currentBizId ? `/admin/chats?biz_id=${currentBizId}` : `/admin/chats`;
    const res = await fetch(url);
    if (res.ok) {
      showScreen('app-screen');
      updateAdminHeaderTitle();
      const data = await res.json();
      chats = data;
      renderChatList();
      maybeApplyPendingNotificationRoute(chats);
      startPolling();
      syncNotificationStatus();
    } else if (res.status === 401 || res.status === 403 || res.status === 404) {
      handleLogout();
    } else {
      // e.g. 500, 429, etc. We don't remove password. Try showing dashboard anyway so it can retry.
      showScreen('app-screen');
      startPolling();
    }
  } catch {
    // Network error. Keep password, show dashboard, let it poll.
    showScreen('app-screen');
    startPolling();
  }
}

async function handleLogout() {
  try { await fetch('/admin/logout', { method: 'POST' }); } catch {}
  localStorage.removeItem('admin_username');
  localStorage.removeItem(NOTIFICATION_STORAGE_KEY);
  location.reload();
}

function showLoginError(userInp, passInp) {
  userInp.classList.add('error');
  passInp.classList.add('error');
  document.getElementById('login-error').classList.remove('hidden');
  setTimeout(() => {
    userInp.classList.remove('error');
    passInp.classList.remove('error');
    document.getElementById('login-error').classList.add('hidden');
  }, 2500);
}

// ── NAVIGATION ────────────────────────────────────────────────────
function showScreen(id) {
  document.querySelectorAll('.screen').forEach(s => {
    s.classList.add('hidden');
  });
  const el = document.getElementById(id);
  el.classList.remove('hidden');
  document.getElementById('app-screen')?.classList.remove('dashboard-open');

  // Always activate the list view when entering the app
  if (id === 'app-screen') {
    const viewList = document.getElementById('view-list');
    const viewChat = document.getElementById('view-chat');
    viewList.classList.add('active');
    viewList.classList.remove('slide-left');
    viewChat.classList.add('slide-right');
    viewChat.classList.remove('active');
    const viewDash = document.getElementById('view-dashboard');
    if (viewDash) {
      viewDash.classList.add('slide-left');
      viewDash.classList.remove('active');
      viewDash.setAttribute('aria-hidden', 'true');
    }
    const viewActionables = document.getElementById('view-actionables');
    if (viewActionables) {
      viewActionables.classList.add('slide-left');
      viewActionables.classList.remove('active');
      viewActionables.setAttribute('aria-hidden', 'true');
    }
    renderNoChatSelected();
  }
}

function getRangeStartDate(rangeKey) {
  const now = new Date();
  const start = new Date(now);
  start.setHours(0, 0, 0, 0);
  if (rangeKey === 'today') return start;
  if (rangeKey === '7d') {
    start.setDate(start.getDate() - 6);
    return start;
  }
  if (rangeKey === '30d') {
    start.setDate(start.getDate() - 29);
    return start;
  }
  if (rangeKey === 'month') {
    start.setDate(1);
    return start;
  }
  start.setDate(start.getDate() - 6);
  return start;
}

function parseChatDate(chat) {
  const rawTs = chat?.last_updated;
  if (!rawTs) return null;
  let tsSafe = String(rawTs).replace(' ', 'T');
  if (!tsSafe.endsWith('Z') && !tsSafe.includes('+')) tsSafe += 'Z';
  const d = new Date(tsSafe);
  return Number.isNaN(d.valueOf()) ? null : d;
}

function getChatsInSelectedRange(inputChats = chats) {
  const start = getRangeStartDate(activeDateRange);
  return (inputChats || []).filter(chat => {
    const d = parseChatDate(chat);
    return d ? d >= start : false;
  });
}

function syncDateRangeUI() {
  const select = document.getElementById('date-range-select');
  if (select) select.value = activeDateRange;
}



function handleStatusFilterChange() {
  if (!suppressStatusFilterListener) {
    activeKpiFilter = null;
  }
  renderChatList();
}

function handleDateRangeChange(e) {
  activeDateRange = e.target.value || '7d';
  localStorage.setItem('admin_date_range', activeDateRange);
  updateDashboardKPIs();
  renderChatList();
}

function showDashboard() {
  const appScreen = document.getElementById('app-screen');
  appScreen?.classList.add('dashboard-open');
  const actionables = document.getElementById('view-actionables');
  if (actionables) {
    actionables.classList.remove('active');
    actionables.classList.add('slide-left');
    actionables.setAttribute('aria-hidden', 'true');
  }
  const dash = document.getElementById('view-dashboard');
  if(dash) {
    dash.classList.remove('slide-left');
    dash.classList.remove('slide-right');
    dash.classList.add('active');
    dash.setAttribute('aria-hidden', 'false');
  }
  syncDateRangeUI();
  updateDashboardKPIs();
}

function goToListFromDashboard() {
  document.getElementById('app-screen')?.classList.remove('dashboard-open');
  const dash = document.getElementById('view-dashboard');
  if(dash) {
    dash.classList.remove('active');
    dash.classList.add('slide-left');
    dash.setAttribute('aria-hidden', 'true');
  }
  document.getElementById('view-list').classList.remove('slide-left');
  document.getElementById('view-list').classList.add('active');
}

function showActionables() {
  const appScreen = document.getElementById('app-screen');
  appScreen?.classList.add('dashboard-open');
  const dash = document.getElementById('view-dashboard');
  if (dash) {
    dash.classList.remove('active');
    dash.classList.add('slide-left');
    dash.setAttribute('aria-hidden', 'true');
  }
  const actionables = document.getElementById('view-actionables');
  if (actionables) {
    actionables.classList.remove('slide-left');
    actionables.classList.remove('slide-right');
    actionables.classList.add('active');
    actionables.setAttribute('aria-hidden', 'false');
  }
  renderActionables();
}

function goToListFromActionables() {
  document.getElementById('app-screen')?.classList.remove('dashboard-open');
  const actionables = document.getElementById('view-actionables');
  if (actionables) {
    actionables.classList.remove('active');
    actionables.classList.add('slide-left');
    actionables.setAttribute('aria-hidden', 'true');
  }
  document.getElementById('view-list').classList.remove('slide-left');
  document.getElementById('view-list').classList.add('active');
}

function switchChatTab(tab) {
  chatTabActive = tab;
  const organicTab = document.getElementById('chat-tab-organic');
  const marketingTab = document.getElementById('chat-tab-marketing');
  
  if (tab === 'marketing') {
    organicTab?.classList.remove('active');
    marketingTab?.classList.add('active');
  } else {
    marketingTab?.classList.remove('active');
    organicTab?.classList.add('active');
  }
  activeSessionId = null;
  chats = [];
  chatsOffset = 0;
  hasMoreChats = true;
  renderChatList();
  fetchChats(false, true);
}
window.switchChatTab = switchChatTab;




function applyKpiFilter(status) {
  const statusFilter = document.getElementById('status-filter');
  activeKpiFilter = status || 'total';
  if (statusFilter) {
    suppressStatusFilterListener = true;
    statusFilter.value = status || '';
    suppressStatusFilterListener = false;
  }
  goToListFromDashboard();
  filterChats();
}

let dashboardRequest = 0;

// The counts come from the database on every call, not from the chats the panel has loaded.
async function updateDashboardKPIs() {
  const mine = ++dashboardRequest;            // a slower, older answer must not overwrite a newer one
  const params = new URLSearchParams({ since: getRangeStartDate(activeDateRange).toISOString() });
  if (isMasterAdmin && currentBizId) params.set('biz_id', currentBizId);
  try {
    const res = await fetch(`/admin/dashboard?${params}`, { cache: 'no-store', signal: AbortSignal.timeout(20000) });
    if (mine !== dashboardRequest) return;
    if (res.status === 401 || res.status === 403 || res.status === 404) { handleLogout(); return; }
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const d = await res.json();
    setCount(document.getElementById('kpi-total'), d.total);
    for (const s of ['in_progress', 'interested', 'qualified', 'confirmed', 'junk']) {
      setCount(document.getElementById(`kpi-${s}`), d[s] || 0);
    }
  } catch (e) {
    console.error('dashboard failed:', e);
    toast('Could not refresh the dashboard');
  }
}

function openChat(sessionId) {
  const isDifferentChat = activeSessionId !== sessionId;
  activeSessionId = sessionId;
  historyLoading = false;

  if (isDifferentChat) {
    currentRenderSessionId = null;
    currentRenderHash = null;
    closeLeadPanel();
  }

  const cachedData = historyCache[sessionId];
  const container = document.getElementById('messages-container');
  
  if (cachedData) {
    // Instantly load from cache
    activeHistory = cachedData.history || [];
    activeSessionLastUpdated = cachedData.last_updated || null;
    historyOffset = activeHistory.length;
    hasMoreHistory = cachedData.has_more !== false;
    
    // Sync toggle
    const paused = cachedData.ai_paused;
    const toggle = document.getElementById('ai-toggle');
    const label = document.getElementById('ai-status-label');
    if (toggle && label) {
      toggle.checked = !paused;
      label.textContent = paused ? 'OFF' : 'ON';
      label.className = 'ai-status ' + (paused ? 'paused' : 'active');
    }
    
    renderMessages(activeHistory);
  } else {
    // Clear and show placeholder
    activeHistory = [];
    activeSessionLastUpdated = null;
    historyOffset = 0;
    hasMoreHistory = true;
    if (container) {
      container.innerHTML = `
        <div class="chat-loading-placeholder">
          <div class="sk-bubble in w140"></div>
          <div class="sk-bubble out w180"></div>
          <div class="sk-bubble in w120"></div>
          <div class="sk-bubble out w150"></div>
        </div>
      `;
    }
  }

  document.getElementById('app-screen')?.classList.remove('dashboard-open');
  const dash = document.getElementById('view-dashboard');
  if (dash) {
    dash.classList.remove('active');
    dash.classList.add('slide-left');
    dash.setAttribute('aria-hidden', 'true');
  }
  const actionables = document.getElementById('view-actionables');
  if (actionables) {
    actionables.classList.remove('active');
    actionables.classList.add('slide-left');
    actionables.setAttribute('aria-hidden', 'true');
  }
  const isDesktop = window.innerWidth >= 768;

  if (!isDesktop) {
    // Mobile: slide chat in, slide list out
    const viewList = document.getElementById('view-list');
    const viewChat = document.getElementById('view-chat');
    viewList.classList.remove('active');
    viewList.classList.add('slide-left');
    viewChat.classList.remove('slide-right');
    viewChat.classList.add('active');
  }

  // Update header
  const chat = chats.find(c => c.session_id === sessionId);
  if (chat) updateChatHeader(chat);
  fetchHistory(sessionId);
  renderChatList(); // Refresh active state
}

function goToList() {
  closeLeadPanel();
  activeSessionId = null;
  currentRenderSessionId = null;
  currentRenderHash = null;
  const viewList = document.getElementById('view-list');
  const viewChat = document.getElementById('view-chat');
  viewList.classList.add('active');
  viewList.classList.remove('slide-left');
  viewChat.classList.add('slide-right');
  viewChat.classList.remove('active');
  renderNoChatSelected();
}

function setComposerEnabled(enabled) {
  const input = document.getElementById('msg-input');
  const sendBtn = document.getElementById('send-btn');
  const attachBtn = document.getElementById('attach-btn');
  const leadStatusSelect = document.getElementById('lead-status-select');
  const salesOutcomeSelect = document.getElementById('sales-outcome-select');
  const aiToggle = document.getElementById('ai-toggle');

  input.disabled = !enabled;
  sendBtn.disabled = !enabled;
  attachBtn.disabled = !enabled;
  leadStatusSelect.disabled = !enabled;
  if (salesOutcomeSelect) salesOutcomeSelect.disabled = !enabled;
  aiToggle.disabled = !enabled;
  sendBtn.style.opacity = enabled ? '1' : '0.4';
  attachBtn.style.opacity = enabled ? '1' : '0.4';
}

function renderNoChatSelected(message = 'Select a lead to start chatting') {
  const nameEl = document.getElementById('chat-header-name');
  if (nameEl) nameEl.textContent = 'No lead selected';
  setChatHeaderIdentity('', '', '', '—');
  syncLeadStatusUI('');
  syncRemarkPanel(null);
  applyWindowClosedState();

  const messages = document.getElementById('messages-container');
  if (messages) {
    messages.innerHTML = `<div class="empty-state"><h3>No conversation selected</h3><p>${escapeHtml(message)}</p></div>`;
  }

  const aiLabel = document.getElementById('ai-status-label');
  if (aiLabel) {
    aiLabel.textContent = '--';
    aiLabel.className = 'ai-status paused';
  }

  const aiToggle = document.getElementById('ai-toggle');
  if (aiToggle) aiToggle.checked = false;

  const salesOutcomeSelect = document.getElementById('sales-outcome-select');
  if (salesOutcomeSelect) salesOutcomeSelect.value = '';
  const salesOutcomeFeedback = document.getElementById('sales-outcome-feedback');
  if (salesOutcomeFeedback) salesOutcomeFeedback.textContent = '';

  const input = document.getElementById('msg-input');
  if (input) {
    input.value = '';
    input.placeholder = 'Select a lead to reply';
  }

  const preview = document.getElementById('reply-preview');
  if (preview) preview.classList.remove('active');
  const imagePreview = document.getElementById('image-preview-bar');
  if (imagePreview) imagePreview.classList.remove('active');

  setComposerEnabled(false);
}

// "+919039292345" -> "+91 90392 92345" (Indian mobiles only; anything else is shown as-is).
function formatPhoneDisplay(value) {
  const match = /^\+91(\d{5})(\d{5})$/.exec(String(value || ''));
  return match ? `+91 ${match[1]} ${match[2]}` : String(value || '');
}

// Header identity: the name (or the number when there is no name) on the first line;
// the number and campaign on the second. The channel (WhatsApp/Website) lives in the ⋮ menu.
function setChatHeaderIdentity(guestName, idText, campaignName, sourceLabel) {
  const nameEl = document.getElementById('chat-header-name');
  if (nameEl && (guestName || idText)) nameEl.textContent = guestName || idText;

  const idEl = document.getElementById('chat-header-id');
  if (idEl) {
    idEl.textContent = guestName ? idText : '';
    idEl.classList.toggle('hidden', !guestName);
  }
  const campaignEl = document.getElementById('chat-header-campaign-badge');
  if (campaignEl) {
    campaignEl.textContent = campaignName;
    campaignEl.classList.toggle('hidden', !campaignName);
    campaignEl.classList.toggle('after-id', !!(guestName && campaignName));
  }
  document.getElementById('chat-header-sub')?.classList.toggle('hidden', !(guestName || campaignName));

  const sourceEl = document.getElementById('chat-source-label');
  if (sourceEl) sourceEl.textContent = sourceLabel;
}

function updateChatHeader(chat) {
  const src = getSource(chat);
  const idText = formatPhoneDisplay(getDisplayName(chat));
  const guestName = getGuestName(chat);

  setChatHeaderIdentity(guestName, idText, getCampaignName(chat), src.label);

  const paused = chat.ai_paused;
  const toggle = document.getElementById('ai-toggle');
  const label = document.getElementById('ai-status-label');
  toggle.checked = !paused;
  label.textContent = paused ? 'OFF' : 'ON';
  label.className = 'ai-status ' + (paused ? 'paused' : 'active');

  // Update status select
  const statusSelect = document.getElementById('lead-status-select');
  if (statusSelect) statusSelect.value = chat.lead_status || '';
  syncLeadStatusUI(chat.lead_status || '');

  const salesOutcomeSelect = document.getElementById('sales-outcome-select');
  if (salesOutcomeSelect) salesOutcomeSelect.value = chat.sales_outcome?.outcome_code || '';
  const salesOutcomeFeedback = document.getElementById('sales-outcome-feedback');
  if (salesOutcomeFeedback) {
    salesOutcomeFeedback.textContent = chat.sales_outcome
      ? `Saved ${formatTime(chat.sales_outcome.selected_at)}`
      : '';
  }

  showMetaSync(chat);

  syncRemarkPanel(chat);

  setComposerEnabled(true);
  // Lock input when AI is ON to prevent double replies
  setInputLock(!paused);
  applyWindowClosedState();
}

// What Meta has been told about this lead (Conversions API), under the lead status.
function showMetaSync(chat) {
  const text = document.getElementById('meta-sync-text');
  if (!text) return;
  const meta = chat.meta;
  const lines = (meta?.events || []).map(e => {
    if (e.status === 'sent') return `✓ ${e.name} sent to Meta · ${formatTime(e.at)}`;
    if (e.error) return `✗ ${e.name} not accepted${e.status === 'pending' ? ', will retry' : ''}: ${e.error}`;
    return `… ${e.name} waiting to send`;
  });
  if (meta && !lines.length) {
    lines.push(meta.from_ad ? 'Nothing sent to Meta yet'
      : meta.ad_without_click_id ? 'From an ad, but Meta sent no click ID, so nothing can go to Meta'
      : 'Not from an ad, so nothing goes to Meta');
  }
  text.textContent = lines.join('\n');
  text.parentElement.classList.toggle('failed', (meta?.events || []).some(e => e.status !== 'sent' && e.error));
  text.parentElement.style.display = lines.length ? 'block' : 'none';
}

async function refreshMetaSync(sessionId) {
  try {
    const url = new URL(`/admin/chat/${sessionId}`, window.location.origin);
    if (adminUsername) url.searchParams.set('admin_username', adminUsername);
    url.searchParams.set('limit', '1');
    const res = await fetch(url.toString());
    if (!res.ok) return;
    const { meta } = await res.json();
    const chat = chats.find(c => c.session_id === sessionId);
    if (!chat) return;
    chat.meta = meta;
    if (activeSessionId === sessionId) showMetaSync(chat);
  } catch { /* the next time the chat opens will show it */ }
}

// ── LEAD DETAILS PANEL (drops down from the top) ───────────────────
const LEAD_STATUS_LABELS = {
  in_progress: 'In progress',
  interested: 'Interested',
  qualified: 'Qualified',
  confirmed: 'Confirmed',
  junk: 'Junk',
};

function isLeadPanelOpen() {
  return document.getElementById('lead-panel')?.classList.contains('open') || false;
}

function openLeadPanel(focusRemark = false) {
  if (activeSessionId) refreshMetaSync(activeSessionId);
  if (!activeSessionId) return;
  const panel = document.getElementById('lead-panel');
  if (!panel) return;
  document.getElementById('chat-overflow-menu')?.classList.add('hidden');
  const chat = chats.find(c => c.session_id === activeSessionId);
  syncRemarkPanel(chat || null, true);
  renderLeadBrief(); // shown only if already loaded; opening the panel never starts a brief
  panel.classList.add('open');
  panel.setAttribute('aria-hidden', 'false');
  document.getElementById('lead-scrim')?.classList.add('open');
  document.getElementById('lead-strip')?.setAttribute('aria-expanded', 'true');
  if (focusRemark) {
    setTimeout(() => {
      const input = document.getElementById('lead-remark-input');
      if (input) {
        input.focus();
        input.selectionStart = input.selectionEnd = input.value.length;
      }
    }, 300);
  }
}

function closeLeadPanel() {
  const panel = document.getElementById('lead-panel');
  if (!panel) return;
  panel.classList.remove('open');
  panel.setAttribute('aria-hidden', 'true');
  document.getElementById('lead-scrim')?.classList.remove('open');
  document.getElementById('lead-strip')?.setAttribute('aria-expanded', 'false');
  const active = document.activeElement;
  if (active && panel.contains(active)) active.blur();
}

function syncLeadStatusUI(status) {
  const value = status || '';
  const chip = document.getElementById('lead-strip-chip');
  const chipText = document.getElementById('lead-strip-chip-text');
  if (chip) chip.dataset.status = value;
  if (chipText) chipText.textContent = LEAD_STATUS_LABELS[value] || 'Set status';
  document.querySelectorAll('#lead-status-options .lead-opt').forEach(btn => {
    const on = btn.dataset.status === value;
    btn.classList.toggle('on', on);
    btn.setAttribute('aria-pressed', on ? 'true' : 'false');
  });
  const select = document.getElementById('lead-status-select');
  if (select && select.value !== value) select.value = value;
}

let remarkPanelSessionId = null;

function setRemarkState(text, saved = false) {
  const el = document.getElementById('lead-remark-state');
  if (!el) return;
  el.textContent = text;
  el.classList.toggle('saved', saved);
}

// Keeps the strip preview and panel textarea in step with the chat's saved remark.
// The textarea is only overwritten when the user is not mid-edit.
function syncRemarkPanel(chat, force = false) {
  const remark = (chat && chat.remark) || '';
  const preview = document.getElementById('chat-remark-text');
  if (preview) {
    preview.textContent = remark || 'No remark added yet.';
    preview.style.fontStyle = remark ? 'normal' : 'italic';
  }
  const input = document.getElementById('lead-remark-input');
  const saveBtn = document.getElementById('lead-remark-save');
  if (!input) return;
  const sessionChanged = remarkPanelSessionId !== (chat ? chat.session_id : null);
  const editing = document.activeElement === input || input.dataset.dirty === 'true';
  if (force || sessionChanged || !editing) {
    input.value = remark;
    input.dataset.dirty = 'false';
    if (saveBtn) saveBtn.disabled = true;
    if (force || sessionChanged) setRemarkState('');
  }
  remarkPanelSessionId = chat ? chat.session_id : null;
}

function onRemarkInput() {
  const input = document.getElementById('lead-remark-input');
  const saveBtn = document.getElementById('lead-remark-save');
  const chat = chats.find(c => c.session_id === activeSessionId);
  const dirty = input.value.trim() !== ((chat && chat.remark) || '').trim();
  input.dataset.dirty = dirty ? 'true' : 'false';
  if (saveBtn) saveBtn.disabled = !dirty;
  setRemarkState(dirty ? 'Unsaved changes' : '');
}

function setupLeadPanel() {
  document.getElementById('lead-strip')?.addEventListener('click', () => {
    if (isLeadPanelOpen()) closeLeadPanel();
    else openLeadPanel(false);
  });
  document.getElementById('lead-panel-close')?.addEventListener('click', closeLeadPanel);
  document.getElementById('lead-panel-handle')?.addEventListener('click', closeLeadPanel);
  document.getElementById('lead-scrim')?.addEventListener('click', closeLeadPanel);
  document.getElementById('lead-panel-whatsapp')?.addEventListener('click', messageOnWhatsApp);
  document.getElementById('lead-brief')?.addEventListener('click', e => {
    if (e.target.closest('[data-brief-refresh]')) loadLeadBrief(activeSessionId, { force: true });
  });

  document.querySelectorAll('#lead-status-options .lead-opt').forEach(btn => {
    btn.addEventListener('click', () => {
      const select = document.getElementById('lead-status-select');
      if (!select || select.disabled) return;
      select.value = btn.dataset.status;
      select.dispatchEvent(new Event('change'));
    });
  });

  const input = document.getElementById('lead-remark-input');
  input?.addEventListener('input', onRemarkInput);
  input?.addEventListener('keydown', e => {
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
      e.preventDefault();
      saveLeadRemark();
    }
  });
  document.getElementById('lead-remark-save')?.addEventListener('click', saveLeadRemark);

  // Swipe up on the panel to close it
  const panel = document.getElementById('lead-panel');
  let startY = null;
  panel?.addEventListener('touchstart', e => {
    startY = e.touches[0].clientY;
  }, { passive: true });
  panel?.addEventListener('touchend', e => {
    if (startY === null) return;
    const dy = e.changedTouches[0].clientY - startY;
    startY = null;
    if (dy < -60 && panel.scrollTop <= 0) closeLeadPanel();
  }, { passive: true });
}

function setupJumpToLatest() {
  const container = document.getElementById('messages-container');
  const btn = document.getElementById('jump-latest-btn');
  if (!container || !btn) return;
  const update = () => {
    const away = container.scrollHeight - container.scrollTop - container.clientHeight > 240;
    btn.classList.toggle('show', away);
  };
  container.addEventListener('scroll', update, { passive: true });
  btn.addEventListener('click', () => {
    container.scrollTo({ top: container.scrollHeight, behavior: 'smooth' });
  });
}

/**
 * Locks or unlocks the admin message input.
 * When AI is ON (locked=true), admin cannot send — prevents double replies.
 */
function setInputLock(locked) {
  const input = document.getElementById('msg-input');
  const sendBtn = document.getElementById('send-btn');
  if (locked) {
    input.disabled = true;
    input.placeholder = '⏸ Pause AI to reply manually';
    sendBtn.disabled = true;
    sendBtn.style.opacity = '0.4';
  } else {
    input.disabled = false;
    input.placeholder = 'Type a message...';
    sendBtn.disabled = false;
    sendBtn.style.opacity = '1';
  }
}

function resizeMessageInput() {
  const input = document.getElementById('msg-input');
  if (!input) return;
  input.style.height = 'auto';
  input.style.height = `${Math.min(input.scrollHeight, 140)}px`;
}

// ── SWIPE BACK ─────────────────────────────────────────────────────
function setupSwipeBack() {
  let startX = 0;
  const chatView = document.getElementById('view-chat');

  chatView.addEventListener('touchstart', e => {
    startX = e.touches[0].clientX;
  }, { passive: true });

  chatView.addEventListener('touchend', e => {
    const diff = e.changedTouches[0].clientX - startX;
    if (diff > 80 && window.innerWidth < 768) {
      goToList();
    }
  }, { passive: true });
}

// ── PULL TO REFRESH ────────────────────────────────────────────────
function setupPullToRefresh() {
  let startY = 0;
  let currentY = 0;
  let isPulling = false;
  const chatList = document.getElementById('chat-list');
  const indicator = document.getElementById('pull-indicator');
  const PULL_THRESHOLD = 80;

  chatList.addEventListener('touchstart', e => {
    if (chatList.scrollTop <= 0) {
      startY = e.touches[0].clientY;
      isPulling = true;
    }
  }, { passive: true });

  chatList.addEventListener('touchmove', e => {
    if (!isPulling) return;
    currentY = e.touches[0].clientY;
    const dy = currentY - startY;

    if (dy > 0 && chatList.scrollTop <= 0) {
      // Prevent default scroll behavior
      if (e.cancelable) e.preventDefault();

      indicator.classList.add('pulling');
      // Visual feedback (max height 60px)
      const height = Math.min(dy * 0.5, 60);
      indicator.style.height = height + 'px';

      // Rotate spinner based on pull distance
      const spinner = indicator.querySelector('.spinner-icon');
      if (spinner) {
        spinner.style.transform = `rotate(${dy * 1.5}deg)`;
      }
    }
  }, { passive: false }); // false allows preventDefault()

  chatList.addEventListener('touchend', async () => {
    if (!isPulling) return;
    isPulling = false;

    // Check if pulled far enough
    const height = parseFloat(indicator.style.height) || 0;

    if (height >= 40) {
      // Trigger refresh
      indicator.classList.remove('pulling');
      indicator.classList.add('refreshing');
      indicator.style.height = '50px';

      await fetchChats(false); // Don't show toast for pull-to-refresh

      // Hide indicator
      setTimeout(() => {
        indicator.classList.remove('refreshing');
        indicator.style.height = '0';
      }, 500);
    } else {
      // Reset
      indicator.classList.remove('pulling');
      indicator.style.height = '0';
    }
  }, { passive: true });
}

// ── DATA ───────────────────────────────────────────────────────────
let lastSeenMap = {};

async function fetchChats(showToast = false, refresh = false, append = false) {
  if (chatsFetchInFlight) return;
  if (append && (!hasMoreChats || isLoadingMore)) return;

  chatsFetchInFlight = true;
  if (append) {
    isLoadingMore = true;
    renderChatList();
  } else {
    chatsOffset = 0;
    hasMoreChats = true;
  }

  try {
    let baseUrl = isMasterAdmin && currentBizId ? `/admin/chats?biz_id=${currentBizId}` : `/admin/chats`;
    
    let url = `${baseUrl}${baseUrl.includes("?") ? "&" : "?"}limit=25&offset=${chatsOffset}`;
    if (refresh) {
      url += "&refresh=true";
    }

    const res = await fetch(url, { cache: 'no-store', signal: AbortSignal.timeout(20000) });
    if (res.status === 401 || res.status === 403 || res.status === 404) { handleLogout(); return; }
    if (!res.ok) throw new Error('Request Failed');

    const newChats = await res.json();
    let replaced = false;

    if (newChats.length < 25) {
      hasMoreChats = false;
    }
    
    if (append) {
      // A chat first found by search becomes a normal one when its page loads.
      const pageIds = new Set(newChats.map(c => c.session_id));
      chats = chats.filter(c => !(c.from_search && pageIds.has(c.session_id)));
      const existingIds = new Set(chats.map(c => c.session_id));
      const filteredNew = newChats.filter(c => !existingIds.has(c.session_id));
      chats = [...chats, ...filteredNew];
      chatsOffset += newChats.length;
    } else {
      if (chats.length === 0 || refresh) {
        replaced = true;
        chats = newChats;
        chatsOffset = newChats.length;
      } else {
        // Polling update: merge new messages into existing list
        newChats.forEach(newChat => {
          const idx = chats.findIndex(c => c.session_id === newChat.session_id);
          if (idx !== -1) {
            chats[idx] = newChat;
          } else {
            chats.unshift(newChat); // Put new chat at the top
            chatsOffset += 1;
          }
        });
      }
    }
    
    newChats.forEach(chat => {
      lastSeenMap[chat.session_id] = chat.last_updated;
    });

    renderChatList();
    // A fresh list (refresh or business switch) drops earlier search results.
    if (replaced && chatSearchText()) filterChats();
    renderActionables();
    maybeApplyPendingNotificationRoute(newChats);
    const viewDash = document.getElementById('view-dashboard');
    if (viewDash && viewDash.classList.contains('active')) {
      updateDashboardKPIs();
    }
    if (showToast) toast('Refreshed ✓');
  } catch (e) {
    console.error('fetchChats failed:', e);
    if (showToast) toast('Connection error');
  } finally {
    chatsFetchInFlight = false;
    if (append) {
      isLoadingMore = false;
      renderChatList();
    }
  }
}

async function fetchHistory(sessionId) {
  if (historyFetchInFlightForSession === sessionId) return;
  historyFetchInFlightForSession = sessionId;
  const container = document.getElementById('messages-container');
  try {
    const url = new URL(`/admin/chat/${sessionId}`, window.location.origin);
    if (adminUsername) url.searchParams.set('admin_username', adminUsername);
    url.searchParams.set('limit', '20');
    url.searchParams.set('offset', '0');
    
    const res = await fetch(url.toString());
    const data = await res.json();
    
    // Save to cache
    historyCache[sessionId] = data;

    // Safety check: ONLY render the messages if the user is still viewing the SAME session!
    // If they switched to another session while this HTTP fetch was in flight, discard the result!
    if (activeSessionId !== sessionId) {
      console.log('[PWA] Discarding fetched history for ' + sessionId + ' because active session is ' + activeSessionId);
      return;
    }
    
    activeHistory = data.history || [];
    activeSessionLastUpdated = data.last_updated || null;
    hasMoreHistory = data.has_more !== false;
    historyOffset = activeHistory.length;
    
    let chat = chats.find(c => c.session_id === sessionId);
    if (!chat) {
      chat = {
        session_id: sessionId,
        source: data.source || 'whatsapp',
        origin: data.origin || '',
        campaign_name: data.campaign_name || '',
        ai_paused: !!data.ai_paused,
        lead_status: data.lead_status || '',
        meta: data.meta,
        remark: data.remark || '',
        sales_outcome: data.sales_outcome || null,
        guest_name: (data.lead_context && data.lead_context.name) || ''
      };
      chats.unshift(chat);
    } else {
      if (typeof data.source !== 'undefined') chat.source = data.source || chat.source;
      if (typeof data.origin !== 'undefined') chat.origin = data.origin || '';
      if (typeof data.campaign_name !== 'undefined') chat.campaign_name = data.campaign_name || '';
      if (typeof data.ai_paused !== 'undefined') chat.ai_paused = !!data.ai_paused;
      if (typeof data.lead_status !== 'undefined') chat.lead_status = data.lead_status;
      if (typeof data.remark !== 'undefined') chat.remark = data.remark;
      if (typeof data.sales_outcome !== 'undefined') chat.sales_outcome = data.sales_outcome;
      if (typeof data.meta !== 'undefined') chat.meta = data.meta;
    }
    updateChatHeader(chat);
    renderMessages(activeHistory);
  } catch {
    if (activeSessionId === sessionId) {
      container.innerHTML = `<div class="empty-state"><p>Failed to load messages</p></div>`;
    }
  } finally {
    if (historyFetchInFlightForSession === sessionId) {
      historyFetchInFlightForSession = null;
    }
  }
}

async function loadOlderHistory() {
  if (historyLoading || !hasMoreHistory || !activeSessionId) return;
  historyLoading = true;
  const sessionId = activeSessionId;
  
  const container = document.getElementById('messages-container');
  const oldScrollHeight = container ? container.scrollHeight : 0;
  
  // Re-render to show the spinner at the top
  renderMessages(activeHistory);

  try {
    const url = new URL(`/admin/chat/${sessionId}`, window.location.origin);
    if (adminUsername) url.searchParams.set('admin_username', adminUsername);
    url.searchParams.set('limit', '40');
    url.searchParams.set('offset', String(historyOffset));

    const res = await fetch(url.toString());
    const data = await res.json();

    if (activeSessionId !== sessionId) return; // Switched session

    const olderMessages = data.history || [];
    hasMoreHistory = data.has_more;

    if (olderMessages.length > 0) {
      activeHistory = [...olderMessages, ...activeHistory];
      historyOffset += olderMessages.length;

      // Update cache
      if (historyCache[activeSessionId]) {
        historyCache[activeSessionId].history = activeHistory;
        historyCache[activeSessionId].has_more = hasMoreHistory;
      }
    }
  } catch (err) {
    console.error('Failed to load older messages:', err);
  } finally {
    historyLoading = false;
    renderMessages(activeHistory, { preserveScroll: true, oldScrollHeight });
  }
}

async function handleManualRefresh() {
  const btn = document.getElementById('refresh-chats-btn');
  if (!btn) return;
  btn.classList.add('is-refreshing');
  try {
    await fetchChats(true, true);
    if (activeSessionId) await fetchHistory(activeSessionId);
  } finally {
    setTimeout(() => btn.classList.remove('is-refreshing'), 300);
  }
}

// ── RENDERING ──────────────────────────────────────────────────────
function renderChatList() {
  const list = document.getElementById('chat-list');
  const query = (document.getElementById('chat-search').value || '').toLowerCase().trim();
  const statusFilter = document.getElementById('status-filter').value;
  const pool = query ? chats : chats.filter(c => !c.from_search);
  const baseChats = activeKpiFilter ? getChatsInSelectedRange(pool) : pool;
  let filtered = baseChats;
  if (chatTabActive === 'marketing') {
    filtered = filtered.filter(c => getOrigin(c) === 'campaign');
  } else {
    filtered = filtered.filter(c => getOrigin(c) !== 'campaign');
  }
  updateHomeBadges(filtered);

  if (chats.length === 0) {
    activeSessionId = null;
    renderNoChatSelected('Chats will appear here when leads message you.');
    list.innerHTML = `
      <div class="empty-state">
        <i data-lucide="message-circle"></i>
        <h3>No conversations yet</h3>
        <p>Chats will appear here when leads message you.</p>
      </div>`;
    createIcons({ icons: { 'message-circle': ChatBubbleIcon } });
    return;
  }

  if (query) {
    filtered = filtered.filter(c => chatMatchesSearch(c, query));
  }
  if (statusFilter) {
    filtered = filtered.filter(c => c.lead_status === statusFilter);
  }
  filtered = [...filtered].sort((a, b) => compareChats(a, b));

  if (filtered.length === 0) {
    if (!activeSessionId) {
      renderNoChatSelected(activeKpiFilter ? 'No leads match this KPI and date range.' : 'No leads match current filters.');
    }
    list.innerHTML = `
      <div class="empty-state">
        <i data-lucide="message-circle"></i>
        <h3>${query && chatSearching ? 'Searching…' : activeKpiFilter ? 'No leads in this range' : 'No matching leads'}</h3>
        <p>${query ? 'Search by name or phone number, at least 3 characters.' : activeKpiFilter ? 'Try another date range or clear filters.' : 'Try changing status/search filters.'}</p>
      </div>`;
    createIcons({ icons: { 'message-circle': ChatBubbleIcon } });
    return;
  }

  if (!activeSessionId) {
    renderNoChatSelected();
  }

  let html = filtered.map(chat => {
    const isActive = activeSessionId === chat.session_id;
    const idText = formatPhoneDisplay(getDisplayName(chat));
    const guestName = getGuestName(chat);
    const campaignName = getCampaignName(chat);
    const preview = (chat.last_message || 'No messages').substring(0, 80);
    const status = chat.lead_status || '';
    const statusLabel = LEAD_STATUS_LABELS[status] || 'No status';

    // Name and number are both shown; with no name, the number is the title.
    return `
      <div class="swipe-item" data-session="${escapeHtml(chat.session_id)}">
      <div class="swipe-act swipe-call" aria-hidden="true">${SWIPE_CALL_ICON}<span>Call</span></div>
      <div class="swipe-act swipe-status" aria-hidden="true">${SWIPE_TAG_ICON}<span>Status</span></div>
      <div class="home-row ${isActive ? 'active-chat' : ''}" data-status="${escapeHtml(status)}"
           onclick="window.selectChat('${chat.session_id}')">
        <div class="home-row-main">
          <div class="home-row-top">
            <div class="home-row-namewrap">
              <span class="home-row-name">${escapeHtml(guestName || idText)}</span>
              ${chat.ai_paused ? '<span class="home-pdot" role="img" aria-label="AI paused" title="AI paused"></span>' : ''}
            </div>
            <span class="home-row-time">${formatTime(chat.last_updated)}</span>
          </div>
          ${guestName ? `<div class="home-row-number">${escapeHtml(idText)}</div>` : ''}
          <div class="home-row-preview">
            <span class="home-row-msg">${chat.role === 'assistant' ? '✓✓ ' : ''}${escapeHtml(preview)}</span>
          </div>
          <div class="home-row-tags">
            <span class="lead-chip" data-status="${escapeHtml(status)}"><span class="lead-chip-dot"></span>${escapeHtml(statusLabel)}</span>
            ${campaignName ? `<span class="home-row-campaign">${escapeHtml(campaignName)}</span>` : ''}
          </div>
        </div>
      </div>
      </div>
    `;
  }).join('');

  if (isLoadingMore) {
    html += `
      <div id="chat-list-spinner" class="inline-loader">${SPINNER_SVG}<span>Loading older chats…</span></div>
    `;
  }

  list.innerHTML = html;
  animateRows(list, `inbox:${currentBizId}`, '.swipe-item', 'data-session');
}

function compareChats(a, b) {
  return String(b.last_updated || '').localeCompare(String(a.last_updated || ''));
}

function getActionableChats(inputChats = chats) {
  return [...(inputChats || [])]
    .filter(chat => !chat.from_search && ['Hot', 'Warm'].includes(chat.hot_label))
    .sort((a, b) => {
      const scoreDelta = Number(b.hot_score || 0) - Number(a.hot_score || 0);
      if (scoreDelta !== 0) return scoreDelta;
      return String(b.last_updated || '').localeCompare(String(a.last_updated || ''));
    });
}

function renderActionables() {
  const list = document.getElementById('actionables-list');
  if (!list) return;
  const actionableChats = getActionableChats(chats);
  if (!actionableChats.length) {
    list.innerHTML = `
      <div class="empty-state">
        <h3>No actionables right now</h3>
        <p>Hot and warm leads will appear here for quick follow-up.</p>
      </div>`;
    return;
  }

  list.innerHTML = actionableChats.map(chat => {
    const displayName = getDisplayName(chat);
    const guestName = getGuestName(chat) || '—';
    const leadLabel = chat.lead_status ? chat.lead_status.replace('_', ' ') : 'new';
    const phone = getPhoneNumberForChat(chat);
    return `
      <div class="actionable-row" onclick="window.selectActionable('${chat.session_id}')">
        <span class="actionable-cell actionable-number">${escapeHtml(displayName)}</span>
        <span class="actionable-cell actionable-name">${escapeHtml(guestName)}</span>
        <span class="actionable-cell actionable-lead">${escapeHtml(leadLabel)}</span>
        <span class="actionable-cell actionable-reason">${escapeHtml(chat.hot_reason || 'Needs follow-up')}</span>
        <button class="actionable-call-btn" ${phone ? '' : 'disabled'} onclick="window.callActionable(event, '${chat.session_id}')">
          <i data-lucide="phone"></i>
        </button>
      </div>
    `;
  }).join('');
  createIcons({ icons: { Phone } });
  animateRows(list, `actionables:${currentBizId}`, '.actionable-row', 'onclick');
}

let swipeSuppressClickUntil = 0;
window.selectChat = (sessionId) => {
  if (Date.now() < swipeSuppressClickUntil) return;
  openChat(sessionId);
};
window.selectActionable = (sessionId) => openChat(sessionId);
window.callActionable = (event, sessionId) => {
  event.stopPropagation();
  dialChat(sessionId);
};

function dialChat(sessionId) {
  const chat = chats.find(c => c.session_id === sessionId);
  const phone = getPhoneNumberForChat(chat);
  if (!phone) {
    toast('Phone call unavailable for this lead');
    return;
  }
  window.open(`tel:+${phone}`, '_self');
}

// Loaded chats are filtered at once; older ones are then fetched from the database.
let chatSearchTimer = null;
let chatSearching = false;

function chatSearchText() {
  return document.getElementById('chat-search').value.toLowerCase().trim();
}

function chatSearchUrl(query) {
  const scope = isMasterAdmin && currentBizId ? `biz_id=${currentBizId}&` : '';
  return `/admin/chats?${scope}limit=25&search=${encodeURIComponent(query)}`;
}

function isPhoneSearch(query) {
  return /^[\d\s+\-()]+$/.test(query);
}

function chatMatchesSearch(chat, query) {
  if (isPhoneSearch(query)) {
    const digits = query.replace(/\D/g, '');
    return [chat.session_id, chat.phone || ''].some(value => value.replace(/\D/g, '').includes(digits));
  }
  return getGuestName(chat).toLowerCase().includes(query);
}

function filterChats() {
  clearTimeout(chatSearchTimer);
  const query = chatSearchText();
  chatSearching = (isPhoneSearch(query) ? query.replace(/\D/g, '') : query).length >= 3;
  if (chatSearching) chatSearchTimer = setTimeout(() => searchChats(query), 400);
  renderChatList();
}

async function searchChats(query) {
  const url = chatSearchUrl(query);
  const isStale = () => url !== chatSearchUrl(chatSearchText());
  try {
    const res = await fetch(url, { cache: 'no-store', signal: AbortSignal.timeout(20000) });
    if (!res.ok) throw new Error('Search failed');
    const found = await res.json();
    if (isStale()) return;
    const known = new Set(chats.map(c => c.session_id));
    // Kept so they can be opened like any chat, but listed only while searching.
    chats.push(...found.filter(c => !known.has(c.session_id)).map(c => ({ ...c, from_search: true })));
  } catch {
    if (isStale()) return;
    toast('Search failed');
  }
  chatSearching = false;
  renderChatList();
}

function getPhoneNumberForChat(chat) {
  if (!chat?.session_id) return '';
  const { channelPart } = parseSessionId(chat.session_id);
  if (channelPart.startsWith('wa_')) return channelPart.replace('wa_', '');
  if (/^\d{10,}$/.test(channelPart)) return channelPart;
  return '';
}

let currentRenderSessionId = null;
let currentRenderHash = null;

function renderMessages(history, options = {}) {
  const container = document.getElementById('messages-container');
  const failedSend = getFailedSend(activeSessionId);
  const historyHash = JSON.stringify(history) + JSON.stringify(failedSend || null);

  const isSameChat = currentRenderSessionId === activeSessionId;
  if (isSameChat && currentRenderHash === historyHash && !options.preserveScroll) {
    return; // No changes, skip re-render to avoid losing selection/scroll
  }

  // Allow 100px threshold to snap to bottom
  const isNearBottom = !isSameChat || (container.scrollHeight - container.scrollTop - container.clientHeight < 100);
  const oldScrollTop = container.scrollTop;

  currentRenderSessionId = activeSessionId;
  currentRenderHash = historyHash;

  if (!history.length && !failedSend) {
    container.innerHTML = `<div class="empty-state spaced"><p>No messages yet</p></div>`;
    return;
  }

  let lastDateKey = '';
  const htmlParts = [];

  // Show a loading spinner at the top if history is loading
  if (historyLoading) {
    htmlParts.push(`
      <div id="history-top-spinner" class="inline-loader">${SPINNER_SVG}</div>
    `);
  }

  history.forEach(msg => {
    const currentDateKey = getMessageDateKey(msg.created_at);
    if (currentDateKey && currentDateKey !== lastDateKey) {
      const dateLabel = formatMessageDateSeparator(msg.created_at);
      if (dateLabel) {
        htmlParts.push(`
          <div class="msg-date-separator">
            <span class="msg-date-chip">${dateLabel}</span>
          </div>
        `);
      }
      lastDateKey = currentDateKey;
    }

    const isUser = msg.role === 'user';
    // Use the server-stamped created_at; fall back to current time for legacy messages
    const time = msg.created_at
      ? formatMsgTime(msg.created_at)
      : new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    const msgIdAttr = msg.message_id ? `data-msg-id="${msg.message_id}"` : '';
    const safeContent = escapeHtml(msg.content || "");
    const contentLines = safeContent.replace(/\n/g, '<br>');
    const labelHtml = msg.label === 'follow_up'
      ? '<span class="msg-tag followup">Follow-up</span>'
      : msg.label === 'owner_handoff_alert'
        ? '<span class="msg-tag followup">Owner Alert</span>'
      : '';

    // Media Rendering
    let mediaHtml = '';
    if (msg.image_url) {
      mediaHtml = `<img src="${msg.image_url}" class="msg-image" onclick="window.open('${msg.image_url}', '_blank')" alt="Image">`;
    } else if (msg.video_url) {
      mediaHtml = `<video src="${msg.video_url}" class="msg-video" controls></video>`;
    } else if (msg.audio_url) {
      const voiceLabel = msg.message_type === 'voice_note' ? 'Voice note' : 'Audio';
      mediaHtml = `
        <div class="msg-audio">
          <span class="msg-audio-label"><i data-lucide="mic"></i>${voiceLabel}</span>
          <audio src="${escapeHtml(msg.audio_url)}" controls preload="none"></audio>
        </div>`;
    }

    // Buttons Vyapo sent with this message, and how the send went
    let buttonsHtml = '';
    if (Array.isArray(msg.buttons) && msg.buttons.length) {
      const buttonItems = msg.buttons.map(b => {
        const title = escapeHtml(b.title || '');
        if (b.kind === 'link' && /^https?:\/\//i.test(b.url || '')) {
          return `<a class="msg-btn msg-btn-link" href="${escapeHtml(b.url)}" target="_blank" rel="noopener noreferrer"><i data-lucide="external-link"></i>${title}</a>`;
        }
        return `<span class="msg-btn">${title}</span>`;
      }).join('');
      buttonsHtml = `<div class="msg-buttons">${buttonItems}</div>`;
    } else if (msg.buttons_not_shown) {
      buttonsHtml = '<div class="msg-buttons-note">Buttons could not be sent. The guest got the text only.</div>';
    }
    const statusHtml = (!isUser && msg.send_status)
      ? (msg.send_status === 'failed'
        ? `<span class="msg-status failed" title="${escapeHtml(msg.send_error || '')}">Not delivered</span>`
        : msg.send_status === 'read'
          ? '<span class="msg-status read" title="Read">&#10003;&#10003;</span>'
          : msg.send_status === 'delivered'
            ? '<span class="msg-status" title="Delivered">&#10003;&#10003;</span>'
            : '<span class="msg-status" title="Sent">&#10003;</span>')
      : '';

    if (isUser && msg.message_id) {
      htmlParts.push(`
        <div class="msg-row user-row">
          <div class="msg-bubble user" ${msgIdAttr}>
            ${mediaHtml}
            ${contentLines}
            <div class="msg-meta">
              ${labelHtml}
              <span class="msg-time">${time}</span>
            </div>
          </div>
          <button class="msg-reply-btn" onclick="setReplyState('${msg.message_id}', '${safeContent.replace(/'/g, "\\'")}');" title="Reply">
            <i data-lucide="reply"></i>
          </button>
        </div>
      `);
      if (msg.ad) {
        const what = msg.ad.kind === 'post' ? 'a post' : 'an ad';
        const title = msg.ad.headline ? ` '${escapeHtml(msg.ad.headline)}'` : '';
        const body = msg.ad.body ? ` Ad text: '${escapeHtml(msg.ad.body)}'.` : '';
        htmlParts.push(`<div class="msg-ad-note">Lead came from ${what}${title}.${body}</div>`);
      }
      return;
    }

    // Assistant / system messages
    let quotedHtml = '';
    if (msg.reply_to_text) {
      const qText = msg.reply_to_text.length > 80 ? msg.reply_to_text.substring(0, 80) + '...' : msg.reply_to_text;
      quotedHtml = `
        <div class="msg-quoted">
          <span class="msg-quoted-user">You</span>
          <p class="msg-quoted-text">${escapeHtml(qText).replace(/\\n/g, '<br>')}</p>
        </div>
      `;
    }

    htmlParts.push(`
      <div class="msg-line ${isUser ? 'start' : 'end'}">
        <div class="msg-bubble ${msg.role}">
          ${quotedHtml}
          ${mediaHtml}
          ${contentLines}
          ${buttonsHtml}
          <div class="msg-meta">
            ${labelHtml}
            <span class="msg-time">${time}</span>
            ${statusHtml}
          </div>
        </div>
      </div>
    `);
    // Sent only to the super admin, and only on the agent's own replies.
    if (msg.reply_id) {
      const flagged = msg.flag ? ` flagged` : '';
      const label = msg.flag ? `Flagged: ${escapeHtml(msg.flag.category)}` : 'Flag reply';
      htmlParts.push(`<div class="msg-line end"><button type="button" class="msg-flag-btn${flagged}" data-reply-id="${Number(msg.reply_id)}">${label}</button></div>`);
    }
  });

  if (failedSend) {
    htmlParts.push(`
      <div class="msg-line end">
        <div class="msg-bubble assistant failed">
          ${escapeHtml(failedSend.text || '').replace(/\n/g, '<br>')}
          <div class="msg-meta">
            <span class="msg-failed-flag"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="M12 8v4"/><path d="M12 16h.01"/></svg>Not sent</span>
            <span class="msg-time">${formatMsgTime(new Date(failedSend.at).toISOString())}</span>
          </div>
        </div>
      </div>
    `);
  }

  container.innerHTML = htmlParts.join('');

  if (options.preserveScroll && options.oldScrollHeight) {
    const newScrollHeight = container.scrollHeight;
    container.scrollTop = oldScrollTop + (newScrollHeight - options.oldScrollHeight);
  } else {
    if (isNearBottom) {
      container.scrollTop = container.scrollHeight;
    } else {
      container.scrollTop = oldScrollTop;
    }
  }

  // Render the reply icons we just injected
  createIcons({ icons: { Reply } });
}

// ── REPLY FLAGS (super admin) ─────────────────────────────────────
let flagTarget = null; // { sessionId, replyId }

function openFlagModal(replyId) {
  const msg = activeHistory.find(m => m.reply_id === replyId);
  if (!msg) return;
  flagTarget = { sessionId: activeSessionId, replyId };
  const category = msg.flag?.category || 'facts';
  document.querySelector(`input[name="flag-category"][value="${category}"]`).checked = true;
  document.getElementById('flag-note').value = msg.flag?.note || '';
  document.getElementById('flag-remove-btn').classList.toggle('hidden', !msg.flag);
  document.getElementById('flag-modal').classList.remove('hidden');
}

function closeFlagModal() {
  flagTarget = null;
  document.getElementById('flag-modal').classList.add('hidden');
}

async function saveFlag(remove) {
  if (!flagTarget) return;
  const { sessionId, replyId } = flagTarget;
  const category = remove ? '' : document.querySelector('input[name="flag-category"]:checked').value;
  const note = document.getElementById('flag-note').value.trim();
  try {
    const res = await fetch('/admin/reply-flag', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: sessionId, reply_id: replyId, category, note })
    });
    if (!res.ok) throw new Error();
  } catch {
    toast('Could not save the flag ✗');
    return;
  }
  closeFlagModal();
  const msg = activeSessionId === sessionId && activeHistory.find(m => m.reply_id === replyId);
  if (msg) {
    msg.flag = category ? { category, note, status: 'open' } : null;
    renderMessages(activeHistory);
  }
  toast(remove ? 'Flag removed' : 'Reply flagged');
}

document.getElementById('messages-container').addEventListener('click', e => {
  const btn = e.target.closest('.msg-flag-btn');
  if (btn) openFlagModal(Number(btn.dataset.replyId));
});
document.getElementById('flag-save-btn').addEventListener('click', () => saveFlag(false));
document.getElementById('flag-remove-btn').addEventListener('click', () => saveFlag(true));
document.getElementById('flag-close-btn').addEventListener('click', closeFlagModal);

// ── ACTIONS ───────────────────────────────────────────────────────
async function sendMessage() {
  const input = document.getElementById('msg-input');
  const text = input.value.trim();
  if ((!text && !selectedImageFile) || !activeSessionId) return;

  const sendBtn = document.getElementById('send-btn');
  sendBtn.disabled = true;
  sendBtn.innerHTML = '<i class="spinner-icon refreshing" data-lucide="refresh-cw"></i>';
  createIcons({ icons: { RefreshCw: RefreshIcon } });

  try {
    let finalImageUrl = selectedImageUrl;

    // 1. If we have a file, upload it first
    if (selectedImageFile && !finalImageUrl) {
      const formData = new FormData();
      formData.append('file', selectedImageFile);
      const uploadRes = await fetch(`/admin/upload`, {
        method: 'POST',
        body: formData
      });
      if (uploadRes.ok) {
        const data = await uploadRes.json();
        finalImageUrl = /^https?:\/\//i.test(data.url)
          ? data.url
          : window.location.origin + data.url;
      } else {
        throw new Error('Upload failed');
      }
    }

    // 2. Send the actual message
    const res = await fetch('/admin/send', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        session_id: activeSessionId,
        message: text,
        admin_username: adminUsername,
        reply_to_message_id: replyingToMessageId,
        image_url: finalImageUrl
      })
    });
    
    if (res.ok) {
      input.value = '';
      resizeMessageInput();
      clearReplyState();
      clearImageSelect();
      fetchHistory(activeSessionId);
      fetchChats();
    } else {
      let detail = null;
      try {
        const data = await res.json();
        detail = data?.detail || null;
      } catch {
        detail = null;
      }
      if (detail && detail.code === 'WHATSAPP_24H_WINDOW_CLOSED') {
        // Keep the unsent text visible in the chat, then lock the composer.
        failedSends[activeSessionId] = { text, at: Date.now() };
        input.value = '';
        resizeMessageInput();
        clearReplyState();
        clearImageSelect();
        currentRenderHash = null;
        renderMessages(activeHistory);
        applyWindowClosedState();
        toast('Message not sent: 24-hour window closed');
      } else {
        toast('Failed to send ✗');
      }
    }
  } catch (err) {
    toast(err.message || 'Network error ✗');
  } finally {
    sendBtn.disabled = false;
    sendBtn.innerHTML = '<i data-lucide="send"></i>';
    createIcons({ icons: { Send } });
  }
}

function handleImageSelect(e) {
  const file = e.target.files[0];
  if (!file) return;

  if (file.size > 5 * 1024 * 1024) {
    toast('Image too large (>5MB)');
    return;
  }

  selectedImageFile = file;
  const reader = new FileReader();
  reader.onload = (event) => {
    const previewBar = document.getElementById('image-preview-bar');
    const previewImg = document.getElementById('image-preview-img');
    previewImg.src = event.target.result;
    previewBar.classList.add('active');
  };
  reader.readAsDataURL(file);
}

function clearImageSelect() {
  selectedImageFile = null;
  selectedImageUrl = null;
  document.getElementById('image-input').value = '';
  document.getElementById('image-preview-bar').classList.remove('active');
}

async function toggleAI() {
  if (!activeSessionId) return;
  const isPaused = !document.getElementById('ai-toggle').checked;
  const label = document.getElementById('ai-status-label');
  label.textContent = isPaused ? 'OFF' : 'ON';
  label.className = 'ai-status ' + (isPaused ? 'paused' : 'active');

  try {
    const res = await fetch('/admin/pause', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: activeSessionId, paused: isPaused, admin_username: adminUsername })
    });
    if (res.ok) {
      if (historyCache[activeSessionId]) {
        historyCache[activeSessionId].ai_paused = isPaused;
      }
      setInputLock(!isPaused); // lock when AI ON, unlock when AI OFF
      toast(isPaused ? '🔇 AI paused — you can reply now' : '🤖 AI active — input locked');
      fetchChats();
    }
  } catch {
    toast('Failed to toggle AI');
  }
}


async function submitLeadStatus(status, sessionId = activeSessionId) {
  if (!sessionId) return;
  const isActive = sessionId === activeSessionId;
  const payload = {
    session_id: sessionId,
    status,
    admin_username: adminUsername,
  };
  if (status === 'confirmed') {
    const entered = window.prompt('Amount paid (₹)');
    const value = Number((entered || '').replace(/[,\s₹]/g, ''));
    if (!(value > 0)) {
      if (entered !== null) toast('Enter the amount paid to confirm');
      if (isActive) syncLeadStatusUI(chats.find(c => c.session_id === sessionId)?.lead_status || '');
      return;
    }
    payload.value = value;
  }

  try {
    const res = await fetch('/admin/lead-status', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    if (res.ok) {
      toast(`Status updated to ${(LEAD_STATUS_LABELS[status] || status).toLowerCase()}`);
      // Update local state
      const chat = chats.find(c => c.session_id === sessionId);
      if (chat) {
        chat.lead_status = status;
      }
      if (isActive) syncLeadStatusUI(status);
      renderChatList();
      setTimeout(() => refreshMetaSync(sessionId), 4000);   // the event is sent just after the save
    } else {
      toast('Failed to update status');
      if (isActive) syncLeadStatusUI(chats.find(c => c.session_id === sessionId)?.lead_status || '');
    }
  } catch {
    toast('Failed to update status');
    if (isActive) syncLeadStatusUI(chats.find(c => c.session_id === sessionId)?.lead_status || '');
  }
}

async function updateLeadStatus() {
  if (!activeSessionId) return;
  const status = document.getElementById('lead-status-select').value;
  if (!status) return;

  await submitLeadStatus(status);
}

async function updateSalesOutcome() {
  if (!activeSessionId) return;
  const select = document.getElementById('sales-outcome-select');
  const feedback = document.getElementById('sales-outcome-feedback');
  const outcomeCode = select?.value || '';
  if (!outcomeCode) return;

  select.disabled = true;
  if (feedback) feedback.textContent = 'Saving…';
  try {
    const res = await fetch('/admin/sales-outcome', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        session_id: activeSessionId,
        outcome_code: outcomeCode,
        admin_username: adminUsername,
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Could not save call outcome');

    const chat = chats.find(item => item.session_id === activeSessionId);
    if (chat) chat.sales_outcome = data.outcome;
    const state = data.automation?.state || 'recorded';
    const reason = data.automation?.reason || data.automation?.template_name || '';
    if (feedback) feedback.textContent = reason || state;
    toast(`Call outcome saved · ${state}${reason ? ` — ${reason}` : ''}`);
    renderChatList();
  } catch (error) {
    if (feedback) feedback.textContent = error.message || 'Save failed';
    toast(error.message || 'Failed to save call outcome');
    const chat = chats.find(item => item.session_id === activeSessionId);
    if (select && chat) select.value = chat.sales_outcome?.outcome_code || '';
  } finally {
    if (select) select.disabled = !activeSessionId;
  }
}

async function saveLeadRemark() {
  if (!activeSessionId) return;
  const input = document.getElementById("lead-remark-input");
  const saveBtn = document.getElementById("lead-remark-save");
  if (!input || !saveBtn || saveBtn.disabled) return;
  const remark = input.value.trim();

  saveBtn.disabled = true;
  saveBtn.textContent = "Saving...";

  try {
    const res = await fetch("/admin/lead-remark", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: activeSessionId, remark, admin_username: adminUsername })
    });
    if (res.ok) {
      toast("Remark saved ✓");
      const chat = chats.find(c => c.session_id === activeSessionId);
      if (chat) chat.remark = remark;
      input.value = remark;
      input.dataset.dirty = "false";
      syncRemarkPanel(chat || null);
      setRemarkState("✓ Saved just now", true);
      renderChatList();
    } else {
      toast("Failed to save remark ✗");
      saveBtn.disabled = false;
    }
  } catch {
    toast("Network error ✗");
    saveBtn.disabled = false;
  } finally {
    saveBtn.textContent = "Save remark";
  }
}

// ── OVERFLOW MENU ACTIONS ──────────────────────────────────────────
function toggleOverflowMenu(e) {
  e.stopPropagation();
  const menu = document.getElementById('chat-overflow-menu');
  menu.classList.toggle('hidden');
}

function traceValue(value) {
  if (value === null || value === undefined || value === '') return 'empty';
  if (typeof value === 'object') return JSON.stringify(value, null, 2);
  return String(value);
}

function activeSlots(state) {
  if (!state || typeof state !== 'object') return {};
  const flow = state.active_flow;
  return flow && state.slots ? (state.slots[flow] || {}) : {};
}

function renderSlotChanges(before, after) {
  const previous = activeSlots(before);
  const next = activeSlots(after);
  const keys = [...new Set([...Object.keys(previous), ...Object.keys(next)])];
  const changes = keys.filter(key => JSON.stringify(previous[key]) !== JSON.stringify(next[key]));
  if (!changes.length) return '<p class="trace-empty">No slot changes in this turn.</p>';
  return `<div class="trace-slots">${changes.map(key => `
    <div class="trace-slot">
      <span>${escapeHtml(key)}</span>
      <code>${escapeHtml(traceValue(previous[key]))}</code>
      <i data-lucide="arrow-right"></i>
      <code>${escapeHtml(traceValue(next[key]))}</code>
    </div>`).join('')}</div>`;
}

function renderTraceJson(title, value, open = false) {
  return `<details class="trace-details" ${open ? 'open' : ''}>
    <summary>${escapeHtml(title)}</summary>
    <pre>${escapeHtml(JSON.stringify(value || {}, null, 2))}</pre>
  </details>`;
}

function formatTraceTime(value) {
  const date = parseMessageTimestamp(value);
  if (!date) return 'Unknown time';
  return date.toLocaleString('en-IN', {
    timeZone: 'Asia/Kolkata',
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  });
}

function renderTurnTraces(traces) {
  const modal = document.getElementById('turn-trace-modal');
  const body = document.getElementById('turn-trace-list');
  modal.classList.remove('hidden');
  if (!traces.length) {
    body.innerHTML = '<div class="trace-empty">No traces have been recorded for this conversation yet.</div>';
    return;
  }
  body.innerHTML = traces.map((trace, index) => {
    const decision = trace.decision || {};
    const tool = trace.tool_output || {};
    return `<article class="trace-card">
      <div class="trace-card-header">
        <span>Turn ${index + 1}</span>
        <time>${escapeHtml(formatTraceTime(trace.created_at))}</time>
      </div>
      <div class="trace-badges">
        <span>${escapeHtml(decision.next_action || 'no decision')}</span>
        <span>${escapeHtml(trace.response_mode || 'unknown')}</span>
        <span>${escapeHtml(trace.persistence_status || 'not saved')}</span>
      </div>
      <p class="trace-message"><strong>Guest</strong> ${escapeHtml(trace.user_message || '')}</p>
      <section class="trace-section"><h4>Slot changes</h4>${renderSlotChanges(trace.state_before, trace.state_after)}</section>
      <section class="trace-section"><h4>Decision</h4><p>${escapeHtml(decision.resolved_intent || 'unknown')} | missing: ${escapeHtml(decision.missing_slot || 'none')}</p></section>
      ${renderTraceJson('NLU parser output', trace.nlu_output, true)}
      ${renderTraceJson('Proposed slot updates', decision.proposed_slot_updates || trace.proposed_slot_updates)}
      ${renderTraceJson('Slot update validation', decision.slot_update_validation || trace.slot_update_validation)}
      ${renderTraceJson('Response directive', decision.response_directive)}
      ${renderTraceJson('Tool activity and result', tool)}
      ${renderTraceJson('State before', trace.state_before)}
      ${renderTraceJson('State after merge', trace.state_after)}
      ${renderTraceJson('State persisted', trace.persisted_state)}
      ${trace.error ? `<p class="trace-error">${escapeHtml(trace.error)}</p>` : ''}
    </article>`;
  }).join('');
  createIcons({ icons: { ArrowRight, Download } });
}

async function openTurnTrace() {
  if (!activeSessionId) return;
  document.getElementById('chat-overflow-menu').classList.add('hidden');
  document.getElementById('turn-trace-modal').classList.remove('hidden');
  await refreshTurnTrace();
}

async function refreshTurnTrace() {
  if (!activeSessionId) return;
  const body = document.getElementById('turn-trace-list');
  const refreshButton = document.getElementById('turn-trace-refresh-btn');
  refreshButton.disabled = true;
  refreshButton.classList.add('is-loading');
  body.innerHTML = '<div class="trace-empty">Loading turn trace...</div>';
  try {
    const params = new URLSearchParams({ admin_username: adminUsername, limit: '80' });
    const response = await fetch(`/admin/turn-traces/${encodeURIComponent(activeSessionId)}?${params}`);
    if (!response.ok) throw new Error('Trace request failed');
    const data = await response.json();
    renderTurnTraces(data.traces || []);
  } catch (error) {
    body.innerHTML = '<div class="trace-empty">Unable to load the turn trace.</div>';
  } finally {
    refreshButton.disabled = false;
    refreshButton.classList.remove('is-loading');
  }
}

function traceExportFilename(sessionId) {
  const safeSessionId = String(sessionId || 'conversation')
    .replace(/[^a-z0-9_-]+/gi, '_')
    .replace(/^_+|_+$/g, '')
    .slice(0, 100) || 'conversation';
  const timestamp = new Date().toLocaleString('sv-SE', {
    timeZone: 'Asia/Kolkata',
    year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', second: '2-digit',
    hour12: false,
  }).replace(/[ :]/g, '-');
  return `turn-trace_${safeSessionId}_${timestamp}_IST.json`;
}

async function exportTurnTrace() {
  if (!activeSessionId) return;
  const button = document.getElementById('turn-trace-export-btn');
  button.disabled = true;
  button.classList.add('is-loading');
  try {
    const params = new URLSearchParams({ admin_username: adminUsername });
    const response = await fetch(`/admin/turn-traces-export/${encodeURIComponent(activeSessionId)}?${params}`);
    if (!response.ok) throw new Error('Trace export failed');
    const exportData = await response.json();
    const blob = new Blob([JSON.stringify(exportData, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = traceExportFilename(activeSessionId);
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  } catch (error) {
    window.alert('Unable to export the complete turn trace.');
  } finally {
    button.disabled = false;
    button.classList.remove('is-loading');
  }
}

function closeTurnTrace() {
  document.getElementById('turn-trace-modal').classList.add('hidden');
}

// ---------------------------------------------------------------------------
// Call brief
//
// One server-generated object (/admin/lead-brief) feeds BOTH the Lead details
// panel and Copy Summary. Both go through buildBriefSections(), so what the
// salesperson reads on screen is exactly what gets copied.
// ---------------------------------------------------------------------------
const leadBriefs = {}; // sessionId -> { status, data, lastUpdated }
const leadBriefRequests = {}; // sessionId -> in-flight promise

function isLeadBriefFresh(entry) {
  if (!entry || entry.status !== 'ready' || !entry.data) return false;
  return !activeSessionLastUpdated || entry.lastUpdated === activeSessionLastUpdated;
}

function loadLeadBrief(sessionId, { force = false } = {}) {
  if (!sessionId) return Promise.resolve(null);
  const existing = leadBriefs[sessionId];
  if (!force && isLeadBriefFresh(existing)) return Promise.resolve(existing);
  if (leadBriefRequests[sessionId]) return leadBriefRequests[sessionId];

  leadBriefs[sessionId] = { status: 'loading', data: existing?.data || null, lastUpdated: existing?.lastUpdated || null };
  if (activeSessionId === sessionId) renderLeadBrief();

  const request = (async () => {
    try {
      const url = new URL(`/admin/lead-brief/${sessionId}`, window.location.origin);
      if (adminUsername) url.searchParams.set('admin_username', adminUsername);
      if (force) url.searchParams.set('refresh', 'true');
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 40000);
      let res;
      try {
        res = await fetch(url.toString(), { signal: controller.signal });
      } finally {
        clearTimeout(timer);
      }
      if (!res.ok) throw new Error(`Brief request failed (${res.status})`);
      const data = await res.json();
      leadBriefs[sessionId] = { status: 'ready', data, lastUpdated: data.last_updated || null };
    } catch (error) {
      console.error('loadLeadBrief failed:', error);
      const previous = leadBriefs[sessionId];
      leadBriefs[sessionId] = { status: 'error', data: previous?.data || null, lastUpdated: previous?.lastUpdated || null };
    } finally {
      delete leadBriefRequests[sessionId];
      if (activeSessionId === sessionId) renderLeadBrief();
    }
    return leadBriefs[sessionId];
  })();
  leadBriefRequests[sessionId] = request;
  return request;
}

// Sections are built once on the server (leads/brief.py build_sections) and shared by
// the panel, Copy Summary and the sales email.
function buildBriefSections(entry) {
  const sections = entry && entry.data && entry.data.sections;
  return Array.isArray(sections) ? sections : [];
}

function briefFreshnessLabel(entry) {
  const payload = entry && entry.data;
  const brief = payload && payload.brief;
  if (!brief) return '';
  if (payload.stale) return 'Showing an earlier version';
  if (brief.degraded) return 'Basic details only';
  const generated = Date.parse(brief.generated_at || '');
  if (Number.isNaN(generated)) return '';
  const minutes = Math.max(0, Math.round((Date.now() - generated) / 60000));
  if (minutes < 1) return 'Updated just now';
  if (minutes < 60) return `Updated ${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `Updated ${hours} h ago`;
  return `Updated ${Math.round(hours / 24)} d ago`;
}

function renderBriefSectionHtml(section) {
  let body = '';
  if (section.rows) {
    body = `<dl class="brief-rows">${section.rows
      .map(([label, value]) => `<div><dt>${escapeHtml(label)}</dt><dd>${escapeHtml(value)}</dd></div>`)
      .join('')}</dl>`;
  } else if (section.items) {
    body = `<ul class="brief-list">${section.items.map(item => `<li>${escapeHtml(item)}</li>`).join('')}</ul>`;
  } else {
    body = `<p class="brief-text">${escapeHtml(section.text || '')}</p>`;
  }
  return `<div class="brief-section" data-section="${escapeHtml(section.key)}"><h3>${escapeHtml(section.title)}</h3>${body}</div>`;
}

function renderLeadBrief() {
  const host = document.getElementById('lead-brief');
  if (!host) return;
  const entry = activeSessionId ? leadBriefs[activeSessionId] : null;
  const busy = !!(entry && entry.status === 'loading');
  const meta = entry ? briefFreshnessLabel(entry) : '';

  let body = '';
  const sections = buildBriefSections(entry);
  if (sections.length) {
    body = sections.map(renderBriefSectionHtml).join('');
  } else if (!entry) {
    body = '<p class="brief-state">Tap refresh to prepare the brief.</p>';
  } else if (busy) {
    body = '<p class="brief-state">Preparing brief…</p>';
  } else if (entry && entry.status === 'error') {
    body = '<p class="brief-state">Couldn’t prepare the brief. Tap refresh to try again.</p>';
  } else if (entry && entry.data && entry.data.brief && entry.data.brief.empty) {
    body = '<p class="brief-state">No guest messages yet.</p>';
  } else if (entry && entry.data) {
    body = '<p class="brief-state">Not enough in the chat to summarise yet.</p>';
  }

  host.classList.toggle('is-busy', busy);
  host.innerHTML = `
    <div class="lead-label-row">
      <p class="lead-label">Lead brief</p>
      <span class="brief-meta">${escapeHtml(busy ? 'Updating…' : meta)}</span>
      <button type="button" class="brief-refresh" data-brief-refresh aria-label="Refresh lead brief" ${busy ? 'disabled' : ''}>
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M21 12a9 9 0 1 1-2.64-6.36"/><path d="M21 3v6h-6"/></svg>
      </button>
    </div>
    ${body}`;
}

// A short WhatsApp-friendly message for the sales team. The server picks the fields.
function composeLeadSummaryText(entry, chat) {
  const phone = getDisplayName(chat);
  const name = getGuestName(chat);
  const status = chat.lead_status ? chat.lead_status.replace(/_/g, ' ') : 'new';
  const summary = (entry && entry.data && entry.data.summary) || { service: '', rows: [] };
  const lines = [
    name ? `📋 *${name}*  |  ${phone}` : `📋 *${phone}*`,
    [`*${status.charAt(0).toUpperCase()}${status.slice(1)}*`, summary.service].filter(Boolean).join(' · '),
  ];
  if (summary.rows.length) lines.push('', ...summary.rows.map(([label, value]) => `${label}: ${value}`));
  if (chat.remark) lines.push(`Note: ${chat.remark}`);
  return lines.join('\n');
}

// Resolves to the summary text, or throws if no brief could be prepared.
async function prepareLeadSummaryText() {
  const sessionId = activeSessionId;
  const chat = chats.find(c => c.session_id === sessionId);
  if (!chat) throw new Error('No active chat');
  if (!isLeadBriefFresh(leadBriefs[sessionId])) toast('Preparing summary…');
  const entry = await loadLeadBrief(sessionId);
  if (!entry || !entry.data) throw new Error('Brief unavailable');
  return composeLeadSummaryText(entry, chat);
}

async function copyLeadSummary() {
  const menu = document.getElementById('chat-overflow-menu');
  let textPromise;
  try {
    textPromise = prepareLeadSummaryText();
    textPromise.catch(() => {}); // surfaced below
    // Safari only allows the clipboard write inside the tap, so hand it the pending text.
    if (navigator.clipboard && navigator.clipboard.write && typeof ClipboardItem !== 'undefined') {
      await navigator.clipboard.write([
        new ClipboardItem({ 'text/plain': textPromise.then(text => new Blob([text], { type: 'text/plain' })) }),
      ]);
    } else {
      await navigator.clipboard.writeText(await textPromise);
    }
    toast('Summary copied to clipboard 📋');
    menu.classList.add('hidden');
  } catch (err) {
    console.error('copyLeadSummary failed:', err);
    toast('Couldn’t copy the summary. Please try again.');
  }
}

function getActivePhoneNumber() {
  const chat = chats.find(c => c.session_id === activeSessionId);
  if (!chat) return '';
  const { channelPart } = parseSessionId(chat.session_id);
  const digits = channelPart.startsWith('wa_')
    ? channelPart.slice(3).replace(/\D/g, '')
    : channelPart.replace(/\D/g, '');
  if (digits.length < 10) return '';
  return digits;
}

async function copyPhoneNumber() {
  const phone = getActivePhoneNumber();
  if (!phone) {
    toast('Phone number unavailable for this lead');
    document.getElementById('chat-overflow-menu').classList.add('hidden');
    return;
  }
  try {
    await navigator.clipboard.writeText('+' + phone);
    toast('Phone number copied');
  } catch {
    toast('Failed to copy phone number');
  }
  document.getElementById('chat-overflow-menu').classList.add('hidden');
}

function messageOnWhatsApp() {
  const phone = getActivePhoneNumber();
  if (!phone) {
    toast('WhatsApp messaging available only for phone leads');
    document.getElementById('chat-overflow-menu').classList.add('hidden');
    return;
  }
  window.open(`https://wa.me/${phone}`, '_blank');
  document.getElementById('chat-overflow-menu').classList.add('hidden');
}

function callLead() {
  const phone = getActivePhoneNumber();
  if (!phone) {
    toast('Phone call unavailable for this lead');
    document.getElementById('chat-overflow-menu').classList.add('hidden');
    return;
  }
  window.open(`tel:+${phone}`, '_self');
  document.getElementById('chat-overflow-menu').classList.add('hidden');
}

// ── POLLING ────────────────────────────────────────────────────────
function startPolling() {
  if (pollTimer) clearInterval(pollTimer);
  if (document.hidden) return;
  
  pollTimer = setInterval(async () => {
    await fetchChats();
    if (activeSessionId) {
      const activeChat = chats.find(c => c.session_id === activeSessionId);
      const serverLastUpdated = activeChat ? activeChat.last_updated : null;
      if (serverLastUpdated && serverLastUpdated !== activeSessionLastUpdated) {
        console.log(`[Polling] Active chat updated on server (${serverLastUpdated} vs local ${activeSessionLastUpdated}). Fetching history...`);
        fetchHistory(activeSessionId);
      }
    }
  }, 25000);
}

document.addEventListener("visibilitychange", () => {
  if (document.hidden) {
    console.log("[Polling] Tab hidden. Pausing poll Timer.");
    if (pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
  } else {
    console.log("[Polling] Tab visible. Resuming poll Timer.");
    startPolling();
    if (adminUsername) fetchChats();
  }
});

// ── REPLY THREAD STATE ─────────────────────────────────────────────
window.setReplyState = (msgId, text) => {
  replyingToMessageId = msgId;
  replyingToText = text;

  const previewBox = document.getElementById('reply-preview');
  const previewText = document.getElementById('reply-preview-text');

  previewText.textContent = text.length > 60 ? text.substring(0, 60) + '...' : text;
  previewBox.classList.add('active');

  const input = document.getElementById('msg-input');
  input.focus();
};

window.clearReplyState = () => {
  replyingToMessageId = null;
  replyingToText = '';
  document.getElementById('reply-preview').classList.remove('active');
};

document.getElementById('reply-cancel-btn').addEventListener('click', () => {
  window.clearReplyState();
});

// ── HELPERS ───────────────────────────────────────────────────────
function formatTime(ts) {
  if (!ts || ts === 'Never') return '';
  try {
    let tsSafe = typeof ts === 'string' ? ts.replace(' ', 'T') : String(ts);
    // If it doesn't already have 'Z' or offset, append 'Z' so it's treated as UTC (server time)
    if (!tsSafe.endsWith('Z') && !tsSafe.includes('+')) {
      tsSafe += 'Z';
    }
    const d = new Date(tsSafe);
    if (isNaN(d.valueOf())) return ''; // Avoid returning "NaNm"

    const now = new Date();
    const diff = Math.floor((now - d) / 60000);
    if (diff < 0) return 'now'; // Catch minor clock drifts
    if (diff < 1) return 'now';
    if (diff < 60) return `${diff}m`;
    if (diff < 1440) return `${Math.floor(diff / 60)}h`;
    return d.toLocaleDateString('en-IN', { day: 'numeric', month: 'short' });
  } catch { return ''; }
}

/** Formats a message-level timestamp as HH:MM (local device time zone). */
function parseMessageTimestamp(ts) {
  if (!ts) return null;
  try {
    let tsSafe = typeof ts === 'string' ? ts.replace(' ', 'T') : String(ts);
    if (!tsSafe.endsWith('Z') && !tsSafe.includes('+')) tsSafe += 'Z';
    const d = new Date(tsSafe);
    return isNaN(d.valueOf()) ? null : d;
  } catch { return null; }
}

function formatMsgTime(ts) {
  const d = parseMessageTimestamp(ts);
  if (!d) return '';
  try {
    return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  } catch { return ''; }
}

function getMessageDateKey(ts) {
  const d = parseMessageTimestamp(ts);
  if (!d) return '';
  try {
    const year = d.getFullYear();
    const month = String(d.getMonth() + 1).padStart(2, '0');
    const day = String(d.getDate()).padStart(2, '0');
    return `${year}-${month}-${day}`;
  } catch { return ''; }
}

function formatMessageDateSeparator(ts) {
  const d = parseMessageTimestamp(ts);
  if (!d) return '';
  try {
    const now = new Date();
    const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    const target = new Date(d.getFullYear(), d.getMonth(), d.getDate());
    const diffDays = Math.round((today - target) / 86400000);
    if (diffDays === 0) return 'Today';
    if (diffDays === 1) return 'Yesterday';
    return d.toLocaleDateString('en-IN', { day: 'numeric', month: 'long', year: 'numeric' });
  } catch { return ''; }
}

function clearReplyState() {
  replyingToMessageId = null;
  replyingToText = '';
}

function getStatusEmoji(status) {
  const map = {
    in_progress: '💬',
    interested: '👀',
    qualified: '✅',
    confirmed: '🎉',
    junk: '🗑️'
  };
  return map[status] || '';
}

function escapeHtml(s) {
  return String(s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;')
    .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

let toastTimer = null;
function hideToastImmediately() {
  const el = document.getElementById('toast');
  if (el) {
    el.classList.remove('show');
    el.textContent = '';
  }
  if (toastTimer) {
    clearTimeout(toastTimer);
    toastTimer = null;
  }
}

function toast(msg) {
  let el = document.getElementById('toast');
  if (!el) {
    el = document.createElement('div');
    el.id = 'toast';
    document.body.appendChild(el);
  }
  el.textContent = msg;
  el.classList.add('show');
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove('show'), 2500);
}

// ── RUN ───────────────────────────────────────────────────────────
window.addEventListener('pageshow', hideToastImmediately);
window.addEventListener('pagehide', hideToastImmediately);
document.addEventListener('visibilitychange', () => {
  if (document.hidden) hideToastImmediately();
});
document.addEventListener('DOMContentLoaded', init);
