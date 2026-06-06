/* =========================================================
   State
   ========================================================= */
let allPlaylists = [];
let selectedIds = new Set();
let pollInterval = null;

/* =========================================================
   DOM references
   ========================================================= */
const playlistGrid   = document.getElementById('playlistGrid');
const playlistSearch = document.getElementById('playlistSearch');
const playlistSubtitle = document.getElementById('playlistSubtitle');
const selectedBadge  = document.getElementById('selectedBadge');
const btnMerge       = document.getElementById('btnMerge');
const btnSelectAll   = document.getElementById('btnSelectAll');
const btnClearAll    = document.getElementById('btnClearAll');
const btnRefresh     = document.getElementById('btnRefresh');
const noResults      = document.getElementById('noResults');
const newPlaylistName = document.getElementById('newPlaylistName');
const newPlaylistDesc = document.getElementById('newPlaylistDesc');

const mergeModal    = new bootstrap.Modal(document.getElementById('mergeModal'));
const successModal  = new bootstrap.Modal(document.getElementById('successModal'));
const errorToastEl  = document.getElementById('errorToast');
const errorToast    = new bootstrap.Toast(errorToastEl, { delay: 5000 });

/* =========================================================
   Init
   ========================================================= */
(async () => {
  await loadUser();
  await loadPlaylists();
})();

/* =========================================================
   Load user profile
   ========================================================= */
async function loadUser() {
  try {
    const res = await fetch('/auth/me');
    if (!res.ok) {
      window.location.href = '/';
      return;
    }
    const user = await res.json();
    const avatar = document.getElementById('userAvatar');
    const name   = document.getElementById('userName');

    if (user.picture) {
      avatar.src = user.picture;
      avatar.classList.remove('d-none');
    }
    if (user.name) {
      name.textContent = user.name;
      name.classList.remove('d-none');
    }
  } catch (_) {
    window.location.href = '/';
  }
}

/* =========================================================
   Load playlists
   ========================================================= */
async function loadPlaylists() {
  playlistGrid.innerHTML = skeletons(6);
  noResults.classList.add('d-none');

  try {
    const res = await fetch('/api/playlists');
    if (!res.ok) throw new Error('Failed to fetch playlists');
    const data = await res.json();
    allPlaylists = data.playlists;
    playlistSubtitle.textContent = `${allPlaylists.length} playlist${allPlaylists.length !== 1 ? 's' : ''} found`;
    renderPlaylists(allPlaylists);
  } catch (err) {
    showError('Could not load your playlists. ' + err.message);
    playlistGrid.innerHTML = '';
    playlistSubtitle.textContent = 'Error loading playlists';
  }
}

/* =========================================================
   Render playlist cards
   ========================================================= */
function renderPlaylists(playlists) {
  if (playlists.length === 0) {
    playlistGrid.innerHTML = '';
    noResults.classList.remove('d-none');
    return;
  }
  noResults.classList.add('d-none');

  playlistGrid.innerHTML = playlists.map(p => `
    <div class="col-sm-6 col-xl-4">
      <div
        class="playlist-card card bg-black border-secondary h-100 ${selectedIds.has(p.id) ? 'selected' : ''}"
        data-id="${p.id}"
        onclick="togglePlaylist('${p.id}')"
        role="checkbox"
        aria-checked="${selectedIds.has(p.id)}"
        tabindex="0"
      >
        <div class="position-relative">
          ${p.thumbnail
            ? `<img src="${escHtml(p.thumbnail)}" class="playlist-thumb" alt="${escHtml(p.title)}" loading="lazy" />`
            : `<div class="playlist-thumb-placeholder"><i class="bi bi-collection-play"></i></div>`
          }
          <div class="check-overlay"><i class="bi bi-check-lg"></i></div>
        </div>
        <div class="card-body p-3">
          <p class="fw-semibold mb-1 text-truncate" title="${escHtml(p.title)}">${escHtml(p.title)}</p>
          <small class="text-secondary">
            <i class="bi bi-play-circle me-1"></i>${p.itemCount} video${p.itemCount !== 1 ? 's' : ''}
          </small>
        </div>
      </div>
    </div>
  `).join('');

  // Keyboard support
  playlistGrid.querySelectorAll('.playlist-card').forEach(card => {
    card.addEventListener('keydown', e => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        togglePlaylist(card.dataset.id);
      }
    });
  });
}

/* =========================================================
   Toggle selection
   ========================================================= */
function togglePlaylist(id) {
  if (selectedIds.has(id)) {
    selectedIds.delete(id);
  } else {
    selectedIds.add(id);
  }
  updateSelectionUI();
}

function updateSelectionUI() {
  const count = selectedIds.size;
  selectedBadge.textContent = `${count} selected`;
  btnMerge.disabled = count < 2 || !newPlaylistName.value.trim();

  // Update card states
  playlistGrid.querySelectorAll('.playlist-card[data-id]').forEach(card => {
    const sel = selectedIds.has(card.dataset.id);
    card.classList.toggle('selected', sel);
    card.setAttribute('aria-checked', sel);
  });
}

