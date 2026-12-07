// Luxe Salon & Spa — Management Console Controller (Live Vapi & Bookings)

const State = {
  currentView: 'view-overview',
  appointments: { page: 1, pageSize: 20, total: 0, query: '', status: '', dateFilter: '', items: [] },
  callLogs: { page: 1, pageSize: 20, total: 0, query: '', items: [] },
  vapi: { instance: null, active: false, publicKey: '', assistantId: '' },
  autoRefreshTimer: null
};

document.addEventListener('DOMContentLoaded', () => {
  setHeaderPeriod();
  initNav();
  initAppointments();
  initCallLogs();
  initDrawer();
  initVapiSettingsModal();

  refreshCurrentView();
  loadSystemHealth();

  // Keep dashboard live every 30 seconds
  State.autoRefreshTimer = setInterval(() => {
    refreshCurrentView();
    loadSystemHealth();
  }, 30000);
});

function setHeaderPeriod(isoTimestamp) {
  const el = document.getElementById('page-period');
  if (!el) return;
  const dateObj = isoTimestamp ? new Date(isoTimestamp) : new Date();
  if (Number.isNaN(dateObj.getTime())) return;
  el.textContent = dateObj.toLocaleDateString(undefined, {
    weekday: 'long',
    month: 'short',
    day: 'numeric',
    year: 'numeric'
  });
}

function showToast(message) {
  const toast = document.getElementById('toast');
  if (!toast) return;
  toast.textContent = message;
  toast.classList.add('show');
  clearTimeout(toast._timer);
  toast._timer = setTimeout(() => toast.classList.remove('show'), 2800);
}

// --- Navigation ---
function initNav() {
  document.querySelectorAll('.nav-item').forEach(item => {
    item.addEventListener('click', (e) => {
      const target = e.currentTarget.getAttribute('data-target');
      switchView(target);
    });
  });

  document.getElementById('btn-refresh').addEventListener('click', () => {
    refreshCurrentView();
    loadSystemHealth();
  });

  const viewAllBtn = document.getElementById('btn-view-all-appts');
  if (viewAllBtn) {
    viewAllBtn.addEventListener('click', () => switchView('view-appointments'));
  }
}

function switchView(viewId) {
  State.currentView = viewId;

  document.querySelectorAll('.nav-item').forEach(el => el.classList.remove('active'));
  const activeNav = document.querySelector(`.nav-item[data-target="${viewId}"]`);
  if (activeNav) activeNav.classList.add('active');

  document.querySelectorAll('.view-section').forEach(sec => sec.classList.remove('active'));
  const targetSection = document.getElementById(viewId);
  if (targetSection) targetSection.classList.add('active');

  const titleMap = {
    'view-overview': 'Overview',
    'view-appointments': 'Appointments',
    'view-call-logs': 'Call Logs'
  };
  document.getElementById('page-title').textContent = titleMap[viewId] || 'Overview';

  refreshCurrentView();
}

function refreshCurrentView() {
  if (State.currentView === 'view-overview') {
    loadLiveOverview();
    loadRecentAppointments();
  } else if (State.currentView === 'view-appointments') {
    loadAppointments();
  } else if (State.currentView === 'view-call-logs') {
    loadCallLogs();
  }
}

// --- System Health ---
async function loadSystemHealth() {
  const dotEl = document.getElementById('desk-status-dot');
  const textEl = document.getElementById('desk-status-text');
  const wrapEl = document.getElementById('desk-status');
  if (!dotEl || !textEl) return;

  try {
    const res = await fetch('/health');
    const health = await res.json();
    if (!res.ok || health.status !== 'ok') {
      dotEl.className = 'status-dot degraded';
      textEl.textContent = 'System degraded';
      if (wrapEl) wrapEl.title = `Database: ${health.database || 'unreachable'}`;
    } else if (dotEl.classList.contains('degraded')) {
      dotEl.classList.remove('degraded');
    }
  } catch {
    dotEl.className = 'status-dot degraded';
    textEl.textContent = 'Connection lost';
    if (wrapEl) wrapEl.title = 'Unable to reach backend health endpoint';
  }
}

