package main

// History import from WhatsUp, another linked-device client. The reading
// and conversion happen in the UI's Python side (start_backend.py), whose
// SQLite understands WhatsUp's schema; the backend receives the result
// through /import and only remembers whether the offer is still pending.

import (
	"encoding/json"
	"net/http"
	"os"
)

const whatsupOfferFile = "whatsup-offer-pending"

func registerWhatsupRoutes() {
	http.HandleFunc("/whatsup/offer", func(w http.ResponseWriter, r *http.Request) {
		_, err := os.Stat(whatsupOfferFile)
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(map[string]bool{"offer": err == nil})
	})
	http.HandleFunc("/whatsup/dismiss", func(w http.ResponseWriter, r *http.Request) {
		os.Remove(whatsupOfferFile)
		w.Write([]byte("ok"))
	})
}