/* =========================================================
   Select / clear all
   ========================================================= */
btnSelectAll.addEventListener('click', () => {
  currentVisible().forEach(p => selectedIds.add(p.id));
  updateSelectionUI();
});

btnClearAll.addEventListener('click', () => {
  selectedIds.clear();
  updateSelectionUI();
});

btnRefresh.addEventListener('click', () => {
  selectedIds.clear();
  loadPlaylists();
});

/* =========================================================
   Search
   ========================================================= */
playlistSearch.addEventListener('input', () => {
  const q = playlistSearch.value.toLowerCase().trim();
  const filtered = q ? allPlaylists.filter(p => p.title.toLowerCase().includes(q)) : allPlaylists;
  renderPlaylists(filtered);
});

/* =========================================================
   Enable/disable merge button on name input
   ========================================================= */
newPlaylistName.addEventListener('input', () => {
  btnMerge.disabled = selectedIds.size < 2 || !newPlaylistName.value.trim();
});

/* =========================================================
   Merge
   ========================================================= */
btnMerge.addEventListener('click', async () => {
  const name = newPlaylistName.value.trim();
  const desc = newPlaylistDesc.value.trim();

  if (selectedIds.size < 2) {
    showError('Please select at least 2 playlists.');
    return;
  }
  if (!name) {
    newPlaylistName.focus();
    return;
  }

  mergeModal.show();
  setMergeProgress('collecting', 0, 0);

  try {
    const res = await fetch('/api/merge', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        playlist_ids: [...selectedIds],
        new_title: name,
        description: desc || `Merged from ${selectedIds.size} playlists by Playlist Merger.`,
      }),
    });

    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || 'Merge failed');
    }

    const { job_id } = await res.json();
    startPolling(job_id);
  } catch (err) {
    mergeModal.hide();
    showError(err.message);
  }
});

/* =========================================================
   Poll for merge status
   ========================================================= */
function startPolling(jobId) {
  if (pollInterval) clearInterval(pollInterval);
  pollInterval = setInterval(() => pollStatus(jobId), 1500);
}

async function pollStatus(jobId) {
  try {
    const res = await fetch(`/api/merge/${jobId}/status`);
    if (!res.ok) return;
    const data = await res.json();

    setMergeProgress(data.status, data.progress, data.total);

    if (data.status === 'completed') {
      clearInterval(pollInterval);
      mergeModal.hide();
      showSuccess(data.result);
    } else if (data.status === 'failed') {
      clearInterval(pollInterval);
      mergeModal.hide();
      showError(data.error || 'Merge failed.');
    }
  } catch (_) {
    // Network blip — keep polling
  }
}

/* =========================================================
   Progress modal updates
   ========================================================= */
const STATUS_LABELS = {
  pending:    'Waiting to start…',
  collecting: 'Collecting videos from playlists…',
  creating:   'Creating new playlist…',
  adding:     'Adding videos…',
  completed:  'Done!',
  failed:     'Something went wrong.',
};

function setMergeProgress(status, progress, total) {
  document.getElementById('mergeStatusText').textContent =
    STATUS_LABELS[status] || status;

  const pct = total > 0 ? Math.round((progress / total) * 100) : 0;
  const bar = document.getElementById('mergeProgressBar');
  bar.style.width = (total === 0 ? 100 : pct) + '%';
  if (total === 0) bar.classList.add('progress-bar-animated');
  else bar.classList.remove('progress-bar-animated');

  document.getElementById('mergeProgressLabel').textContent =
    total > 0 ? `${progress} / ${total} videos` : '';
}

/* =========================================================
   Success modal
   ========================================================= */
function showSuccess(result) {
  document.getElementById('successStats').innerHTML =
    `<strong class="text-white">${result.totalUnique}</strong> unique videos added` +
    (result.failed > 0
      ? ` <span class="text-warning">(${result.failed} could not be added)</span>`
      : '') +
    `.<br/><small class="text-secondary">Duplicates across selected playlists were automatically removed.</small>`;

  document.getElementById('successLink').href = result.url;
  successModal.show();
}

/* =========================================================
   Error toast
   ========================================================= */
function showError(msg) {
  document.getElementById('errorToastMsg').textContent = msg;
  errorToast.show();
}

/* =========================================================
   Helpers
   ========================================================= */
function currentVisible() {
  const q = playlistSearch.value.toLowerCase().trim();
  return q ? allPlaylists.filter(p => p.title.toLowerCase().includes(q)) : allPlaylists;
}

function escHtml(str) {
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function skeletons(n) {
  return Array.from({ length: n }, () => `
    <div class="col-sm-6 col-xl-4 skeleton-card">
      <div class="playlist-card card bg-black border-secondary h-100">
        <div class="skeleton-thumb"></div>
        <div class="card-body p-3">
          <div class="skeleton-line w-75 mb-2"></div>
          <div class="skeleton-line w-50"></div>
        </div>
      </div>
    </div>
  `).join('');
}
