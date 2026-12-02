const $ = id => document.getElementById(id);
let authenticated = false, paused = false, frameURL = null, lastBlob = null;
let rooms = [], selectedRoom = '', generation = 0, roomsUpdated = 0;
function clearFrame(message) {
  $('feed').hidden = true; $('feed').removeAttribute('src');
  $('placeholder').hidden = false; $('placeholder').textContent = message;
  $('snapshot').disabled = true; lastBlob = null;
  if (frameURL) URL.revokeObjectURL(frameURL); frameURL = null;
}
function selectRoom(id) {
  selectedRoom = id; generation++;
  const room = rooms.find(r => r.id === id);
  $('roomSelect').value = id; $('roomTitle').textContent = room ? room.name : 'No rooms';
  clearFrame(paused ? 'Viewing paused' : 'Connecting to this room…');
  $('status').textContent = paused ? 'Paused on this device' : 'Connecting…';
}
async function refreshRooms() {
  const g = generation;
  const r = await fetch('/rooms', {cache:'no-store', signal:AbortSignal.timeout(7000)});
  if (r.status === 401) {showLogin(); return;}
  if (!r.ok) throw new Error('Unable to load rooms');
  const data = await r.json();
  if (!authenticated || g !== generation) return;
  const previous = rooms.find(room => room.id === selectedRoom);
  rooms = data.rooms; roomsUpdated = Date.now();
  $('roomSelect').replaceChildren();
  for (const room of rooms) {
    const option = document.createElement('option');
    option.value = room.id; option.textContent = room.name + (room.live ? ' · Live' : ' · Offline');
    $('roomSelect').append(option);
  }
  $('roomCount').textContent = rooms.length + (rooms.length === 1 ? ' room' : ' rooms');
  const current = rooms.find(room => room.id === selectedRoom);
  if (!current) selectRoom(rooms.length ? rooms[0].id : '');
  else if (previous && (previous.camera !== current.camera || previous.name !== current.name)) selectRoom(current.id);
  else {$('roomSelect').value = selectedRoom; $('roomTitle').textContent = current.name;}
}
$('roomSelect').onchange = () => selectRoom($('roomSelect').value);
function showLogin() {
  authenticated = false; generation++; roomsUpdated = 0; clearFrame('Signed out');
  $('viewer').hidden = true; $('login').hidden = false;
}
async function login(code) {
  try {
    const r = await fetch('/login', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({code})});
    const data = await r.json();
    if (!r.ok) throw new Error(data.error || 'Unable to sign in');
    $('error').textContent = ''; $('code').value = ''; showViewer();
  } catch (e) { $('error').textContent = e.message; }
}
function showViewer() {
  authenticated = true; paused = false; generation++; roomsUpdated = 0;
  $('pause').textContent = 'Pause viewing'; $('login').hidden = true; $('viewer').hidden = false;
}
$('loginForm').addEventListener('submit', e => {e.preventDefault(); login($('code').value);});
$('pause').onclick = () => {
  paused = !paused; generation++;
  $('pause').textContent = paused ? 'Resume viewing' : 'Pause viewing';
  if (paused) {clearFrame('Viewing paused'); $('status').textContent = 'Paused on this device';}
};
$('logout').onclick = async () => {
  try { await fetch('/logout', {method:'POST'}); } finally { showLogin(); }
};
$('fullscreen').onclick = () => {
  const stage = document.querySelector('.stage');
  if (stage.requestFullscreen) stage.requestFullscreen().catch(() => {});
};
$('snapshot').onclick = () => {
  if (!lastBlob) return;
  const room = rooms.find(r => r.id === selectedRoom);
  const label = (room ? room.name : 'Room').replace(/[^a-zA-Z0-9_-]/g, '_');
  const url = URL.createObjectURL(lastBlob), a = document.createElement('a');
  a.href = url; a.download = 'PetCam-' + label + '-' + new Date().toISOString().replace(/[:.]/g,'-') + '.jpg';
  a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
};
async function poll() {
  let delay = 125;
  try {
    if (!authenticated || document.hidden) {delay = 500; return;}
    if (Date.now() - roomsUpdated > 5000) await refreshRooms();
    if (!authenticated || paused || !selectedRoom) {delay = 500; return;}
    const g = generation, id = selectedRoom;
    try {
      const r = await fetch('/frame.jpg?room=' + encodeURIComponent(id), {cache:'no-store', signal:AbortSignal.timeout(7000)});
      if (!authenticated || paused || document.hidden || g !== generation) return;
      if (r.status === 401) {showLogin(); return;}
      if (!r.ok) {
        const data = await r.json();
        if (g !== generation) return;
        clearFrame(data.error || 'Camera unavailable'); $('status').textContent = 'Not live'; delay = 1500;
        if (r.status === 404) roomsUpdated = 0;
      } else {
        const blob = await r.blob();
        if (!authenticated || paused || document.hidden || g !== generation) return;
        const old = frameURL; frameURL = URL.createObjectURL(blob); lastBlob = blob;
        $('feed').src = frameURL; $('feed').hidden = false; $('placeholder').hidden = true;
        $('snapshot').disabled = false; $('status').textContent = '● Live · ' + new Date().toLocaleTimeString();
        if (old) URL.revokeObjectURL(old);
      }
    } catch (_) {
      if (g === generation) {clearFrame('Connection lost. Reconnecting…'); $('status').textContent = 'Offline';}
      delay = 2000;
    }
  } catch (_) {clearFrame('Connection lost. Reconnecting…'); $('status').textContent = 'Offline'; delay = 2000;}
  finally {setTimeout(poll, delay);}
}
document.addEventListener('visibilitychange', () => {
  generation++;
  if (document.hidden && authenticated) {clearFrame('Viewer in background'); $('status').textContent = 'Waiting';}
});
(async () => {
  const code = location.hash.slice(1); history.replaceState(null, '', location.pathname);
  if (code) await login(code);
  else {try {if ((await fetch('/status')).ok) showViewer();} catch (_) {}}
  poll();
})();
