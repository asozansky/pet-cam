"""PetCam: local Windows camera capture and authenticated private viewer."""
import ctypes
import json
import uuid
import hmac
import os
import secrets
import sys
import threading
import time
import webbrowser
from pathlib import Path
from urllib.parse import urlsplit

import cv2
from flask import Flask, Response, jsonify, request, send_from_directory
from waitress import create_server

ROOT = Path(__file__).resolve().parent
PORT = 8765


class Camera:
    def __init__(self):
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.thread = None
        self.frame = None
        self.updated = 0
        self.status = 'Camera stopped'

    def start(self, index=0, width=960, fps=8):
        if self.thread and self.thread.is_alive():
            return False
        self.stop_event.clear()
        with self.lock:
            self.frame = None
            self.status = 'Opening camera…'
        self.thread = threading.Thread(target=self._run, args=(index, width, fps), daemon=True)
        self.thread.start()
        return True

    def stop(self):
        self.stop_event.set()
        with self.lock:
            self.frame = None
            self.status = 'Camera stopped'

    def snapshot(self):
        with self.lock:
            if self.stop_event.is_set() or time.monotonic() - self.updated > 3:
                return None, self.status if self.frame is None else 'Camera stalled — reconnecting'
            return self.frame, self.status

    def _run(self, index, width, fps):
        # Execution state is thread-specific: set and clear it on this worker.
        if sys.platform == 'win32':
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)
        cap = None
        try:
            while not self.stop_event.is_set():
                cap = cv2.VideoCapture(index, cv2.CAP_DSHOW if sys.platform == 'win32' else cv2.CAP_ANY)
                if not cap.isOpened():
                    with self.lock:
                        self.frame = None
                        self.status = 'Camera unavailable — check device / permissions; retrying'
                    cap.release()
                    if self.stop_event.wait(3):
                        break
                    continue
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, int(width * 9 / 16))
                cap.set(cv2.CAP_PROP_FPS, fps)
                while not self.stop_event.is_set():
                    started = time.monotonic()
                    ok, frame = cap.read()
                    if not ok:
                        break
                    if frame.shape[1] > width:
                        frame = cv2.resize(frame, (width, round(frame.shape[0] * width / frame.shape[1])))
                    ok, jpg = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 70])
                    if ok:
                        with self.lock:
                            if not self.stop_event.is_set():
                                self.frame = jpg.tobytes()
                                self.updated = time.monotonic()
                                self.status = 'Live'
                    self.stop_event.wait(max(0, 1 / fps - (time.monotonic() - started)))
                cap.release()
                with self.lock:
                    self.frame = None
                    self.status = 'Camera disconnected — retrying'
                self.stop_event.wait(2)
        except Exception as exc:
            with self.lock:
                self.status = 'Camera error: ' + str(exc)[:160]
                self.frame = None
        finally:
            if cap is not None:
                cap.release()
            if sys.platform == 'win32':
                ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
            if self.stop_event.is_set():
                with self.lock:
                    self.status = 'Camera stopped'


