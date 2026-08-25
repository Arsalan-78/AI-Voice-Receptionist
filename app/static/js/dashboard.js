// Luxe Salon & Spa - Dashboard Controller

const State = {
  currentView: 'view-overview',
  appointments: { page: 1, pageSize: 20, total: 0, query: '' },
  callLogs: { page: 1, pageSize: 20, total: 0 }
};

document.addEventListener('DOMContentLoaded', () => {
  initNav();
  initAppointments();
  initCallLogs();
  initDrawer();
  
  // Initial Load
  loadMetrics();
  loadRecentAppointments();
});

// --- Navigation ---
function initNav() {
  document.querySelectorAll('.nav-item').forEach(item => {
    item.addEventListener('click', (e) => {
      const target = e.target.getAttribute('data-target');
      switchView(target);
    });
  });

  document.getElementById('btn-refresh').addEventListener('click', () => {
    refreshCurrentView();
  });
}

function switchView(viewId) {
  State.currentView = viewId;
  
  // Update Nav
  document.querySelectorAll('.nav-item').forEach(el => el.classList.remove('active'));
  const activeNav = document.querySelector(`.nav-item[data-target="${viewId}"]`);
  if (activeNav) activeNav.classList.add('active');

  // Update Sections
  document.querySelectorAll('.view-section').forEach(sec => sec.classList.remove('active'));
  document.getElementById(viewId).classList.add('active');

  // Update Title
  const titleMap = {
    'view-overview': 'Overview',
    'view-appointments': 'Appointments',
    'view-call-logs': 'Call Logs'
  };
  document.getElementById('page-title').textContent = titleMap[viewId] || 'Dashboard';

  // Load Data for View
  refreshCurrentView();
}

function refreshCurrentView() {
  if (State.currentView === 'view-overview') {
    loadMetrics();
    loadRecentAppointments();
  } else if (State.currentView === 'view-appointments') {
    loadAppointments();
  } else if (State.currentView === 'view-call-logs') {
    loadCallLogs();
  }
}

// --- Overview View ---
async function loadMetrics() {
  try {
    const res = await fetch('/dashboard_api/metrics');
    if (!res.ok) throw new Error('Failed to fetch metrics');
    const data = await res.json();
    document.getElementById('metric-today').textContent = data.today_bookings;
    document.getElementById('metric-upcoming').textContent = data.upcoming_bookings;
    document.getElementById('metric-confirmed').textContent = data.confirmed_bookings;
    document.getElementById('metric-total').textContent = data.total_bookings;
  } catch (err) {
    console.error(err);
  }
}

