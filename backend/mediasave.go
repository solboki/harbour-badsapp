package main

// Saving a received file where the user finds it again: pictures go to
// ~/Pictures/BadsApp, videos to ~/Videos/BadsApp, anything else to
// ~/Downloads. The file of a message is copied, never moved.

import (
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strings"
)

// saveMediaCopy copies src into the folder that suits its kind and returns
// the path of the copy.
func saveMediaCopy(src, kind string) (string, error) {
	st, err := os.Stat(src)
	if err != nil || !st.Mode().IsRegular() {
		return "", fmt.Errorf("file not found")
	}
	home, err := os.UserHomeDir()
	if err != nil {
		return "", err
	}
	// On the memory card when media are kept there
	if root := mediaOnCard(); root != "" {
		home = root
	}
	folder := filepath.Join(home, "Downloads")
	base := strings.TrimSuffix(filepath.Base(src), filepath.Ext(src))
	switch kind {
	case "image":
		folder = filepath.Join(home, "Pictures", "BadsApp")
		base = "BadsApp_" + st.ModTime().Format("20060102_150405")
	case "video":
		folder = filepath.Join(home, "Videos", "BadsApp")
		base = "BadsApp_" + st.ModTime().Format("20060102_150405")
	}
	if err := os.MkdirAll(folder, 0755); err != nil {
		return "", err
	}
	ext := filepath.Ext(src)
	dest := filepath.Join(folder, base+ext)
	for n := 2; ; n++ {
		if _, err := os.Stat(dest); err != nil {
			break
		}
		dest = filepath.Join(folder, fmt.Sprintf("%s_%d%s", base, n, ext))
	}
	in, err := os.Open(src)
	if err != nil {
		return "", err
	}
	defer in.Close()
	out, err := os.OpenFile(dest, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0644)
	if err != nil {
		return "", err
	}
	if _, err := io.Copy(out, in); err != nil {
		out.Close()
		os.Remove(dest)
		return "", err
	}
	if err := out.Close(); err != nil {
		os.Remove(dest)
		return "", err
	}
	return dest, nil
}

func registerMediaSaveHandler() {
	// /media/save?id=<message id>  - the file of that message
	// /media/save?path=<file>      - a file already on the phone that
	//                                belongs to a message (status pictures)
	http.HandleFunc("/media/save", func(w http.ResponseWriter, r *http.Request) {
		id := r.URL.Query().Get("id")
		want := r.URL.Query().Get("path")
		src, kind := "", ""
		msgMutex.RLock()
		for i := range messages {
			if (id != "" && messages[i].ID == id) || (id == "" && want != "" && messages[i].LocalPath == want) {
				src, kind = messages[i].LocalPath, messages[i].MediaType
				break
			}
		}
		msgMutex.RUnlock()
		w.Header().Set("Content-Type", "application/json")
		if src == "" {
			json.NewEncoder(w).Encode(map[string]string{"error": "no file for this message"})
			return
		}
		dest, err := saveMediaCopy(src, kind)
		if err != nil {
			fmt.Printf("💾 saving failed: %v\n", err)
			json.NewEncoder(w).Encode(map[string]string{"error": err.Error()})
			return
		}
		fmt.Printf("💾 saved a %s to %s\n", kind, filepath.Dir(dest))
		json.NewEncoder(w).Encode(map[string]string{"path": dest})
	})
}