class Rooms:
    """Room configuration and one capture worker per physical camera index."""
    def __init__(self, path=None, factory=Camera):
        self.lock = threading.RLock()
        self.path = Path(path) if path else None
        self.factory = factory
        self.cameras = {}
        self.rooms = [{'id': 'living-room', 'name': 'Living room', 'camera': 0, 'quality': 1}]
        if self.path and self.path.exists():
            data = json.loads(self.path.read_text(encoding='utf-8'))
            self.validate(data)
            self.rooms = data

    @staticmethod
    def validate(rooms):
        if not isinstance(rooms, list) or not 1 <= len(rooms) <= 16:
            raise ValueError('Configure between 1 and 16 rooms.')
        names, ids, qualities = set(), set(), {}
        for room in rooms:
            if not isinstance(room, dict):
                raise ValueError('Invalid room configuration.')
            name, rid = room.get('name'), room.get('id')
            camera, quality = room.get('camera'), room.get('quality')
            if not isinstance(name, str) or not name.strip() or len(name) > 60:
                raise ValueError('Room names must be 1–60 characters.')
            if not isinstance(rid, str) or not rid or len(rid) > 64:
                raise ValueError('Invalid room ID.')
            if name.strip().casefold() in names or rid in ids:
                raise ValueError('Each room needs a unique name and ID.')
            if type(camera) is not int or not 0 <= camera <= 31:
                raise ValueError('Camera number must be between 0 and 31.')
            if type(quality) is not int or quality not in (0, 1, 2):
                raise ValueError('Invalid quality setting.')
            if camera in qualities and qualities[camera] != quality:
                raise ValueError('Rooms sharing a camera must use the same quality.')
            names.add(name.strip().casefold()); ids.add(rid); qualities[camera] = quality

    def configure(self, rooms):
        self.validate(rooms)
        with self.lock:
            if any(c.thread and c.thread.is_alive() for c in self.cameras.values()):
                raise ValueError('Stop all cameras and wait a moment before editing rooms.')
            clean = [dict(r, name=r['name'].strip()) for r in rooms]
            if self.path:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                temp = self.path.with_suffix('.tmp')
                temp.write_text(json.dumps(clean, indent=2, ensure_ascii=False), encoding='utf-8')
                os.replace(temp, self.path)
            self.rooms = clean
            self.cameras = {}

    def start(self):
        with self.lock:
            for room in self.rooms:
                index = room['camera']
                camera = self.cameras.setdefault(index, self.factory())
                width, fps = [(640, 5), (960, 8), (1280, 10)][room['quality']]
                camera.start(index, width, fps)

    def stop(self):
        with self.lock:
            for camera in self.cameras.values():
                camera.stop()

    def snapshot(self, room_id=None):
        with self.lock:
            room = next((r for r in self.rooms if r['id'] == room_id), None) if room_id else self.rooms[0]
            if room is None:
                raise KeyError(room_id)
            camera = self.cameras.get(room['camera'])
            return camera.snapshot() if camera else (None, 'Camera stopped')

    def listing(self):
        with self.lock:
            result = []
            for room in self.rooms:
                frame, message = self.snapshot(room['id'])
                result.append(dict(room, live=frame is not None, message=message))
            return result


class Access:
    def __init__(self):
        self.lock = threading.Lock()
        self.rotate()

    def rotate(self):
        with self.lock:
            self.code = secrets.token_hex(8)
            self.session = secrets.token_urlsafe(32)
            self.failures = []


def create_app(camera, access):
    app = Flask(__name__, static_folder=None)
    app.config['MAX_CONTENT_LENGTH'] = 2048

    @app.after_request
    def headers(response):
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['Content-Security-Policy'] = "default-src 'self'; img-src 'self' blob:; script-src 'self'; style-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        return response

    @app.before_request
    def authorize():
        if request.method == 'POST' and request.headers.get('Origin'):
            origin = urlsplit(request.headers['Origin'])
            if origin.netloc != request.host or origin.scheme not in ('http', 'https'):
                return jsonify(error='Cross-origin request rejected'), 403
        if request.path in ('/frame.jpg', '/status', '/rooms'):
            with access.lock:
                valid = hmac.compare_digest(request.cookies.get('petcam', '').encode('utf-8'), access.session.encode('ascii'))
            if not valid:
                return jsonify(error='Sign in to view the camera'), 401

    @app.get('/')
    def index():
        return send_from_directory(ROOT / 'static', 'index.html')

    @app.get('/assets/<name>')
    def asset(name):
        if name not in ('app.js', 'style.css'):
            return '', 404
        return send_from_directory(ROOT / 'static', name)

    @app.post('/login')
    def login():
        if not request.is_json:
            return jsonify(error='JSON required'), 415
        data = request.get_json(silent=True)
        code = data.get('code', '') if isinstance(data, dict) else ''
        if not isinstance(code, str):
            return jsonify(error='Invalid code'), 400
        with access.lock:
            now = time.monotonic()
            access.failures = [t for t in access.failures if now - t < 60]
            if len(access.failures) >= 15:
                return jsonify(error='Too many attempts. Wait one minute.'), 429
            if not hmac.compare_digest(code.strip().lower().encode('utf-8'), access.code.encode('ascii')):
                access.failures.append(now)
                return jsonify(error='Incorrect access code'), 401
            response = jsonify(ok=True)
            # Remote viewer is HTTPS through Tailscale; loopback preview is HTTP.
            local = request.host in (f'127.0.0.1:{PORT}', f'localhost:{PORT}')
            response.set_cookie('petcam', access.session, httponly=True, secure=not local, samesite='Strict')
            return response

    @app.post('/logout')
    def logout():
        response = jsonify(ok=True)
        response.delete_cookie('petcam')
        return response

    def selected_snapshot():
        if isinstance(camera, Rooms):
            return camera.snapshot(request.args.get('room'))
        return camera.snapshot()

    @app.errorhandler(KeyError)
    def unknown_room(error):
        return jsonify(error='Room not found. Refresh the viewer.'), 404

    @app.get('/rooms')
    def rooms():
        return jsonify(rooms=camera.listing() if isinstance(camera, Rooms) else [])

    @app.get('/status')
    def status():
        frame, message = selected_snapshot()
        return jsonify(live=frame is not None, message=message)

    @app.get('/frame.jpg')
    def frame():
        jpg, message = selected_snapshot()
        if jpg is None:
            return jsonify(error=message), 503
        return Response(jpg, mimetype='image/jpeg')

    return app


