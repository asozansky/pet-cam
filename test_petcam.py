import time
import unittest
from unittest.mock import patch
import cv2
import numpy as np
from petcam import Camera, Access, create_app

class PetCamTests(unittest.TestCase):
    def setUp(self):
        self.camera = Camera()
        self.access = Access()
        self.app = create_app(self.camera, self.access)
        self.client = self.app.test_client()

    def login(self):
        return self.client.post('/login', json={'code': self.access.code})

    def test_private_endpoints(self):
        for route in ('/frame.jpg', '/status'):
            self.assertEqual(self.client.get(route).status_code, 401)
        with self.client.get('/') as r:
            self.assertEqual(r.status_code, 200)
        with self.client.get('/assets/app.js') as r:
            self.assertEqual(r.status_code, 200)
        self.assertEqual(self.client.get('/assets/petcam.py').status_code, 404)

    def test_login_and_logout(self):
        self.assertEqual(self.client.post('/login', json={'code':'wrong'}).status_code, 401)
        self.assertEqual(self.login().status_code, 200)
        self.assertEqual(self.client.get('/status').status_code, 200)
        self.client.post('/logout')
        self.assertEqual(self.client.get('/status').status_code, 401)

    def test_reset_revokes_viewer(self):
        self.login()
        self.access.rotate()
        self.assertEqual(self.client.get('/frame.jpg').status_code, 401)

    def test_frame_and_stale_suppression(self):
        self.login()
        self.assertEqual(self.client.get('/frame.jpg').status_code, 503)
        _, jpg = cv2.imencode('.jpg', np.zeros((64, 64, 3), dtype=np.uint8))
        self.camera.frame = jpg.tobytes()
        self.camera.updated = time.monotonic()
        response = self.client.get('/frame.jpg')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, 'image/jpeg')
        self.assertEqual(response.data, jpg.tobytes())
        self.assertEqual(response.headers['Cache-Control'], 'no-store')
        self.camera.updated -= 5
        self.assertEqual(self.client.get('/frame.jpg').status_code, 503)
        self.camera.updated = time.monotonic()
        self.camera.stop()
        self.assertEqual(self.client.get('/frame.jpg').status_code, 503)

    def test_rate_limit(self):
        for _ in range(15):
            self.client.post('/login', json={'code':'no'})
        self.assertEqual(self.login().status_code, 429)

    def test_origin_and_remote_secure_cookie(self):
        self.assertEqual(self.client.post('/login', json={'code':self.access.code}, headers={'Origin':'https://evil.example'}).status_code, 403)
        r = self.client.post('/login', json={'code':self.access.code}, base_url='http://pc.example.ts.net:8766', headers={'Origin':'https://pc.example.ts.net:8766'})
        self.assertEqual(r.status_code, 200)
        self.assertIn('Secure;', r.headers['Set-Cookie'])
        self.assertIn('HttpOnly;', r.headers['Set-Cookie'])
        self.assertIn('SameSite=Strict', r.headers['Set-Cookie'])

    def test_bad_payload(self):
        self.assertEqual(self.client.post('/login', json={'code':'猫'}).status_code, 401)
        self.assertEqual(self.client.post('/login', json={'code':123}).status_code, 400)
        self.assertEqual(self.client.post('/login', data='hello').status_code, 415)

    def test_capture_lifecycle(self):
        class Device:
            released = False
            def isOpened(self): return True
            def set(self, *args): pass
            def read(self): return True, np.zeros((72,128,3),dtype=np.uint8)
            def release(self): self.released = True
        device = Device()
        with patch('petcam.cv2.VideoCapture', return_value=device):
            self.assertTrue(self.camera.start(0, 640, 10))
            deadline = time.monotonic()+3
            while self.camera.snapshot()[0] is None and time.monotonic()<deadline:
                time.sleep(.02)
            self.assertIsNotNone(self.camera.snapshot()[0])
            self.assertFalse(self.camera.start())
            self.camera.stop()
            self.camera.thread.join(3)
            self.assertFalse(self.camera.thread.is_alive())
            self.assertTrue(device.released)
            self.assertIsNone(self.camera.snapshot()[0])


class RoomTests(unittest.TestCase):
    def setUp(self):
        from petcam import Rooms
        self.manager = Rooms()
        self.manager.configure([
            {'id':'living', 'name':'Living room', 'camera':0, 'quality':1},
            {'id':'kitchen', 'name':'Kitchen', 'camera':1, 'quality':1},
            {'id':'sofa', 'name':'Sofa', 'camera':0, 'quality':1}])
        self.access = Access()
        self.client = create_app(self.manager, self.access).test_client()

    def login(self): self.client.post('/login', json={'code':self.access.code})

    def test_room_auth_and_frame_routing(self):
        self.assertEqual(self.client.get('/rooms').status_code, 401)
        self.assertEqual(self.client.get('/frame.jpg?room=kitchen').status_code, 401)
        self.login()
        for index in (0,1):
            camera = Camera()
            camera.frame = bytes([index+1])*20
            camera.updated = time.monotonic()
            self.manager.cameras[index] = camera
        self.assertEqual(len(self.client.get('/rooms').json['rooms']), 3)
        self.assertEqual(self.client.get('/frame.jpg?room=living').data, bytes([1])*20)
        self.assertEqual(self.client.get('/frame.jpg?room=kitchen').data, bytes([2])*20)
        self.assertEqual(self.client.get('/frame.jpg?room=sofa').data, bytes([1])*20)
        self.assertEqual(self.client.get('/frame.jpg?room=missing').status_code, 404)
        self.manager.cameras[1].stop()
        self.assertEqual(self.client.get('/frame.jpg?room=kitchen').status_code, 503)
        self.assertEqual(self.client.get('/frame.jpg?room=living').status_code, 200)

    def test_save_reload_and_invalid_configuration(self):
        import tempfile
        from pathlib import Path
        from petcam import Rooms
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/'rooms.json'
            manager = Rooms(path)
            manager.configure(self.manager.rooms)
            self.assertEqual(Rooms(path).rooms, self.manager.rooms)
            original = path.read_bytes()
            for bad in ([], [self.manager.rooms[0]]*2, [dict(self.manager.rooms[0], camera=-1)], [dict(self.manager.rooms[0], name=' ')]):
                with self.assertRaises(ValueError): manager.configure(bad)
                self.assertEqual(path.read_bytes(), original)
            path.write_text('invalid json')
            with self.assertRaises(ValueError): Rooms(path)
            self.assertEqual(path.read_text(), 'invalid json')

    def test_shared_capture_and_active_edit_guard(self):
        from petcam import Rooms
        class FakeCamera:
            def __init__(self): self.thread = None; self.starts=0; self.stopped=False
            def start(self,*args):
                if self.thread: return False
                self.starts += 1; self.thread = type('Thread',(),{'is_alive': lambda _:True})()
                return True
            def stop(self): self.stopped=True
        manager = Rooms(factory=FakeCamera)
        manager.configure(self.manager.rooms)
        manager.start()
        self.assertEqual(len(manager.cameras),2)
        self.assertEqual(sum(c.starts for c in manager.cameras.values()),2)
        with self.assertRaises(ValueError): manager.configure(manager.rooms)
        manager.stop()
        self.assertTrue(all(c.stopped for c in manager.cameras.values()))
        with self.assertRaises(ValueError): Rooms.validate([self.manager.rooms[0], dict(self.manager.rooms[2], quality=0)])

if __name__ == '__main__': unittest.main()
