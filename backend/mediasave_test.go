package main

import (
	"os"
	"path/filepath"
	"testing"
)

func TestSaveMediaCopy(t *testing.T) {
	home := t.TempDir()
	t.Setenv("HOME", home)
	src := filepath.Join(home, "a.jpg")
	if err := os.WriteFile(src, []byte("picture"), 0600); err != nil {
		t.Fatal(err)
	}
	first, err := saveMediaCopy(src, "image")
	if err != nil {
		t.Fatal(err)
	}
	second, err := saveMediaCopy(src, "image")
	if err != nil {
		t.Fatal(err)
	}
	if first == second || filepath.Dir(first) != filepath.Join(home, "Pictures", "BadsApp") {
		t.Fatalf("unexpected copies: %s %s", first, second)
	}
	if b, _ := os.ReadFile(second); string(b) != "picture" {
		t.Fatalf("copy differs: %q", b)
	}
	doc, err := saveMediaCopy(src, "document")
	if err != nil || filepath.Dir(doc) != filepath.Join(home, "Downloads") {
		t.Fatalf("document went to %s (%v)", doc, err)
	}
	if _, err := saveMediaCopy(filepath.Join(home, "missing"), "image"); err == nil {
		t.Fatal("a missing file must fail")
	}
}
