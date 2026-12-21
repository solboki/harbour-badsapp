package main

// Where received media are kept: on the phone (the default) or on the
// memory card, as chosen in the settings (preference "media_storage",
// value "card"). Without a writable card everything goes to the phone.

import (
	"encoding/json"
	"fmt"
	"net/http"
	"os"
	"path/filepath"
	"sync"
)

var (
	phoneDirsOnce sync.Once
	phoneDirs     [4]string // pictures, videos, audio, documents on the phone
)

// cardRoot returns the mount point of the first writable memory card.
func cardRoot() string {
	users, _ := os.ReadDir("/run/media")
	for _, u := range users {
		base := filepath.Join("/run/media", u.Name())
		cards, _ := os.ReadDir(base)
		for _, c := range cards {
			root := filepath.Join(base, c.Name())
			if st, err := os.Stat(root); err == nil && st.IsDir() && dirWritable(root) {
				return root
			}
		}
	}
	return ""
}

// mediaOnCard reports the card to use, or "" when media stay on the phone.
func mediaOnCard() string {
	prefsMutex.RLock()
	wanted := prefs["media_storage"] == "card"
	prefsMutex.RUnlock()
	if !wanted {
		return ""
	}
	return cardRoot()
}

// applyMediaStorage points the media folders at the phone or at the card.
// Files already received stay where they are.
func applyMediaStorage() {
	phoneDirsOnce.Do(func() {
		phoneDirs = [4]string{picturesDir, videosDir, audioDir, documentsDir}
	})
	root := mediaOnCard()
	if root == "" {
		picturesDir, videosDir, audioDir, documentsDir = phoneDirs[0], phoneDirs[1], phoneDirs[2], phoneDirs[3]
		return
	}
	base := filepath.Join(root, "BadsApp")
	dirs := [4]string{
		filepath.Join(base, "Pictures"), filepath.Join(base, "Videos"),
		filepath.Join(base, "Music"), filepath.Join(base, "Documents"),
	}
	for _, d := range dirs {
		if err := os.MkdirAll(d, 0755); err != nil {
			fmt.Printf("💾 memory card not usable (%v) - media stay on the phone\n", err)
			picturesDir, videosDir, audioDir, documentsDir = phoneDirs[0], phoneDirs[1], phoneDirs[2], phoneDirs[3]
			return
		}
	}
	picturesDir, videosDir, audioDir, documentsDir = dirs[0], dirs[1], dirs[2], dirs[3]
	fmt.Println("💾 media are stored on the memory card")
}

func registerMediaStorageHandler() {
	http.HandleFunc("/media/storage", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(map[string]interface{}{
			"card":   cardRoot() != "",
			"onCard": mediaOnCard() != "",
		})
	})
}