async function loadRecentAppointments() {
  const tbody = document.getElementById('tbody-recent');
  tbody.innerHTML = '<tr><td colspan="4" class="loading-cell"><div class="spinner"></div></td></tr>';
  
  try {
    const res = await fetch('/bookings?page=1&page_size=5');
    if (!res.ok) throw new Error('Failed to fetch recent bookings');
    const data = await res.json();
    
    if (!data.items || data.items.length === 0) {
      tbody.innerHTML = '<tr><td colspan="4" class="text-muted text-center py-4">No recent appointments</td></tr>';
      return;
    }

    tbody.innerHTML = data.items.map(b => `
      <tr>
        <td>
          <div class="font-medium">${formatDate(b.requested_date)}</div>
          <div class="text-muted text-xs">${formatTime(b.requested_time)}</div>
        </td>
        <td class="font-medium">${escapeHtml(b.customer_name || 'Guest Caller')}</td>
        <td class="capitalize">${escapeHtml(b.service)}</td>
        <td><span class="status-badge ${b.status}">${b.status}</span></td>
      </tr>
    `).join('');
  } catch (err) {
    console.error(err);
    tbody.innerHTML = '<tr><td colspan="4" class="text-red-500">Error loading recent appointments</td></tr>';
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
  
  let searchTimeout;
  document.getElementById('search-appointments').addEventListener('input', (e) => {
    clearTimeout(searchTimeout);
    State.appointments.query = e.target.value;
    State.appointments.page = 1;
    searchTimeout = setTimeout(loadAppointments, 300);
  });
}

async function loadAppointments() {
  const tbody = document.getElementById('tbody-appointments');
  tbody.innerHTML = '<tr><td colspan="6" class="loading-cell"><div class="spinner"></div></td></tr>';
  
  try {
    const { page, pageSize } = State.appointments;
    const res = await fetch(`/bookings?page=${page}&page_size=${pageSize}`);
    if (!res.ok) throw new Error('Failed to fetch bookings');
    const data = await res.json();
    
    State.appointments.total = data.total;
    
    updatePagination('appointments', data.page, data.total, data.page_size, 'btn-appt-prev', 'btn-appt-next');

    if (!data.items || data.items.length === 0) {
      tbody.innerHTML = '<tr><td colspan="6" class="text-muted text-center py-8">No appointments found</td></tr>';
      return;
    }

    tbody.innerHTML = data.items.map(b => `
      <tr>
        <td>
          <div class="font-medium">${formatDate(b.requested_date)}</div>
          <div class="text-muted text-xs">${formatTime(b.requested_time)}</div>
        </td>
        <td class="font-medium">${escapeHtml(b.customer_name || 'Guest Caller')}</td>
        <td class="text-muted font-mono text-xs">${escapeHtml(b.caller_number)}</td>
        <td class="capitalize">${escapeHtml(b.service)}</td>
        <td><span class="status-badge ${b.status}">${b.status}</span></td>
        <td class="text-muted text-xs">${formatDateTime(b.created_at)}</td>
      </tr>
    `).join('');
  } catch (err) {
    console.error(err);
    tbody.innerHTML = '<tr><td colspan="6" class="text-red-500">Error loading appointments</td></tr>';
  }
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
    
    updatePagination('calls', data.page, data.total, data.page_size, 'btn-call-prev', 'btn-call-next');

    if (!data.items || data.items.length === 0) {
      tbody.innerHTML = '<tr><td colspan="7" class="text-muted text-center py-8">No call logs found</td></tr>';
      return;
    }

    tbody.innerHTML = data.items.map(log => {
      // Format Duration
      let dur = log.duration_seconds ? `${Math.round(log.duration_seconds)}s` : '—';
      if (log.duration_seconds >= 60) {
        const m = Math.floor(log.duration_seconds / 60);
        const s = Math.round(log.duration_seconds % 60);
        dur = `${m}m ${s}s`;
      }
      
      // Format Booking Association
      let bookingStr = '—';
      if (log.booking) {
        bookingStr = `<div class="font-medium capitalize">${escapeHtml(log.booking.service)}</div>
                      <div class="text-muted text-xs">${escapeHtml(log.booking.date)} · ${escapeHtml(log.booking.time)}</div>`;
      } else {
        bookingStr = '<span class="text-muted">No booking</span>';
      }

      return `
        <tr>
          <td class="font-mono font-medium">${escapeHtml(log.caller_number)}</td>
          <td class="text-xs text-muted">${formatDateTime(log.created_at)}</td>
          <td>${dur}</td>
          <td class="capitalize">${escapeHtml(log.status || 'unknown')}</td>
          <td class="capitalize font-medium ${log.outcome === 'completed' ? 'text-green-600' : (log.outcome === 'abandoned' ? 'text-red-600' : '')}">${escapeHtml(log.outcome || '—')}</td>
          <td>${bookingStr}</td>
          <td>
            <button class="btn btn-secondary text-xs" onclick="openCallDrawer('${log.id}')">View</button>
          </td>
        </tr>
      `;
    }).join('');
  } catch (err) {
    console.error(err);
    tbody.innerHTML = '<tr><td colspan="7" class="text-red-500 py-8 text-center">Unable to load call history right now.</td></tr>';
  }
}

// --- Drawer & Call Details ---
function initDrawer() {
  document.getElementById('btn-close-drawer').addEventListener('click', closeCallDrawer);
  document.getElementById('drawer-overlay').addEventListener('click', closeCallDrawer);
}

function closeCallDrawer() {
  document.getElementById('call-drawer').classList.remove('open');
  document.getElementById('drawer-overlay').classList.remove('open');
  // Stop audio if playing
  const audioEl = document.getElementById('call-audio');
  if (audioEl) audioEl.pause();
}

