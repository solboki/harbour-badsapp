package main

// Read receipts. Opening a conversation tells the senders that their
// messages were read, as the official application does: with the blue
// ticks when the account allows read receipts, and only towards the
// user's own devices ("read-self") when the account has turned them off.

import (
	"context"
	"fmt"
	"time"

	"go.mau.fi/whatsmeow/types"
)

// How far back an opened conversation is acknowledged.
const readReceiptWindow = 14 * 24 * 3600

type readBatch struct {
	sender types.JID
	ids    []types.MessageID
}

// pendingReads lists the incoming messages of a conversation that are
// newer than "since", grouped by sender (one receipt per sender).
func pendingReads(all []Message, chat string, since, now int64) []readBatch {
	if since < now-readReceiptWindow {
		since = now - readReceiptWindow
	}
	index := map[string]int{}
	var out []readBatch
	for _, m := range all {
		if m.ChatJID != chat || m.FromMe || m.Timestamp <= since || m.ID == "" || m.Sender == "" {
			continue
		}
		// local entries (calls, placeholders) are not WhatsApp messages
		if len(m.ID) > 5 && m.ID[:5] == "call-" {
			continue
		}
		server := types.DefaultUserServer
		if m.SenderIsLid {
			server = types.HiddenUserServer
		}
		key := m.Sender + "@" + server
		i, ok := index[key]
		if !ok {
			i = len(out)
			index[key] = i
			out = append(out, readBatch{sender: types.NewJID(m.Sender, server)})
		}
		out[i].ids = append(out[i].ids, types.MessageID(m.ID))
	}
	return out
}

// sendReadReceipts acknowledges what arrived in a conversation after
// "since". Runs in its own goroutine.
func sendReadReceipts(chat string, since int64) {
	if client == nil || !client.IsConnected() || !client.IsLoggedIn() {
		return
	}
	if chat == "status" {
		return
	}
	now := time.Now()
	msgMutex.RLock()
	batches := pendingReads(messages, chat, since, now.Unix())
	msgMutex.RUnlock()
	if len(batches) == 0 {
		return
	}
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	kind := types.ReceiptTypeRead
	if client.GetPrivacySettings(ctx).ReadReceipts == types.PrivacySettingNone {
		kind = types.ReceiptTypeReadSelf
	}
	chatJID := toChatJID(chat)
	n := 0
	for _, b := range batches {
		sender := b.sender
		if chatJID.Server == types.DefaultUserServer || chatJID.Server == types.HiddenUserServer {
			// one-to-one: the receipt goes to the conversation itself
			sender = types.EmptyJID
		}
		if err := client.MarkRead(ctx, b.ids, now, chatJID, sender, kind); err != nil {
			fmt.Printf("⚠️ read receipt failed: %v\n", err)
			continue
		}
		n += len(b.ids)
	}
	if n > 0 {
		fmt.Printf("📖 read receipts sent: %d (%s)\n", n, kind)
	}
}

// acknowledgeRead sends the read receipts of a conversation that are still
// owed: from the last ones sent, or from "fallback" (the previous "last
// opened" mark) for a conversation never acknowledged before.
func acknowledgeRead(chat string, fallback int64) {
	cs := getChatSettings(chat)
	now := time.Now().Unix()
	chatSettingsMutex.Lock()
	since := cs.ReadSent
	if since == 0 {
		since = fallback
		if since == 0 {
			since = cs.LastOpened
		}
	}
	cs.ReadSent = now
	chatSettingsMutex.Unlock()
	go sendReadReceipts(chat, since)
}