// --- Overview View ---
async function loadLiveOverview() {
  const chartEl = document.getElementById('weekly-chart');
  const breakdownEl = document.getElementById('service-breakdown');
  const hoursNoteEl = document.getElementById('salon-hours-note');

  try {
    const res = await fetch('/dashboard_api/overview');
    if (!res.ok) throw new Error('Failed to fetch live overview');
    const data = await res.json();

    if (data.salon) {
      const brandEl = document.getElementById('brand-title');
      if (brandEl && data.salon.name) {
        brandEl.textContent = data.salon.name;
        document.title = `${data.salon.name} — Management Console`;
      }
      if (hoursNoteEl) {
        hoursNoteEl.textContent = `${data.salon.hours_summary} (${data.salon.timezone}). Voice bookings sync automatically.`;
      }

      const dotEl = document.getElementById('desk-status-dot');
      const textEl = document.getElementById('desk-status-text');
      const wrapEl = document.getElementById('desk-status');
      if (dotEl && textEl && !dotEl.classList.contains('degraded')) {
        dotEl.className = `status-dot ${data.salon.is_open_now ? 'positive' : 'closed'}`;
        textEl.textContent = data.salon.is_open_now ? 'Voice desk open' : 'Voice desk closed';
        if (wrapEl) wrapEl.title = `${data.salon.hours_summary} (${data.salon.timezone})`;
      }
    }

    if (data.system?.synced_at) {
      setHeaderPeriod(data.system.synced_at);
    }

    if (data.system?.vapi_public_key && data.system?.vapi_assistant_id) {
      initVapiWebButton(data.system.vapi_public_key, data.system.vapi_assistant_id);
    }

    if (data.metrics) {
      document.getElementById('metric-today').textContent = data.metrics.today_bookings;
      document.getElementById('metric-upcoming').textContent = data.metrics.upcoming_bookings;
      document.getElementById('metric-confirmed').textContent = data.metrics.confirmed_bookings;
      document.getElementById('metric-total').textContent = data.metrics.total_bookings;
    }

    renderWeeklyChart(chartEl, data.weekly_distribution || []);
    renderServiceBreakdown(breakdownEl, data.service_breakdown || []);
  } catch (err) {
    console.error(err);
    ['metric-today', 'metric-upcoming', 'metric-confirmed', 'metric-total'].forEach(id => {
      const el = document.getElementById(id);
      if (el) el.textContent = '—';
    });
    if (hoursNoteEl) {
      hoursNoteEl.textContent = 'Unable to load live salon schedule. Select Refresh to try again.';
    }
    if (chartEl) chartEl.innerHTML = '<div class="empty-state">Could not load schedule cadence. Select Refresh to try again.</div>';
    if (breakdownEl) breakdownEl.innerHTML = '<div class="empty-state">Could not load treatment mix. Select Refresh to try again.</div>';
  }
}

function renderWeeklyChart(container, daysData) {
  if (!container) return;
  if (!Array.isArray(daysData) || daysData.length === 0) {
    container.innerHTML = '<div class="empty-state">No schedule data available.</div>';
    return;
  }

  const openCounts = daysData.filter(d => !d.is_closed).map(d => d.count);
  const maxCount = Math.max(...openCounts, 1);

  container.innerHTML = `
    <div class="bar-chart">
      ${daysData.map(item => {
        const isClosed = Boolean(item.is_closed);
        const count = Number(item.count || 0);
        const isPeak = !isClosed && count > 0 && count === Math.max(...openCounts);
        const heightPct = isClosed ? 10 : Math.max(Math.round((count / maxCount) * 100), count > 0 ? 18 : 6);
        const titleAttr = isClosed
          ? `${escapeHtml(item.day)}: Closed`
          : `${escapeHtml(item.day)}: ${count} bookings (${escapeHtml(item.open || '')}–${escapeHtml(item.close || '')})`;
        return `
          <div class="bar-col" title="${titleAttr}">
            <div class="bar-track">
              <div class="bar-count">${isClosed ? 'Closed' : count}</div>
              <div class="bar-fill ${isPeak ? 'peak' : ''} ${isClosed ? 'closed' : ''}" style="height: ${heightPct}%"></div>
            </div>
            <div class="bar-day ${isClosed ? 'closed' : ''}">${escapeHtml(item.day)}</div>
          </div>
        `;
      }).join('')}
    </div>
  `;
}

