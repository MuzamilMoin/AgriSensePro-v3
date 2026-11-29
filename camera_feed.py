"""Share one camera connection between all viewers.

The ESP32-CAM serves only one video stream at a time, so each extra viewer
would otherwise wait for the previous one to disconnect.
"""
import threading

JPEG_START = b"\xff\xd8"
JPEG_END = b"\xff\xd9"
MAX_BUFFER = 1_000_000


class CameraFeed:

    def __init__(self, opener):
        self._opener = opener
        self._condition = threading.Condition()
        self._frame = None
        self._number = 0
        self._viewers = 0
        self._running = False
        self._error = None

    def subscribe(self, timeout=20):
        """Register a viewer and wait until a frame is available."""
        with self._condition:
            self._viewers += 1
            if not self._running:
                self._running = True
                self._frame = None
                self._error = None
                threading.Thread(target=self._read, daemon=True).start()

            self._condition.wait_for(
                lambda: self._frame is not None or not self._running,
                timeout
            )

            if self._frame is None:
                self._viewers -= 1
                raise self._error or TimeoutError("No video from the camera")

    def unsubscribe(self):
        with self._condition:
            self._viewers -= 1

    def frames(self, timeout=15):
        """Yield the newest frame each time one arrives."""
        seen = 0
        while True:
            with self._condition:
                self._condition.wait_for(
                    lambda: self._number != seen or not self._running,
                    timeout
                )
                if self._number == seen:
                    return
                seen = self._number
                frame = self._frame
            yield frame

    def _read(self):
        upstream = None
        buffer = b""
        try:
            upstream = self._opener()
            while True:
                chunk = upstream.read1(4096)
                if not chunk:
                    raise ConnectionError("Camera closed the stream")
                buffer += chunk

                while True:
                    start = buffer.find(JPEG_START)
                    end = buffer.find(JPEG_END, start + 2) if start >= 0 else -1
                    if end < 0:
                        break
                    with self._condition:
                        self._frame = buffer[start:end + 2]
                        self._number += 1
                        self._condition.notify_all()
                    buffer = buffer[end + 2:]

                if len(buffer) > MAX_BUFFER:
                    buffer = b""

                with self._condition:
                    if self._viewers <= 0:
                        self._running = False
                        return
        except Exception as error:
            print("CAMERA FEED stopped:", error)
            with self._condition:
                self._error = error
                self._running = False
                self._condition.notify_all()
        finally:
            if upstream is not None:
                upstream.close()
