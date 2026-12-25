import uvicorn

from camera_service.hotkeys import ManualAlertHotkeys


if __name__ == '__main__':
    ManualAlertHotkeys('127.0.0.1', 8090).start()
    uvicorn.run('camera_service.api:app', host='0.0.0.0', port=8090, reload=False)