function renderServiceBreakdown(container, items) {
  if (!container) return;
  if (!Array.isArray(items) || items.length === 0) {
    container.innerHTML = '<div class="empty-state">No bookings recorded yet.</div>';
    return;
  }

  const topItems = items.slice(0, 6);

  container.innerHTML = topItems.map(item => `
    <div class="breakdown-item">
      <div class="breakdown-row">
        <span class="breakdown-name">${escapeHtml(item.service)}</span>
        <span class="breakdown-count">${item.count} (${item.percentage}%)</span>
      </div>
      <div class="breakdown-bar-bg">
        <div class="breakdown-bar-fill" style="width: ${item.percentage}%"></div>
      </div>
    </div>
  `).join('');
}

async function loadRecentAppointments() {
  const tbody = document.getElementById('tbody-recent');
  tbody.innerHTML = '<tr><td colspan="5" class="loading-cell"><div class="spinner"></div></td></tr>';

  try {
    const res = await fetch('/bookings?page=1&page_size=5');
    if (!res.ok) throw new Error('Failed to fetch recent bookings');
    const data = await res.json();

    if (!data.items || data.items.length === 0) {
      tbody.innerHTML = '<tr><td colspan="5" class="empty-state">No recent appointments yet.</td></tr>';
      return;
    }

    tbody.innerHTML = data.items.map(b => `
      <tr>
        <td>
          <div class="cell-primary tabular">${formatDate(b.requested_date)}</div>
          <div class="cell-sub tabular">${formatTime(b.requested_time)}</div>
        </td>
        <td class="cell-primary">${escapeHtml(b.customer_name || 'Walk-in client')}</td>
        <td class="capitalize">${escapeHtml(b.service)}</td>
        <td><span class="status-badge ${escapeHtml(b.status)}">${escapeHtml(b.status)}</span></td>
        <td class="cell-actions">${renderBookingActions(b)}</td>
      </tr>
    `).join('');
  } catch (err) {
    console.error(err);
    tbody.innerHTML = '<tr><td colspan="5" class="empty-state text-negative">Could not load recent appointments. Select Refresh to try again.</td></tr>';
  }
}

// --- Appointments View ---
function initAppointments() {
  document.getElementById('btn-appt-prev').addEventListener('click', () => {
    if (State.appointments.page > 1) {
      State.appointments.page--;
      loadAppointments();
    }
  });

  document.getElementById('btn-appt-next').addEventListener('click', () => {
    const maxPage = Math.ceil(State.appointments.total / State.appointments.pageSize);
    if (State.appointments.page < maxPage) {
      State.appointments.page++;
      loadAppointments();
    }
  });

  document.querySelectorAll('.filter-tab').forEach(tab => {
    tab.addEventListener('click', (e) => {
      document.querySelectorAll('.filter-tab').forEach(t => t.classList.remove('active'));
      e.currentTarget.classList.add('active');
      State.appointments.status = e.currentTarget.getAttribute('data-status') || '';
      State.appointments.page = 1;
      loadAppointments();
    });
  });

  const datePicker = document.getElementById('filter-date-picker');
  document.querySelectorAll('.scope-btn').forEach(btn => {
    btn.addEventListener('click', (e) => {
      document.querySelectorAll('.scope-btn').forEach(b => b.classList.remove('active'));
      e.currentTarget.classList.add('active');
      if (datePicker) datePicker.value = '';
      State.appointments.dateFilter = e.currentTarget.getAttribute('data-date-scope') || '';
      State.appointments.page = 1;
      loadAppointments();
    });
  });

  if (datePicker) {
    datePicker.addEventListener('change', (e) => {
      document.querySelectorAll('.scope-btn').forEach(b => b.classList.remove('active'));
      State.appointments.dateFilter = e.target.value || '';
      State.appointments.page = 1;
      loadAppointments();
    });
  }

  let searchTimeout;
  document.getElementById('search-appointments').addEventListener('input', (e) => {
    clearTimeout(searchTimeout);
    State.appointments.query = e.target.value.trim();
    State.appointments.page = 1;
    searchTimeout = setTimeout(loadAppointments, 250);
  });

  const exportBtn = document.getElementById('btn-export-csv');
  if (exportBtn) {
    exportBtn.addEventListener('click', exportAppointmentsCsv);
  }
}

