package main

import (
	"os"
	"path/filepath"
	"testing"
)

func TestDeviceDisplayName(t *testing.T) {
	dir := t.TempDir()
	hw := filepath.Join(dir, "hw-release")
	os.WriteFile(hw, []byte("NAME=\"Jolla Jolla Phone\"\nID=jp2601\nMER_HA_DEVICE=jp2601\n"), 0600)
	maps := filepath.Join(dir, "maps")
	os.Mkdir(maps, 0700)
	os.WriteFile(filepath.Join(maps, "05-jp2601.ini"), []byte(
		"[hwrelease.device]\njp2601=jp2601\n\n[other]\nprettyModel=Wrong\n\n[jp2601]\nprettyModel=Jolla Phone (2026)\ndeviceManufacturer=Jolla\n"), 0600)
	if got := deviceDisplayName(hw, maps); got != "Jolla Phone (2026)" {
		t.Fatalf("got %q", got)
	}
	// no mapping: the name of the hardware release
	if got := deviceDisplayName(hw, filepath.Join(dir, "none")); got != "Jolla Jolla Phone" {
		t.Fatalf("fallback gave %q", got)
	}
	if got := deviceDisplayName(filepath.Join(dir, "missing"), maps); got != "" {
		t.Fatalf("missing release gave %q", got)
	}
}
