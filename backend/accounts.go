package main

// What the launcher's registry of accounts (accounts.json, kept in the data
// directory of the first account) says about this account.

import (
	"encoding/json"
	"os"
	"path/filepath"
)

type accountEntry struct {
	Slot  int    `json:"slot"`
	Name  string `json:"name"`
	Emoji string `json:"emoji"`
	Color string `json:"color"`
}

func accountsRegistryFile() string {
	if accountSlot > 0 {
		return filepath.Join("..", "..", "accounts.json")
	}
	return "accounts.json"
}

// ownAccount returns this account as the registry describes it, and whether
// several accounts are set up.
func ownAccount() (accountEntry, bool) {
	data, err := os.ReadFile(accountsRegistryFile())
	if err != nil {
		return accountEntry{}, false
	}
	var reg struct {
		Accounts []accountEntry `json:"accounts"`
	}
	if json.Unmarshal(data, &reg) != nil {
		return accountEntry{}, false
	}
	for _, a := range reg.Accounts {
		if a.Slot == accountSlot {
			return a, len(reg.Accounts) > 1
		}
	}
	return accountEntry{}, false
}