async function loadAppointments() {
  const tbody = document.getElementById('tbody-appointments');
  tbody.innerHTML = '<tr><td colspan="7" class="loading-cell"><div class="spinner"></div></td></tr>';

  try {
    const { page, pageSize, status, query, dateFilter } = State.appointments;
    const params = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
    if (status) params.set('status', status);
    if (dateFilter) params.set('date_filter', dateFilter);
    if (query) params.set('q', query);

    const res = await fetch(`/bookings?${params.toString()}`);
    if (!res.ok) throw new Error('Failed to fetch bookings');
    const data = await res.json();

    State.appointments.total = data.total;
    State.appointments.items = data.items || [];
    updatePagination('appointments', data.page, data.total, data.page_size, 'btn-appt-prev', 'btn-appt-next');

    const items = State.appointments.items;
    if (items.length === 0) {
      tbody.innerHTML = '<tr><td colspan="7" class="empty-state">No appointments match the current filter.</td></tr>';
      return;
    }

    tbody.innerHTML = items.map(b => `
      <tr>
        <td>
          <div class="cell-primary tabular">${formatDate(b.requested_date)}</div>
          <div class="cell-sub tabular">${formatTime(b.requested_time)}</div>
        </td>
        <td class="cell-primary">${escapeHtml(b.customer_name || 'Walk-in client')}</td>
        <td class="text-secondary tabular">${escapeHtml(b.caller_number)}</td>
        <td class="capitalize">${escapeHtml(b.service)}</td>
        <td><span class="status-badge ${escapeHtml(b.status)}">${escapeHtml(b.status)}</span></td>
        <td class="text-muted tabular">${formatDateTime(b.created_at)}</td>
        <td class="cell-actions">${renderBookingActions(b)}</td>
      </tr>
    `).join('');
  } catch (err) {
    console.error(err);
    tbody.innerHTML = '<tr><td colspan="7" class="empty-state text-negative">Could not load appointments. Select Refresh to try again.</td></tr>';
  }
}

function renderBookingActions(b) {
  const confirmBtn = b.status === 'pending'
    ? `<button type="button" class="btn btn-secondary btn-sm" onclick="updateBookingStatus('${escapeHtml(b.id)}', 'confirmed')">Confirm</button>`
    : '';
  const cancelBtn = b.status !== 'cancelled'
    ? `<button type="button" class="btn btn-danger-ghost btn-sm" onclick="updateBookingStatus('${escapeHtml(b.id)}', 'cancelled')">Cancel</button>`
    : '<span class="text-muted">Cancelled</span>';

  return `<div class="row-actions">${confirmBtn}${cancelBtn}</div>`;
}

async function updateBookingStatus(bookingId, newStatus) {
  try {
    const res = await fetch(`/bookings/${encodeURIComponent(bookingId)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ status: newStatus })
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || 'Could not update booking');
    }
    showToast(newStatus === 'confirmed' ? 'Booking confirmed' : 'Booking cancelled');
    refreshCurrentView();
    if (State.currentView !== 'view-overview') loadLiveOverview();
  } catch (err) {
    showToast(err.message || 'Update failed');
  }
}

function exportAppointmentsCsv() {
  const items = State.appointments.items || [];
  if (items.length === 0) {
    showToast('No appointments to export');
    return;
  }
  const headers = ['Date', 'Time', 'Client', 'Phone', 'Service', 'Status', 'Created'];
  const rows = items.map(b => [
    b.requested_date,
    formatTime(b.requested_time),
    b.customer_name || 'Walk-in client',
    b.caller_number,
    b.service,
    b.status,
    b.created_at
  ]);
  const csv = [headers, ...rows]
    .map(row => row.map(v => `"${String(v ?? '').replace(/"/g, '""')}"`).join(','))
    .join('\n');

  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `appointments-${new Date().toISOString().slice(0, 10)}.csv`;
  a.click();
  URL.revokeObjectURL(url);
  showToast('Exported CSV');
}

// --- Call Logs View ---
function initCallLogs() {
  document.getElementById('btn-call-prev').addEventListener('click', () => {
    if (State.callLogs.page > 1) {
      State.callLogs.page--;
      loadCallLogs();
    }
  });

  document.getElementById('btn-call-next').addEventListener('click', () => {
    const maxPage = Math.ceil(State.callLogs.total / State.callLogs.pageSize);
    if (State.callLogs.page < maxPage) {
      State.callLogs.page++;
      loadCallLogs();
    }
  });

  const searchCalls = document.getElementById('search-calls');
  if (searchCalls) {
    searchCalls.addEventListener('input', (e) => {
      State.callLogs.query = e.target.value.trim().toLowerCase();
      renderCallLogsRows();
    });
  }
}

