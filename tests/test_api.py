import importlib, os
from fastapi.testclient import TestClient

def test_personnel_api(tmp_path,monkeypatch):
 monkeypatch.chdir(tmp_path)
 import camera_service.api as api
 api.store=api.SQLiteStore(str(tmp_path/'api.db')); api.face_service=None; api.attendance_engine.store=api.store
 c=TestClient(api.app)
 r=c.post('/api/v1/personnel',json={'employee_code':'E1','full_name':'Alice','role':'WORKER'}); assert r.status_code==200
 pid=r.json()['id']; assert c.get('/api/v1/personnel').json()['items'][0]['id']==pid; assert c.get('/api/v1/attendance').status_code==200; assert c.get('/api/v1/unknown-incidents').status_code==200
 status=c.get('/api/v1/object-security/status').json(); assert status['message']=='No custom scissors model installed.' and status['ready'] is False
 bad=c.post('/api/v1/object-security/models/upload',files={'file':('bad.txt',b'not a model','text/plain')},data={'object_class':'scissors'}); assert bad.status_code==400
def test_license_blocks_camera_limit_and_unlicensed_features(tmp_path,monkeypatch):
 monkeypatch.chdir(tmp_path)
 import camera_service.api as api
 class FakeStatus:
  active=True; limited_mode=False; max_cameras=1; plan='basic'
  def allows_feature(self,feature): return feature=='tracking'
  def model_dump(self): return {'active':True,'limited_mode':False,'max_cameras':1,'features':['tracking']}
 class FakeLicense:
  def status(self): return FakeStatus()
 api.camera_manager=api.CameraManager(str(tmp_path/'cameras.db')); api.license_manager=FakeLicense()
 c=TestClient(api.app)
 first=c.post('/api/v1/cameras',json={'camera_id':'cam1','name':'Camera 1','rtsp_url':'0','features':{}})
 assert first.status_code==200
 second=c.post('/api/v1/cameras',json={'camera_id':'cam2','name':'Camera 2','rtsp_url':'1','features':{}})
 assert second.status_code==402
 api.camera_manager=api.CameraManager(str(tmp_path/'feature.db'))
 premium=c.post('/api/v1/cameras',json={'camera_id':'cam3','name':'Camera 3','rtsp_url':'2','features':{'object_security':True}})
 assert premium.status_code==402


def test_edge_cloud_connection_verifies_and_persists_settings(tmp_path, monkeypatch):
 monkeypatch.chdir(tmp_path)
 import camera_service.api as api
 from camera_service.config import EdgeConfig, CloudSyncConfig

 api.config.edge = EdgeConfig()
 api.config.cloud_sync = CloudSyncConfig()
 api.cloud_client.config = api.config.cloud_sync
 calls = []
 monkeypatch.setattr(api.CloudSyncClient, "heartbeat", lambda self, edge, status: calls.append((edge.edge_id, edge.tenant_id, edge.site_id)) or {"ok": True})
 monkeypatch.setattr(api, "_save_runtime_config", lambda: None)

 c = TestClient(api.app)
 payload = {
  "base_url": "https://portal.example.com",
  "api_token": "test-device-credential-with-enough-length",
  "edge_id": "shop_a_pc_01",
  "tenant_id": "tenant_a",
  "site_id": "shop_a"
 }
 response = c.post('/api/v1/edge/connect', json=payload)
 assert response.status_code == 200
 assert response.json()["ok"] is True
 assert calls == [("shop_a_pc_01", "tenant_a", "shop_a")]
 assert api.cloud_client.enabled() is True
 saved = c.get('/api/v1/edge/connection').json()
 assert saved["enabled"] is True
 assert saved["edge_id"] == "shop_a_pc_01"
 assert saved["api_token_configured"] is True
 assert "api_token" not in saved


def test_edge_cloud_connection_rejects_remote_http(tmp_path, monkeypatch):
 monkeypatch.chdir(tmp_path)
 import camera_service.api as api
 c = TestClient(api.app)
 response = c.post('/api/v1/edge/connect', json={
  "base_url": "http://portal.example.com",
  "api_token": "test-device-credential-with-enough-length",
  "edge_id": "shop_a_pc_01",
  "tenant_id": "tenant_a",
  "site_id": "shop_a"
 })
 assert response.status_code == 400


def test_face_service_does_not_load_insightface_by_default(monkeypatch):
 monkeypatch.delenv("SNAPKEY_ENABLE_INSIGHTFACE", raising=False)
 from camera_service.face_service import FaceService
 service = FaceService(store=None)
 assert service._app is None
 assert service._cascade is not None
