package main

// Video for calls. The backend carries the encoded pictures (H.264 access
// units) between WhatsApp and a helper process that owns the camera and the
// decoder (video_helper.py, started by the user interface). Both sides talk
// over one hijacked local connection, see the helper for the framing.

import (
	"bufio"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"strconv"
	"sync"
	"time"

	"github.com/purpshell/meowcaller"
)

type videoBridge struct {
	mu        sync.Mutex
	conn      net.Conn
	out       chan []byte
	remote    []byte // last decoded picture of the other party (JPEG)
	local     []byte // last picture of our own camera (JPEG)
	remoteSeq int
	localSeq  int
	camera    int  // camera device: 1 = front, 0 = back
	cameraOn  bool // the user wants the camera on
	sensor    int  // sensor mounting angle in degrees, from the helper
	lastSend  time.Time
	sent      int
	sendErrs  int
	idle      int
}

var vbridge = &videoBridge{camera: 1}

func videoFrame(kind byte, payload []byte) []byte {
	b := make([]byte, 5+len(payload))
	b[0] = kind
	binary.BigEndian.PutUint32(b[1:5], uint32(len(payload)))
	copy(b[5:], payload)
	return b
}

// toHelper queues one frame for the helper; frames are dropped rather than
// holding up the media path when the helper is slow or absent.
func (v *videoBridge) toHelper(kind byte, payload []byte) {
	v.mu.Lock()
	out := v.out
	v.mu.Unlock()
	if out == nil {
		return
	}
	select {
	case out <- videoFrame(kind, payload):
	default:
	}
}

func (v *videoBridge) helperPresent() bool {
	v.mu.Lock()
	defer v.mu.Unlock()
	return v.conn != nil
}

// reset forgets the pictures of the call that just ended and tells the
// helper to leave.
func (v *videoBridge) reset() {
	v.toHelper('q', nil)
	v.mu.Lock()
	v.remote, v.local = nil, nil
	v.cameraOn = false
	v.camera = 1
	v.sent, v.sendErrs, v.idle = 0, 0, 0
	v.mu.Unlock()
}

func boolByte(b bool) []byte {
	if b {
		return []byte{1}
	}
	return []byte{0}
}

// quarterTurns is the rotation we announce to the other party for the
// camera in use, with the phone held upright.
func (v *videoBridge) quarterTurns() int {
	v.mu.Lock()
	defer v.mu.Unlock()
	// What the official application sends itself, phone held upright: 1
	// with a front sensor mounted at 270 degrees. So 1 for our front
	// camera and 3 for the back one (sensor at 90 degrees).
	return ((360 - v.sensor) / 90) % 4
}

// announceOrientation tells the other party how to turn our pictures.
func (v *videoBridge) announceOrientation(s *callSession) {
	if s == nil || s.call == nil {
		return
	}
	turns := v.quarterTurns()
	// The receiver reads the rotation from the video packets themselves;
	// the signalling below is only the older way of saying it.
	meowcaller.SetVideoSendOrientation(turns)
	if err := s.call.SetVideoOrientation(turns); err != nil {
		fmt.Printf("🎥 announcing orientation %d failed: %v\n", turns, err)
	} else {
		fmt.Printf("🎥 orientation %d announced\n", turns)
	}
}