async function loadCallLogs() {
  const tbody = document.getElementById('tbody-calls');
  tbody.innerHTML = '<tr><td colspan="7" class="loading-cell"><div class="spinner"></div></td></tr>';

  try {
    const { page, pageSize } = State.callLogs;
    const res = await fetch(`/call-logs?page=${page}&page_size=${pageSize}`);
    if (!res.ok) throw new Error('Failed to fetch call logs');
    const data = await res.json();

    State.callLogs.total = data.total;
    State.callLogs.items = data.items || [];
    updatePagination('calls', data.page, data.total, data.page_size, 'btn-call-prev', 'btn-call-next');
    updateCallsSummary(State.callLogs.items, data.total);
    renderCallLogsRows();
  } catch (err) {
    console.error(err);
    tbody.innerHTML = '<tr><td colspan="7" class="empty-state text-negative">Could not load call history. Select Refresh to try again.</td></tr>';
  }
}

function updateCallsSummary(items, totalCount) {
  const totalEl = document.getElementById('calls-stat-total');
  const bookedEl = document.getElementById('calls-stat-booked');
  const avgEl = document.getElementById('calls-stat-avg');
  if (!totalEl) return;

  totalEl.textContent = totalCount;
  const bookedCount = items.filter(c => Boolean(c.booking)).length;
  bookedEl.textContent = bookedCount;

  const durations = items.map(c => c.duration_seconds).filter(d => typeof d === 'number' && d > 0);
  if (durations.length === 0) {
    avgEl.textContent = '—';
  } else {
    const avg = Math.round(durations.reduce((a, b) => a + b, 0) / durations.length);
    avgEl.textContent = avg >= 60 ? `${Math.floor(avg / 60)}m ${avg % 60}s` : `${avg}s`;
  }
}

function renderCallLogsRows() {
  const tbody = document.getElementById('tbody-calls');
  const q = State.callLogs.query || '';
  let items = State.callLogs.items || [];

  if (q) {
    items = items.filter(log =>
      (log.caller_number || '').toLowerCase().includes(q) ||
      (log.outcome || '').toLowerCase().includes(q) ||
      (log.status || '').toLowerCase().includes(q)
    );
  }

  if (items.length === 0) {
    tbody.innerHTML = '<tr><td colspan="7" class="empty-state">No call logs match your filter.</td></tr>';
    return;
  }

  tbody.innerHTML = items.map(log => {
    let dur = log.duration_seconds ? `${Math.round(log.duration_seconds)}s` : '—';
    if (log.duration_seconds >= 60) {
      const m = Math.floor(log.duration_seconds / 60);
      const s = Math.round(log.duration_seconds % 60);
      dur = `${m}m ${s}s`;
    }

    let bookingStr = '<span class="text-muted">No booking</span>';
    if (log.booking) {
      bookingStr = `<div class="cell-primary capitalize">${escapeHtml(log.booking.service)}</div>
                    <div class="cell-sub tabular">${escapeHtml(log.booking.date)} at ${escapeHtml(log.booking.time)}</div>`;
    }

    const outcomeClass = log.outcome === 'completed'
      ? 'text-positive'
      : (log.outcome === 'abandoned' ? 'text-negative' : 'text-secondary');

    return `
      <tr>
        <td class="cell-primary tabular">${escapeHtml(log.caller_number)}</td>
        <td class="text-muted tabular">${formatDateTime(log.created_at)}</td>
        <td class="tabular">${dur}</td>
        <td class="capitalize">${escapeHtml(log.status || 'unknown')}</td>
        <td class="capitalize cell-primary ${outcomeClass}">${escapeHtml(log.outcome || '—')}</td>
        <td>${bookingStr}</td>
        <td class="cell-actions">
          <button type="button" class="btn btn-secondary btn-sm" onclick="openCallDrawer('${escapeHtml(log.id)}')">Open</button>
        </td>
      </tr>
    `;
  }).join('');
}

// --- Drawer & Call Details ---
function initDrawer() {
  document.getElementById('btn-close-drawer').addEventListener('click', closeCallDrawer);
  document.getElementById('drawer-overlay').addEventListener('click', closeCallDrawer);
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') closeCallDrawer();
  });
}

