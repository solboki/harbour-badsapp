package main

// The name under which this client appears in "Linked devices" of the
// official application: the commercial name of the phone, as the system
// shows it in Settings > About product.

import (
	"bufio"
	"os"
	"path/filepath"
	"sort"
	"strings"
)

// releaseValue reads KEY=value (optionally quoted) from an os-release
// style file.
func releaseValue(file, key string) string {
	f, err := os.Open(file)
	if err != nil {
		return ""
	}
	defer f.Close()
	sc := bufio.NewScanner(f)
	for sc.Scan() {
		line := strings.TrimSpace(sc.Text())
		if strings.HasPrefix(line, key+"=") {
			return strings.Trim(strings.TrimPrefix(line, key+"="), `"'`)
		}
	}
	return ""
}

// prettyModel looks the model up in the board mappings of the system:
// section [<model>], key prettyModel.
func prettyModel(mappingsDir, model string) string {
	if model == "" {
		return ""
	}
	files, _ := filepath.Glob(filepath.Join(mappingsDir, "*.ini"))
	sort.Strings(files)
	for _, file := range files {
		f, err := os.Open(file)
		if err != nil {
			continue
		}
		section, found := "", ""
		sc := bufio.NewScanner(f)
		for sc.Scan() {
			line := strings.TrimSpace(sc.Text())
			if strings.HasPrefix(line, "[") && strings.HasSuffix(line, "]") {
				section = line[1 : len(line)-1]
			} else if section == model && strings.HasPrefix(line, "prettyModel=") {
				found = strings.TrimSpace(strings.TrimPrefix(line, "prettyModel="))
			}
		}
		f.Close()
		if found != "" {
			return found
		}
	}
	return ""
}

// deviceDisplayName is the name of this phone, or "" when the system does
// not tell.
func deviceDisplayName(hwRelease, mappingsDir string) string {
	model := releaseValue(hwRelease, "MER_HA_DEVICE")
	if model == "" {
		model = releaseValue(hwRelease, "ID")
	}
	if name := prettyModel(mappingsDir, model); name != "" {
		return name
	}
	return releaseValue(hwRelease, "NAME")
}