func (v *videoBridge) serve(conn net.Conn, rd *bufio.Reader) {
	out := make(chan []byte, 180)
	v.mu.Lock()
	if v.conn != nil {
		v.conn.Close()
	}
	v.conn, v.out = conn, out
	camera, on := v.camera, v.cameraOn
	v.mu.Unlock()
	fmt.Println("🎥 video helper connected")
	done := make(chan struct{})
	go func() {
		for {
			select {
			case f := <-out:
				conn.SetWriteDeadline(time.Now().Add(5 * time.Second))
				if _, err := conn.Write(f); err != nil {
					conn.Close()
					return
				}
			case <-done:
				return
			}
		}
	}()
	v.toHelper('c', []byte{byte(camera)})
	v.toHelper('o', boolByte(on))
	head := make([]byte, 5)
	for {
		if _, err := io.ReadFull(rd, head); err != nil {
			break
		}
		size := binary.BigEndian.Uint32(head[1:5])
		if size > 4<<20 {
			break
		}
		payload := make([]byte, size)
		if _, err := io.ReadFull(rd, payload); err != nil {
			break
		}
		switch head[0] {
		case 'V':
			if s := currentCall(); s != nil && s.call != nil && s.call.IsSendingVideo() {
				err := s.call.SendVideo(payload)
				v.mu.Lock()
				if err == nil {
					v.sent++
					v.lastSend = time.Now()
				} else {
					v.sendErrs++
				}
				n, bad := v.sent, v.sendErrs
				v.mu.Unlock()
				// A trace of the sending side: the first pictures and then
				// one line now and again
				if err != nil && (bad == 1 || bad%100 == 0) {
					fmt.Printf("🎥 sending a picture failed (%d so far): %v\n", bad, err)
				} else if err == nil && (n == 1 || n%150 == 0) {
					fmt.Printf("🎥 pictures sent: %d (refused: %d)\n", n, bad)
					if n == 1 {
						// once video really flows, in case the earlier
						// announcement came too soon
						v.announceOrientation(s)
					}
				}
			} else {
				v.mu.Lock()
				v.idle++
				idle := v.idle
				v.mu.Unlock()
				if idle == 1 || idle%150 == 0 {
					fmt.Printf("🎥 camera pictures not sent, the call is not sending video (%d)\n", idle)
				}
			}
		case 'L':
			v.mu.Lock()
			v.local = payload
			v.localSeq++
			v.mu.Unlock()
		case 'R':
			v.mu.Lock()
			v.remote = payload
			v.remoteSeq++
			v.mu.Unlock()
		case 'I':
			var info struct {
				Device int `json:"device"`
				Sensor int `json:"sensor"`
			}
			if json.Unmarshal(payload, &info) == nil {
				v.mu.Lock()
				v.sensor = info.Sensor
				v.mu.Unlock()
				v.announceOrientation(currentCall())
				bumpEvent()
			}
		}
	}
	close(done)
	conn.Close()
	v.mu.Lock()
	if v.conn == conn {
		v.conn, v.out = nil, nil
		v.local = nil
	}
	v.mu.Unlock()
	fmt.Println("🎥 video helper gone")
	bumpEvent()
}

// wireVideo connects a call to the bridge: pictures of the other party go
// to the helper, their video state is recorded for the user interface.
func (s *callSession) wireVideo() {
	c := s.call
	c.ReceiveVideo(meowcaller.VideoSinkFunc(func(au []byte) {
		s.mu.Lock()
		s.videoSeen = true
		s.mu.Unlock()
		vbridge.toHelper('r', au)
	}))
	c.OnVideoState(func(st meowcaller.VideoState) {
		s.mu.Lock()
		s.PeerOrient = st.Orientation
		s.mu.Unlock()
		fmt.Printf("🎥 call %s: peer video state %d (active=%v upgrade=%v orientation=%d)\n",
			s.ID, st.Raw, st.Active, st.Upgrade, st.Orientation)
		if st.Upgrade {
			// The other party switches its camera on: show it. Our own
			// camera stays as the user left it.
			if err := c.AcceptVideo(); err != nil {
				fmt.Printf("🎥 accepting video failed: %v\n", err)
			}
		}
		bumpEvent()
	})
}