function closeCallDrawer() {
  document.getElementById('call-drawer').classList.remove('open');
  document.getElementById('drawer-overlay').classList.remove('open');
  const audioEl = document.getElementById('call-audio');
  if (audioEl) audioEl.pause();
}

async function openCallDrawer(callId) {
  const content = document.getElementById('drawer-content');
  content.innerHTML = '<div class="spinner" style="margin-top: 40px;"></div>';

  document.getElementById('call-drawer').classList.add('open');
  document.getElementById('drawer-overlay').classList.add('open');

  try {
    const res = await fetch(`/call-logs/${encodeURIComponent(callId)}`);
    if (!res.ok) throw new Error('Failed to fetch call details');
    const callData = await res.json();

    let transcriptHtml = '<div class="empty-state">Transcript unavailable for this call.</div>';
    if (Array.isArray(callData.transcript) && callData.transcript.length > 0) {
      transcriptHtml = callData.transcript.map(t => {
        const role = t.role || 'unknown';
        const isAi = role === 'assistant' || role === 'bot';
        const turnClass = isAi ? 'ai' : 'user';
        const displayRole = isAi ? 'Receptionist' : 'Caller';
        return `
          <div class="transcript-turn ${turnClass}">
            <div class="transcript-role">${displayRole}</div>
            <div class="transcript-msg">${escapeHtml(t.message || t.content || '')}</div>
          </div>
        `;
      }).join('');
    } else if (typeof callData.transcript === 'string' && callData.transcript.trim()) {
      transcriptHtml = `<div class="text-secondary" style="white-space: pre-wrap;">${escapeHtml(callData.transcript)}</div>`;
    }

    let recordingHtml = '<div class="text-muted">Recording unavailable</div>';
    if (callData.has_recording || callData.status === 'ended' || callData.recordingUrl) {
      recordingHtml = `<audio id="call-audio" class="audio-player" controls src="/call-logs/${encodeURIComponent(callId)}/recording">Your browser does not support the audio element.</audio>`;
    }

    let dur = '—';
    if (callData.startedAt && callData.endedAt) {
      const s = new Date(callData.startedAt);
      const e = new Date(callData.endedAt);
      const diffSecs = (e - s) / 1000;
      dur = `${Math.round(diffSecs)}s`;
    }

    const callerNum = callData.caller_number || callData.customer?.number || 'Unknown';
    const costStr = typeof callData.cost === 'number' ? `$${callData.cost.toFixed(4)}` : '—';

    content.innerHTML = `
      <section class="detail-section">
        <h3>Call summary</h3>
        <div class="detail-grid">
          <div class="detail-item"><div class="label">Caller</div><div class="value">${escapeHtml(callerNum)}</div></div>
          <div class="detail-item"><div class="label">Date</div><div class="value">${formatDateTime(callData.startedAt || callData.createdAt)}</div></div>
          <div class="detail-item"><div class="label">Status</div><div class="value capitalize">${escapeHtml(callData.status || '—')}</div></div>
          <div class="detail-item"><div class="label">Outcome</div><div class="value capitalize">${escapeHtml(callData.endedReason || '—')}</div></div>
          <div class="detail-item"><div class="label">Duration</div><div class="value">${dur}</div></div>
          <div class="detail-item"><div class="label">Cost</div><div class="value">${costStr}</div></div>
          <div class="detail-item"><div class="label">Type</div><div class="value capitalize">${escapeHtml(callData.type || '—')}</div></div>
          <div class="detail-item"><div class="label">Reference</div><div class="value" style="word-break: break-all;">${escapeHtml(callData.id)}</div></div>
        </div>
      </section>

      <section class="detail-section">
        <h3>Audio recording</h3>
        ${recordingHtml}
      </section>

      <section class="detail-section">
        <h3>Transcript</h3>
        <div class="transcript-list">
          ${transcriptHtml}
        </div>
      </section>
    `;
  } catch (err) {
    console.error(err);
    content.innerHTML = '<div class="empty-state text-negative">Could not load call details. Close and reopen this dossier to try again.</div>';
  }
}