async function openCallDrawer(callId) {
  const content = document.getElementById('drawer-content');
  content.innerHTML = '<div class="spinner" style="margin-top: 40px;"></div>';
  
  document.getElementById('call-drawer').classList.add('open');
  document.getElementById('drawer-overlay').classList.add('open');
  
  try {
    const res = await fetch(`/call-logs/${callId}`);
    if (!res.ok) throw new Error('Failed to fetch call details');
    const callData = await res.json();
    
    // Process transcript
    let transcriptHtml = '<div class="text-muted text-center italic">Transcript unavailable</div>';
    if (callData.transcript && callData.transcript.length > 0) {
      transcriptHtml = callData.transcript.map(t => {
        let role = t.role || 'unknown';
        let isAi = role === 'assistant' || role === 'bot';
        let bubbleClass = isAi ? 'ai' : 'user';
        let displayRole = isAi ? 'AI' : 'CALLER';
        return `
          <div class="chat-bubble ${bubbleClass}">
            <div class="role">${displayRole}</div>
            <div class="msg">${escapeHtml(t.message || t.content || '')}</div>
          </div>
        `;
      }).join('');
    } else if (callData.transcript) {
        // sometimes transcript is just a string
        if (typeof callData.transcript === 'string') {
             transcriptHtml = `<div class="text-muted" style="white-space: pre-wrap;">${escapeHtml(callData.transcript)}</div>`;
        }
    }

    // Process Recording
    let recordingHtml = '<div class="text-muted text-xs italic">Recording unavailable</div>';
    if (callData.status === 'ended' || callData.recordingUrl) {
      recordingHtml = `<audio id="call-audio" class="audio-player" controls src="/call-logs/${callId}/recording">Your browser does not support the audio element.</audio>`;
    }
    
    // Process Duration
    let dur = '—';
    if (callData.startedAt && callData.endedAt) {
      const s = new Date(callData.startedAt);
      const e = new Date(callData.endedAt);
      const diffSecs = (e - s) / 1000;
      dur = `${Math.round(diffSecs)}s`;
    }

    content.innerHTML = `
      <section class="detail-section">
        <h3>Overview</h3>
        <div class="detail-grid">
          <div class="detail-item"><div class="label">Caller</div><div class="value font-mono">${escapeHtml(callData.customer?.number || 'Unknown')}</div></div>
          <div class="detail-item"><div class="label">Date</div><div class="value">${formatDateTime(callData.startedAt || callData.createdAt)}</div></div>
          <div class="detail-item"><div class="label">Status</div><div class="value capitalize">${escapeHtml(callData.status)}</div></div>
          <div class="detail-item"><div class="label">Outcome</div><div class="value capitalize">${escapeHtml(callData.endedReason || '—')}</div></div>
          <div class="detail-item"><div class="label">Duration</div><div class="value">${dur}</div></div>
          <div class="detail-item"><div class="label">Call ID</div><div class="value font-mono text-xs text-muted" style="word-break: break-all;">${escapeHtml(callData.id)}</div></div>
        </div>
      </section>
      
      <section class="detail-section">
        <h3>Recording</h3>
        ${recordingHtml}
      </section>

      <section class="detail-section">
        <h3>Transcript</h3>
        <div class="transcript-chat">
          ${transcriptHtml}
        </div>
      </section>
    `;
    
  } catch (err) {
    console.error(err);
    content.innerHTML = '<div class="text-red-500 text-center py-4">Failed to load call details.</div>';
  }
}

// --- Helpers ---
function updatePagination(prefix, page, total, pageSize, prevBtnId, nextBtnId) {
  const infoEl = document.getElementById(`${prefix}-page-info`);
  const maxPage = Math.ceil(total / pageSize);
  
  infoEl.textContent = `Showing page ${page} of ${maxPage || 1} (${total} total)`;
  
  document.getElementById(prevBtnId).disabled = page <= 1;
  document.getElementById(nextBtnId).disabled = page >= maxPage;
}

function formatDate(dStr) {
  if (!dStr) return 'N/A';
  return dStr;
}

function formatTime(tStr) {
  if (!tStr) return 'N/A';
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