def desktop():
    import tkinter as tk
    from tkinter import ttk, messagebox

    root = tk.Tk()
    root.title('Pet Cam · Rooms')
    root.geometry('780x690')
    root.minsize(730, 650)
    root.configure(bg='#111b20')
    config = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'PetCam' / 'rooms.json'
    try:
        camera = Rooms(config)
    except (OSError, ValueError) as exc:
        messagebox.showerror('Room settings could not be loaded', f'{exc}\n\nSettings were not overwritten. Check {config}')
        root.destroy()
        return
    access = Access()
    style = ttk.Style()
    style.theme_use('clam')
    style.configure('TFrame', background='#111b20')
    style.configure('TLabel', background='#111b20', foreground='#eaf4ee', font=('Segoe UI', 10))
    style.configure('Title.TLabel', font=('Segoe UI', 25, 'bold'))
    style.configure('TButton', font=('Segoe UI', 10), padding=9)
    style.configure('Treeview', rowheight=32, font=('Segoe UI', 10))
    box = ttk.Frame(root, padding=24)
    box.pack(fill='both', expand=True)
    ttk.Label(box, text='Pet Cam / Rooms', style='Title.TLabel').pack(anchor='w')
    ttk.Label(box, text='Assign a camera to each room. Stop all cameras before editing.').pack(anchor='w', pady=(4, 14))
    tablebox = ttk.Frame(box)
    tablebox.pack(fill='both', expand=True)
    table = ttk.Treeview(tablebox, columns=('name', 'camera', 'status'), show='headings', selectmode='browse', height=6)
    for key, title, width in [('name', 'Room', 180), ('camera', 'Camera', 70), ('status', 'Status', 360)]:
        table.heading(key, text=title); table.column(key, width=width)
    scrollbar = ttk.Scrollbar(tablebox, orient='vertical', command=table.yview)
    table.configure(yscrollcommand=scrollbar.set)
    scrollbar.pack(side='right', fill='y'); table.pack(side='left', fill='both', expand=True)

    def redraw():
        selected = table.selection()
        table.delete(*table.get_children())
        for r in camera.listing():
            table.insert('', 'end', iid=r['id'], values=(r['name'], r['camera'], r['message']))
        if selected and table.exists(selected[0]): table.selection_set(selected[0])

    def edit_room(new=False):
        selection = table.selection()
        if not new and not selection:
            messagebox.showinfo('Pet Cam', 'Select a room first.'); return
        original = None if new else next(r for r in camera.rooms if r['id'] == selection[0])
        dialog = tk.Toplevel(root); dialog.title('Add room' if new else 'Edit room')
        dialog.transient(root); dialog.grab_set(); dialog.resizable(False, False)
        form = ttk.Frame(dialog, padding=22); form.pack(fill='both', expand=True)
        ttk.Label(form, text='Room name').pack(anchor='w')
        name = ttk.Entry(form, width=38); name.pack(fill='x', pady=(4, 12))
        name.insert(0, original['name'] if original else '')
        ttk.Label(form, text='Camera number (0 = first camera, 1 = second…)').pack(anchor='w')
        index = ttk.Combobox(form, values=list(range(32)), state='readonly')
        index.set(str(original['camera'] if original else next((n for n in range(32) if n not in [r['camera'] for r in camera.rooms]), 0)))
        index.pack(fill='x', pady=(4, 12))
        ttk.Label(form, text='Quality').pack(anchor='w')
        quality = ttk.Combobox(form, values=['Light · 640px / 5 fps', 'Balanced · 960px / 8 fps', 'HD · 1280px / 10 fps'], state='readonly', width=35)
        quality.current(original['quality'] if original else 1); quality.pack(fill='x', pady=(4, 16))
        def save():
            room = {'id': original['id'] if original else uuid.uuid4().hex, 'name': name.get(), 'camera': int(index.get()), 'quality': quality.current()}
            updated = [dict(r) for r in camera.rooms]
            if original: updated = [room if r['id'] == original['id'] else r for r in updated]
            else: updated.append(room)
            try: camera.configure(updated)
            except (ValueError, OSError) as exc:
                messagebox.showerror('Could not save room', str(exc), parent=dialog); return
            redraw(); dialog.destroy()
        ttk.Button(form, text='Save room', command=save).pack(anchor='e')
        name.focus_set()

    def remove():
        selection = table.selection()
        if not selection: return
        try: camera.configure([dict(r) for r in camera.rooms if r['id'] != selection[0]])
        except (ValueError, OSError) as exc:
            messagebox.showerror('Could not remove room', str(exc)); return
        redraw()

    row = ttk.Frame(box); row.pack(fill='x', pady=10)
    ttk.Button(row, text='Add room', command=lambda: edit_room(True)).pack(side='left')
    ttk.Button(row, text='Edit room', command=edit_room).pack(side='left', padx=8)
    ttk.Button(row, text='Remove room', command=remove).pack(side='left')
    row = ttk.Frame(box); row.pack(fill='x', pady=(0, 12))
    ttk.Button(row, text='Start all cameras', command=camera.start).pack(side='left')
    ttk.Button(row, text='Stop all', command=camera.stop).pack(side='left', padx=8)
    ttk.Button(row, text='Open viewer', command=lambda: webbrowser.open(f'http://127.0.0.1:{PORT}/#'+access.code)).pack(side='left')
    ttk.Label(box, text='Phone access code').pack(anchor='w')
    code_var = tk.StringVar(value=access.code)
    ttk.Entry(box, textvariable=code_var, state='readonly', font=('Consolas', 15)).pack(fill='x', pady=8)
    def copy_code():
        root.clipboard_clear(); root.clipboard_append(access.code)
    def rotate():
        access.rotate(); code_var.set(access.code)
    row = ttk.Frame(box); row.pack(fill='x')
    ttk.Button(row, text='Copy code', command=copy_code).pack(side='left')
    ttk.Button(row, text='Reset access', command=rotate).pack(side='left', padx=8)
    ttk.Button(row, text='Remote setup', command=lambda: os.startfile(str(ROOT / 'REMOTE-ACCESS.txt')) if sys.platform == 'win32' else webbrowser.open((ROOT / 'REMOTE-ACCESS.txt').as_uri())).pack(side='left')
    ttk.Label(box, text='All assigned cameras capture together. Room assignments are saved.\nClosing this window stops every camera. Video only; no audio or recording.', wraplength=700).pack(anchor='w', pady=(14, 0))
    redraw()

    try:
        server = create_server(create_app(camera, access), host='127.0.0.1', port=PORT, threads=4, clear_untrusted_proxy_headers=True)
    except OSError:
        messagebox.showerror('Pet Cam', f'Port {PORT} is already in use. Close any other PetCam window and try again.')
        root.destroy()
        return
    threading.Thread(target=server.run, daemon=True).start()

    def tick():
        for room in camera.listing():
            if table.exists(room['id']):
                table.item(room['id'], values=(room['name'], room['camera'], room['message']))
        root.after(700, tick)

    def close():
        camera.stop()
        server.close()
        root.destroy()

    root.protocol('WM_DELETE_WINDOW', close)
    tick()
    root.mainloop()


if __name__ == '__main__':
    desktop()