// --- Vapi Settings Modal ---
function initVapiSettingsModal() {
  const openBtn = document.getElementById('btn-vapi-settings');
  const closeBtn = document.getElementById('btn-close-vapi-modal');
  const cancelBtn = document.getElementById('btn-cancel-vapi-modal');
  const overlay = document.getElementById('vapi-modal-overlay');
  const form = document.getElementById('vapi-settings-form');

  if (openBtn) {
    openBtn.addEventListener('click', () => {
      document.getElementById('input-vapi-public-key').value = State.vapi.publicKey || '';
      document.getElementById('input-vapi-assistant-id').value = State.vapi.assistantId || '';
      document.getElementById('vapi-form-error').textContent = '';
      overlay.classList.add('open');
      document.getElementById('vapi-modal').classList.add('open');
    });
  }

  const closeModal = () => {
    overlay.classList.remove('open');
    document.getElementById('vapi-modal').classList.remove('open');
  };

  if (closeBtn) closeBtn.addEventListener('click', closeModal);
  if (cancelBtn) cancelBtn.addEventListener('click', closeModal);
  if (overlay) overlay.addEventListener('click', closeModal);

  if (form) {
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const errEl = document.getElementById('vapi-form-error');
      const saveBtn = document.getElementById('btn-save-vapi');
      errEl.textContent = '';
      saveBtn.disabled = true;
      saveBtn.textContent = 'Saving...';

      try {
        const res = await fetch('/dashboard_api/vapi-config', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            vapi_public_key: document.getElementById('input-vapi-public-key').value.trim(),
            vapi_assistant_id: document.getElementById('input-vapi-assistant-id').value.trim()
          })
        });
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          throw new Error(err.detail || 'Could not save Vapi settings');
        }
        closeModal();
        showToast('Vapi settings saved');
        await loadLiveOverview();
      } catch (err) {
        errEl.textContent = err.message;
      } finally {
        saveBtn.disabled = false;
        saveBtn.textContent = 'Save';
      }
    });
  }
}

// --- Optional Browser Voice Test (Vapi Web SDK) ---
async function initVapiWebButton(publicKey, assistantId) {
  const btn = document.getElementById('btn-test-call');
  if (!btn) return;
  State.vapi.publicKey = publicKey;
  State.vapi.assistantId = assistantId;
  btn.hidden = false;

  if (btn.dataset.bound === 'true') return;
  btn.dataset.bound = 'true';

  btn.addEventListener('click', async () => {
    try {
      if (!State.vapi.instance) {
        btn.disabled = true;
        btn.textContent = 'Connecting...';
        const mod = await import('https://esm.sh/@vapi-ai/web@latest');
        const Vapi = mod.default || mod.Vapi;
        const vapi = new Vapi(State.vapi.publicKey);

        vapi.on('call-start', () => {
          State.vapi.active = true;
          btn.disabled = false;
          btn.textContent = 'End test call';
          showToast('Voice call connected');
        });

        vapi.on('call-end', () => {
          State.vapi.active = false;
          btn.disabled = false;
          btn.textContent = 'Test voice call';
          showToast('Voice call ended');
          refreshCurrentView();
        });

        vapi.on('error', (err) => {
          console.error('Vapi Web SDK error:', err);
          State.vapi.active = false;
          btn.disabled = false;
          btn.textContent = 'Test voice call';
          showToast('Voice call error');
        });

        State.vapi.instance = vapi;
      }

      if (State.vapi.active) {
        State.vapi.instance.stop();
      } else {
        btn.disabled = true;
        btn.textContent = 'Connecting...';
        await State.vapi.instance.start(State.vapi.assistantId);
      }
    } catch (err) {
      console.error(err);
      btn.disabled = false;
      btn.textContent = 'Test voice call';
      showToast('Could not start voice call');
    }
  });
}

// --- Helpers ---
function updatePagination(prefix, page, total, pageSize, prevBtnId, nextBtnId) {
  const infoEl = document.getElementById(`${prefix}-page-info`);
  const maxPage = Math.ceil(total / pageSize);

  infoEl.textContent = `Page ${page} of ${maxPage || 1} (${total} total)`;

  document.getElementById(prevBtnId).disabled = page <= 1;
  document.getElementById(nextBtnId).disabled = page >= maxPage;
}

function formatDate(dStr) {
  if (!dStr) return '—';
  return dStr;
}

function formatTime(tStr) {
  if (!tStr) return '—';
  return tStr.substring(0, 5);
}

function formatDateTime(iso) {
  if (!iso) return '—';
  try {
    const d = new Date(iso);
    return d.toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
  } catch {
    return iso;
  }
}

function escapeHtml(str) {
  if (!str) return '';
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;');
}
