package main

import "testing"

func TestPendingReads(t *testing.T) {
	now := int64(2000000)
	all := []Message{
		{ID: "A", Sender: "111", ChatJID: "g1", Timestamp: now - 50},
		{ID: "B", Sender: "222", ChatJID: "g1", Timestamp: now - 40, SenderIsLid: true},
		{ID: "C", Sender: "111", ChatJID: "g1", Timestamp: now - 30},
		{ID: "D", Sender: "me", ChatJID: "g1", Timestamp: now - 20, FromMe: true},
		{ID: "E", Sender: "111", ChatJID: "g1", Timestamp: now - 500},  // already read
		{ID: "F", Sender: "111", ChatJID: "other", Timestamp: now - 10}, // other chat
		{ID: "call-1", Sender: "111", ChatJID: "g1", Timestamp: now - 5},
	}
	got := pendingReads(all, "g1", now-100, now)
	if len(got) != 2 {
		t.Fatalf("want 2 senders, got %d", len(got))
	}
	if got[0].sender.String() != "111@s.whatsapp.net" || len(got[0].ids) != 2 || got[0].ids[1] != "C" {
		t.Fatalf("first batch wrong: %+v", got[0])
	}
	if got[1].sender.String() != "222@lid" || len(got[1].ids) != 1 {
		t.Fatalf("second batch wrong: %+v", got[1])
	}
	// never further back than the window
	old := []Message{{ID: "Z", Sender: "111", ChatJID: "g1", Timestamp: now - readReceiptWindow - 10}}
	if len(pendingReads(old, "g1", 0, now)) != 0 {
		t.Fatal("message older than the window acknowledged")
	}
}