// setOwnVideo switches our camera for the running call.
func (s *callSession) setOwnVideo(on bool) error {
	c := s.call
	if c == nil {
		return fmt.Errorf("no call")
	}
	var err error
	if on {
		if !c.IsSendingVideo() {
			err = c.StartVideo()
		} else {
			err = c.SetVideoEnabled(true)
		}
	} else if c.IsSendingVideo() {
		err = c.StopVideo()
	}
	if err != nil {
		return err
	}
	vbridge.mu.Lock()
	vbridge.cameraOn = on
	vbridge.mu.Unlock()
	vbridge.toHelper('o', boolByte(on))
	if on {
		vbridge.announceOrientation(s)
	}
	return nil
}

func registerVideoHandlers() {
	http.HandleFunc("/call/video/pipe", func(w http.ResponseWriter, r *http.Request) {
		hj, ok := w.(http.Hijacker)
		if !ok {
			http.Error(w, "unsupported", http.StatusInternalServerError)
			return
		}
		conn, rw, err := hj.Hijack()
		if err != nil {
			return
		}
		conn.SetDeadline(time.Time{})
		if _, err := conn.Write([]byte("HTTP/1.0 200 OK\r\n\r\n")); err != nil {
			conn.Close()
			return
		}
		go vbridge.serve(conn, rw.Reader)
	})
	picture := func(remote bool) http.HandlerFunc {
		return func(w http.ResponseWriter, r *http.Request) {
			vbridge.mu.Lock()
			data := vbridge.local
			if remote {
				data = vbridge.remote
			}
			vbridge.mu.Unlock()
			if len(data) == 0 {
				http.NotFound(w, r)
				return
			}
			w.Header().Set("Content-Type", "image/jpeg")
			w.Header().Set("Cache-Control", "no-store")
			w.Write(data)
		}
	}
	http.HandleFunc("/call/video/remote.jpg", picture(true))
	http.HandleFunc("/call/video/local.jpg", picture(false))
	http.HandleFunc("/call/video", func(w http.ResponseWriter, r *http.Request) {
		s := currentCall()
		if s == nil {
			writeCallJSON(w, map[string]interface{}{"error": "no call"})
			return
		}
		on := r.URL.Query().Get("on") == "1"
		if err := s.setOwnVideo(on); err != nil {
			fmt.Printf("🎥 camera %v failed: %v\n", on, err)
			writeCallJSON(w, map[string]interface{}{"error": err.Error()})
			return
		}
		bumpEvent()
		writeCallJSON(w, map[string]interface{}{"ok": true})
	})
	http.HandleFunc("/call/video/camera", func(w http.ResponseWriter, r *http.Request) {
		dev, err := strconv.Atoi(r.URL.Query().Get("dev"))
		if err != nil || dev < 0 || dev > 2 {
			writeCallJSON(w, map[string]interface{}{"error": "bad camera"})
			return
		}
		vbridge.mu.Lock()
		vbridge.camera = dev
		vbridge.local = nil // no stale picture of the other camera
		vbridge.sent = 0    // the orientation is announced again
		vbridge.mu.Unlock()
		vbridge.toHelper('c', []byte{byte(dev)})
		bumpEvent()
		writeCallJSON(w, map[string]interface{}{"ok": true})
	})
}

// videoState is the video part of /call/state.
func (s *callSession) videoState() map[string]interface{} {
	c := s.call
	vbridge.mu.Lock()
	defer vbridge.mu.Unlock()
	m := map[string]interface{}{
		"video":       false,
		"camera":      vbridge.camera,
		"cameraOn":    vbridge.cameraOn,
		"sensor":      vbridge.sensor,
		"helper":      vbridge.conn != nil,
		"remoteSeq":   vbridge.remoteSeq,
		"localSeq":    vbridge.localSeq,
		"hasRemote":   len(vbridge.remote) > 0,
		"hasLocal":    len(vbridge.local) > 0,
		"peerOrient":  s.PeerOrient,
		"videoWanted": s.VideoWanted,
	}
	if c != nil && s.Phase != "ended" {
		m["video"] = c.IsVideo() || s.VideoWanted
		m["videoSending"] = c.IsSendingVideo()
		m["videoReceiving"] = c.IsReceivingVideo()
	}
	return m
}
