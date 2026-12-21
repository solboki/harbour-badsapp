package meowcaller

// Local addition for BadsApp, not part of upstream meowcaller.

import "sync/atomic"

// videoSendOrientation is the rotation written into every outgoing video
// packet, as quarter turns (the CVO bits of the media frame information).
var videoSendOrientation atomic.Uint32

// SetVideoSendOrientation sets the rotation carried by outgoing video
// packets. A process carries one call at a time, so one value is enough.
func SetVideoSendOrientation(quarterTurns int) {
	videoSendOrientation.Store(uint32(quarterTurns & 0x03))
}
