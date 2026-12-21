#!/usr/bin/env python3
# Video helper for BadsApp calls.
#
# The Go backend carries the call but cannot touch the camera or decode
# pictures.  This helper runs next to the user interface (so it has the
# camera permission of the application) and talks to the backend over one
# local connection, obtained by requesting /call/video/pipe:
#
#   helper -> backend   'V' H.264 access unit from the camera (Annex-B)
#                       'L' JPEG picture of our own camera (preview)
#                       'R' JPEG picture decoded from the other party
#                       'I' JSON: {"device": n, "sensor": degrees}
#   backend -> helper   'r' H.264 access unit from the other party
#                       'c' one byte: camera device to use
#                       'o' one byte: 1 = camera on, 0 = camera off
#                       'q' quit
#
# Every frame is: one type byte, four bytes of length (big endian), payload.
#
# The camera delivers H.264 itself (hardware encoder); the preview is made
# by decoding that same stream, because the camera cannot record and hand
# out raw pictures at the same time.

import json
import os
import socket
import struct
import sys
import threading

import gi
gi.require_version("Gst", "1.0")
gi.require_version("GstApp", "1.0")
from gi.repository import Gst, GstApp  # noqa: E402,F401

WIDTH, HEIGHT, BITRATE = 1280, 720, 1500000

CAPTURE = (
    "droidcamsrc mode=2 camera-device=%d target-bitrate=%d name=cam "
    "cam.vfsrc ! fakesink sync=false async=false "
    "cam.vidsrc ! video/x-h264,width=%d,height=%d,framerate=30/1 ! "
    "h264parse config-interval=-1 ! "
    "video/x-h264,stream-format=byte-stream,alignment=au ! tee name=t "
    "t. ! queue ! appsink name=enc emit-signals=true async=false sync=false "
    "max-buffers=60 drop=true "
    "t. ! queue leaky=downstream max-size-buffers=30 ! avdec_h264 ! "
    "videorate drop-only=true ! video/x-raw,framerate=6/1 ! videoscale ! "
    "video/x-raw,width=320,height=180 ! videoconvert ! "
    "jpegenc quality=70 ! appsink name=pre emit-signals=true async=false "
    "sync=false max-buffers=2 drop=true"
)

DECODE = (
    "appsrc name=src is-live=true do-timestamp=true format=time "
    "caps=video/x-h264,stream-format=byte-stream,alignment=au ! "
    "h264parse ! avdec_h264 ! videorate drop-only=true ! "
    "video/x-raw,framerate=15/1 ! videoconvert ! jpegenc quality=88 ! "
    "appsink name=out emit-signals=true async=false sync=false "
    "max-buffers=2 drop=true"
)


class Helper:
    def __init__(self, sock):
        self.sock = sock
        self.wlock = threading.Lock()
        self.lock = threading.Lock()
        self.capture = None
        self.device = 1          # front camera first
        self.camera_on = False
        self.decoder = None
        self.decoder_src = None
        self.alive = True

    # ---- connection ----

    def send(self, kind, payload):
        try:
            with self.wlock:
                self.sock.sendall(kind + struct.pack(">I", len(payload)) + payload)
        except OSError:
            self.alive = False

    def read_exact(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise OSError("closed")
            buf += chunk
        return buf

    def run(self):
        try:
            while self.alive:
                head = self.read_exact(5)
                kind = head[0:1]
                size = struct.unpack(">I", head[1:5])[0]
                if size > 4 * 1024 * 1024:
                    break
                data = self.read_exact(size) if size else b""
                if kind == b"r":
                    self.push_remote(data)
                elif kind == b"c" and data:
                    self.set_camera(data[0], self.camera_on)
                elif kind == b"o" and data:
                    self.set_camera(self.device, data[0] == 1)
                elif kind == b"q":
                    break
        except OSError:
            pass
        self.alive = False
        self.stop_capture()
        self.stop_decoder()

    # ---- our camera ----

    def set_camera(self, device, on):
        with self.lock:
            changed = device != self.device or on != self.camera_on
            self.device, self.camera_on = device, on
        if not changed and (self.capture is not None) == on:
            return
        self.stop_capture()
        if on:
            self.start_capture()

    def start_capture(self):
        try:
            pipe = Gst.parse_launch(CAPTURE % (self.device, BITRATE, WIDTH, HEIGHT))
        except Exception as e:  # GLib.Error
            print("video: capture pipeline failed: %s" % e, flush=True)
            return
        cam = pipe.get_by_name("cam")
        pipe.get_by_name("enc").connect("new-sample", self.on_sample, b"V")
        pipe.get_by_name("pre").connect("new-sample", self.on_sample, b"L")
        pipe.set_state(Gst.State.PLAYING)
        pipe.get_state(5 * Gst.SECOND)
        info = {"device": self.device,
                "sensor": int(cam.get_property("sensor-orientation"))}
        self.send(b"I", json.dumps(info).encode())
        cam.emit("start-capture")
        self.capture = pipe
        print("video: camera %d on (sensor %d)" % (self.device, info["sensor"]),
              flush=True)

    def stop_capture(self):
        pipe, self.capture = self.capture, None
        if pipe is None:
            return
        # The recording has to be ended before the pipeline is torn down,
        # otherwise the camera element aborts the whole process.
        cam = pipe.get_by_name("cam")
        if cam is not None:
            cam.emit("stop-capture")
        pipe.set_state(Gst.State.NULL)
        print("video: camera off", flush=True)

    def on_sample(self, sink, kind):
        sample = sink.emit("pull-sample")
        if sample is not None:
            buf = sample.get_buffer()
            self.send(kind, buf.extract_dup(0, buf.get_size()))
        return Gst.FlowReturn.OK

    # ---- the other party ----

    def push_remote(self, data):
        if self.decoder is None:
            try:
                pipe = Gst.parse_launch(DECODE)
            except Exception as e:
                print("video: decoder pipeline failed: %s" % e, flush=True)
                return
            self.decoder_src = pipe.get_by_name("src")
            pipe.get_by_name("out").connect("new-sample", self.on_sample, b"R")
            pipe.set_state(Gst.State.PLAYING)
            self.decoder = pipe
            print("video: decoding the other party", flush=True)
        self.decoder_src.emit("push-buffer", Gst.Buffer.new_wrapped(data))

    def stop_decoder(self):
        pipe, self.decoder = self.decoder, None
        if pipe is not None:
            pipe.set_state(Gst.State.NULL)


def main():
    port = int(sys.argv[1])
    Gst.init(None)
    sock = socket.create_connection(("127.0.0.1", port), timeout=5)
    sock.settimeout(None)
    sock.sendall(b"GET /call/video/pipe HTTP/1.0\r\n\r\n")
    head = b""
    while b"\r\n\r\n" not in head:
        chunk = sock.recv(1)
        if not chunk:
            return 1
        head += chunk
    if b" 200 " not in head.split(b"\r\n", 1)[0] + b" ":
        print("video: backend refused: %r" % head[:60], flush=True)
        return 1
    Helper(sock).run()
    return 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)  # do not wait for GStreamer threads
